"""유저가 낸 영상 파일. 브라우저가 1MB씩 나눠 보내므로 nginx의 본문 크기 제한과 메모리 제한을 바꾸지 않아도 된다.

파일은 DB 옆의 videos 폴더에 있다. 받는 중에는 `유저ID.토큰.전체크기.part`, 제출한 뒤에는 `해시-토큰.확장자`다.
"""
import datetime
import hashlib
import os
import re
import secrets
import shutil
import threading
import time

from fastapi import APIRouter, Depends, HTTPException, Request

from main.api import data, records, session
from main.api.register import read_form
from main.config import SITE_URL

MAX_MB = 200  # 한 편의 크기
KEEP_DAYS = 7  # 검토가 끝난 뒤 남겨두는 날
CHUNK = 1000 * 1000
MAX_PENDING_FILES = 10  # 유저 한 명이 검토받는 중에 낼 수 있는 파일
MIN_FREE = 3 * 1000 ** 3  # 다른 서비스도 쓰는 디스크라 이만큼은 남긴다
PART_LIFE = 24 * 60 * 60  # 올리다 만 파일을 남겨두는 시간

TYPES = {'mp4': 'video/mp4', 'mov': 'video/quicktime', 'webm': 'video/webm', 'mkv': 'video/x-matroska'}
LIMITS = {'mb': MAX_MB, 'days': KEEP_DAYS, 'chunk': CHUNK}

router = APIRouter(prefix='/api/uploads')
_lock = threading.Lock()


def _folder():
    path = os.path.join(os.path.dirname(data.DB_PATH), 'videos')
    os.makedirs(path, exist_ok=True)
    return path


def path_of(name):
    """제출한 파일의 위치. 이미 지웠으면 None"""
    path = os.path.join(_folder(), name)
    return path if os.path.isfile(path) else None


def _find_part(user_id, token):
    """(위치, 전체 크기). 이 유저가 올리던 파일이 아니면 None"""
    if not re.fullmatch('[0-9a-f]{32}', token): return None
    for name in os.listdir(_folder()):
        if name.startswith(f'{user_id}.{token}.'): return os.path.join(_folder(), name), int(name.split('.')[2])
    return None


def _type_of(path):
    """확장자 대신 내용의 앞부분으로 형식을 확인한다. 받지 않는 형식이면 None"""
    with open(path, 'rb') as f: head = f.read(64)
    if head[4:8] == b'ftyp': return 'mov' if head[8:12] == b'qt  ' else 'mp4'
    if head.startswith(b'\x1a\x45\xdf\xa3'): return 'webm' if b'webm' in head else 'mkv'
    return None


def _user(request: Request):
    user = session.read(request, 'user')
    if not user or not data.find_user(user['id']): raise HTTPException(401)
    return user


async def _read_chunk(request: Request):
    if request.headers.get('origin') != SITE_URL: raise HTTPException(403)
    body = bytearray()
    async for piece in request.stream():
        body += piece
        if len(body) > CHUNK: raise HTTPException(413)
    return bytes(body)


@router.post('')
def start(form: dict = Depends(read_form), user: dict = Depends(_user)):
    """{'id'}나 {'error'}. 유저마다 한 번에 하나만 올리므로 올리다 만 파일은 지운다"""
    size = form.get('size', '')
    if not re.fullmatch('[1-9][0-9]{0,11}', size): raise HTTPException(400)
    if int(size) > MAX_MB * 1000 ** 2: return {'error': 'big-file'}
    pending = data._query("SELECT COUNT(*) AS count FROM video_submissions WHERE user_id = ? AND file IS NOT NULL AND status = 'pending'", (user['id'],))
    if pending[0]['count'] >= MAX_PENDING_FILES: return {'error': 'many-files'}
    with _lock:
        for name in os.listdir(_folder()):
            if name.startswith(f"{user['id']}.") and name.endswith('.part'): os.remove(os.path.join(_folder(), name))
        if shutil.disk_usage(_folder()).free - int(size) < MIN_FREE: return {'error': 'no-space'}
        token = secrets.token_hex(16)
        open(os.path.join(_folder(), f"{user['id']}.{token}.{size}.part"), 'xb').close()
    return {'id': token}


@router.put('/{token}')
def append(token: str, offset: int, chunk: bytes = Depends(_read_chunk), user: dict = Depends(_user)):
    """이어 붙이고 지금까지 받은 크기를 돌려준다. offset이 다르면 붙이지 않으므로, 답을 못 받은 조각을 다시 보내도 된다"""
    with _lock:
        found = _find_part(user['id'], token)
        if not found: raise HTTPException(404)
        path, size = found
        now = os.path.getsize(path)
        if offset == now:
            if now + len(chunk) > size: raise HTTPException(413)
            with open(path, 'ab') as f: f.write(chunk)
            now += len(chunk)
    return {'size': now}


def check(user_id, token):
    """다 받은 영상 파일의 (위치, 제출한 뒤의 이름). 덜 받았거나 영상이 아니면 None"""
    found = _find_part(user_id, token)
    if not found or os.path.getsize(found[0]) != found[1]: return None
    path, kind = found[0], _type_of(found[0])
    if not kind: return None
    with open(path, 'rb') as f: digest = hashlib.file_digest(f, 'sha256').hexdigest()
    return path, f'{digest[:32]}-{token[:8]}.{kind}'


def finish(path, name): os.replace(path, os.path.join(_folder(), name))


def clean():
    """검토가 끝나고 KEEP_DAYS가 지난 파일과 올리다 만 파일을 지운다.

    합작 파트는 완성본을 만들 때 필요하므로 진행도를 리셋하거나 파트를 지울 때까지 남긴다.
    """
    now, folder = time.time(), _folder()
    old = [name for name in os.listdir(folder) if now - os.path.getmtime(os.path.join(folder, name)) > PART_LIFE]
    limit = (datetime.datetime.now() - datetime.timedelta(days=KEEP_DAYS)).strftime(records.TIME_FORMAT)
    in_progress = {row['video'] for row in data._query('SELECT video FROM collab_quest_progress')}
    rows = data._query('SELECT id, file, status, reviewed_at FROM video_submissions WHERE file IS NOT NULL')
    keep = {row['file'] for row in rows
            if row['status'] == 'pending' or row['reviewed_at'] > limit or address(row['id']) in in_progress}
    for name in old:
        if name not in keep: os.remove(os.path.join(folder, name))


def address(submission_id):
    """관리자만 볼 수 있는 파일 주소"""
    return f'{SITE_URL}/api/admin/submissions/{submission_id}/file'


def clean_every_hour():
    while True:
        try: clean()
        except Exception as e: print(f'영상 파일을 정리하지 못함: {e!r}')
        time.sleep(60 * 60)
