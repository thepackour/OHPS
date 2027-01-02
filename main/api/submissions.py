"""웹사이트에서 영상을 제출하고, 관리자가 검토한다. 승인하면 records.py로 클리어를 넣는다."""
import datetime
import json
import re
import urllib.parse

from fastapi import APIRouter, Depends, Request

from main.api import data, records, session, uploads
from main.api.register import back, read_form

# 거절한 이유. 화면의 문구는 main/web/data.py에 있다
REASONS = ('one-hand', 'strict', 'camera', 'video', 'other')
MAX_PENDING = 100
# 유저가 영상 화면에 표시한 곳. 폼과 표의 이름이 같다
BOXES = ('keyviewer', 'handcam')
MIN_REFERENCE = 20  # 기준 영상의 플레이는 이보다 길어야 한다(초)

router = APIRouter(prefix='/api')


def clean_video(text):
    """유튜브 링크를 한 가지 형식으로 바꾼다. 유튜브 영상이 아니면 None"""
    text = text.strip()
    try: url = urllib.parse.urlsplit(text if '://' in text else 'https://' + text)
    except ValueError: return None
    query, host = dict(urllib.parse.parse_qsl(url.query)), (url.hostname or '').removeprefix('www.')
    video = None
    if url.scheme not in ('https', 'http'): return None
    if host == 'youtu.be': video = url.path[1:].split('/')[0]
    elif host in ('youtube.com', 'm.youtube.com', 'music.youtube.com'):
        kind, _, rest = url.path[1:].partition('/')
        video = query.get('v') if kind == 'watch' else rest.split('/')[0] if kind in ('shorts', 'live', 'embed') else None
    if not video or not re.fullmatch(r'[A-Za-z0-9_-]{11}', video): return None
    start = re.fullmatch(r'(?:([0-9]{1,2})h)?(?:([0-9]{1,4})m)?(?:([0-9]{1,6})s?)?', query.get('t') or query.get('start') or '')
    seconds = sum(int(n or 0) * unit for n, unit in zip(start.groups(), (3600, 60, 1))) if start else 0
    return f'https://www.youtube.com/watch?v={video}' + (f'&t={seconds}' if seconds else '')


def clean_box(text):
    """'왼쪽,위,너비,높이'를 화면 크기의 %로 적은 네모. 표시하지 않았으면 None, 잘못됐으면 ValueError"""
    if not text: return None
    if not re.fullmatch(r'[0-9]{1,3}(\.[0-9])?(,[0-9]{1,3}(\.[0-9])?){3}', text): raise ValueError(text)
    # 소수 첫째 자리까지라서 10배 하면 정수로 비교할 수 있다
    x, y, width, height = (round(float(n) * 10) for n in text.split(','))
    if min(width, height) < 20 or x + width > 1000 or y + height > 1000: raise ValueError(text)
    return text


def clean_range(start, end):
    """관리자가 '분:초'로 적은 플레이의 (시작, 끝)을 초로 바꾼다. 둘 다 비었으면 None, 잘못됐으면 ValueError"""
    if not start and not end: return None
    seconds = []
    for text in (start, end):
        found = re.fullmatch(r'([0-9]{1,3}):([0-5]?[0-9](?:\.[0-9])?)', text)
        if not found: raise ValueError(text)
        seconds.append(int(found[1]) * 60 + float(found[2]))
    if seconds[1] - seconds[0] < MIN_REFERENCE: raise ValueError(end)
    return seconds


def _is_open(quest):
    """영상을 받는 퀘스트. 이벤트 퀘스트는 진행 중일 때만 받는다"""
    if quest['type'] != data.EVENT: return True
    event = data.get_event()
    return bool(event) and event['quest_id'] == quest['id']


def _find_target(con, user, target):
    """제출할 곳을 (level_id, part, challenge)로 찾는다. 제출할 수 없으면 이유를 문자열로 돌려준다"""
    kind, _, value = target.partition(':')
    if kind == 'challenge':
        if records.challenge_tier(value) != user['tier'] - 1: return 'wrong'
        if records._one(con, 'SELECT id FROM challenge_submission WHERE user_id = ? AND level = ?', user['id'], value): return 'already'
        return None, None, value

    part = None
    if kind == 'part':
        quest_id, _, part = value.partition(':')
        found = records.find_part(int(quest_id), part) if re.fullmatch('[0-9]{1,9}', quest_id) else None
        if not found: return 'wrong'
        level_id = found[1]['id']
        if records.is_part_done(con, int(quest_id), part): return 'taken'
        # 같은 파트를 여러 명이 준비하지 않게, 검토 중인 파트는 먼저 낸 유저의 것으로 둔다
        if records._one(con, "SELECT id FROM video_submissions WHERE level_id = ? AND part = ? AND status = 'pending' AND user_id != ?",
                        level_id, part, user['id']): return 'taken'
    elif kind == 'level' and re.fullmatch('[0-9]{1,9}', value):
        level_id = int(value)
        quest = records._one(con, 'SELECT quests.* FROM quests JOIN levels ON quest_id = quests.id WHERE levels.id = ?', level_id)
        if not quest or quest['type'] == data.COLLAB or not _is_open(quest): return 'wrong'
    else: return 'wrong'
    if records._one(con, 'SELECT id FROM level_clears WHERE user_id = ? AND level_id = ?', user['id'], level_id): return 'already'
    return level_id, part, None


def _submit(user_id, target, video, upload, boxes):
    """유튜브 링크와 올려 둔 파일 중 하나만 받는다"""
    if video and upload: return 'wrong'
    part_path = file = None
    if upload:
        found = uploads.check(user_id, upload)
        if not found: return 'wrong-file'
        part_path, file = found
        video = ''
    else:
        video = clean_video(video)
        if not video: return 'wrong-video'
    try: boxes = [clean_box(box) for box in boxes]
    except ValueError: return 'wrong'
    with records._transaction() as (con, _):
        user = records._one(con, 'SELECT id, tier FROM users WHERE id = ?', user_id)
        if not user: return None
        found = _find_target(con, user, target)
        if isinstance(found, str): return found
        level_id, part, challenge = found
        pending = con.execute("SELECT level_id, challenge FROM video_submissions WHERE user_id = ? AND status = 'pending'", (user_id,)).fetchall()
        if (level_id, challenge) in [tuple(row) for row in pending]: return 'already'
        if len(pending) >= MAX_PENDING: return 'error'
        con.execute('INSERT INTO video_submissions (user_id, level_id, part, challenge, video, file, created_at, keyviewer, handcam) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)',
                    (user_id, level_id, part, challenge, video, file, datetime.datetime.now().strftime(records.TIME_FORMAT), *boxes))
        if file: uploads.finish(part_path, file)  # 실패하면 제출도 저장되지 않는다
    return 'submitted'


@router.post('/submit')
def submit(request: Request, form: dict = Depends(read_form)):
    lang, target, quest = form.get('lang'), form.get('target', ''), form.get('quest', '')
    to = ('submit/tier' if form.get('tier') else f'submit?quest={quest}' if re.fullmatch('[0-9]{1,9}', quest) else 'submit')
    user = session.read(request, 'user')
    return back(lang, user and _submit(user['id'], target, form.get('video', ''), form.get('upload', ''), [form.get(box) for box in BOXES]), to)


def _query(where, params=(), order='submissions.id DESC'):
    """제출마다 레벨과 퀘스트 이름을 붙인다"""
    challenges = {level['id']: level for levels in data.get_challenges().values() for level in levels}
    rows = data._query(f'''
        SELECT submissions.*, users.username, levels.artist, levels.song, levels.creator, levels.url, levels.exp, levels.quest_id,
               quests.name AS quest, quests.req, quests.type FROM video_submissions AS submissions
        LEFT JOIN users ON users.id = submissions.user_id
        LEFT JOIN levels ON levels.id = submissions.level_id LEFT JOIN quests ON quests.id = levels.quest_id
        WHERE {where} ORDER BY {order}
    ''', params)
    for row in rows:
        row['has_file'] = bool(row['file'] and uploads.path_of(row['file']))
        if row['challenge']: row.update({key: challenges.get(row['challenge'], {}).get(key) for key in ('artist', 'song', 'creator', 'url')})
    return rows


@router.get('/submissions')
def mine(request: Request):
    """로그인한 유저가 제출할 수 있는지 고르는 데 필요한 기록과 제출한 영상. 로그인하지 않았으면 None"""
    user = session.read(request, 'user')
    if not user: return None
    users = data._query('SELECT tier FROM users WHERE id = ?', (user['id'],))
    if not users: return {'registered': False}
    # 검토한 관리자는 유저에게 보여주지 않는다
    hidden = ('admin_id', 'admin_name', 'user_id', 'username', 'file')
    return {
        'registered': True, 'limits': uploads.LIMITS, 'tier': users[0]['tier'],
        'cleared': [row['level_id'] for row in data._query('SELECT level_id FROM level_clears WHERE user_id = ?', (user['id'],))],
        'challenges': [row['level'] for row in data._query('SELECT level FROM challenge_submission WHERE user_id = ?', (user['id'],))],
        'pending_parts': [f"{row['quest_id']}:{row['part']}" for row in data._query('''
            SELECT quest_id, part FROM video_submissions JOIN levels ON levels.id = level_id WHERE status = 'pending' AND part IS NOT NULL
        ''')],
        'submissions': [{key: value for key, value in row.items() if key not in hidden}
                        for row in _query('submissions.user_id = ?', (user['id'],))],
    }


def count_pending():
    return data._query("SELECT COUNT(*) AS count FROM video_submissions WHERE status = 'pending'")[0]['count']


def get_all():
    """검토를 기다리는 제출을 먼저 낸 순서로, 검토한 제출은 최근 30개까지"""
    pending = _query("status = 'pending'", order='submissions.id')
    videos = {}
    # 파일 이름은 내용의 해시로 시작한다
    def key(row): return row['file'].split('-')[0] if row['file'] else row['video'].split('&')[0]
    for row in data._query('SELECT id, video, file FROM video_submissions'): videos.setdefault(key(row), []).append(row['id'])
    checks = {row['submission_id']: row for row in data._query('SELECT * FROM video_checks')}
    hands = {row['submission_id']: {'seen': row['seen']} for row in data._query('SELECT * FROM hand_checks')}
    syncs = {row['submission_id']: json.loads(row['result']) for row in data._query('SELECT * FROM sync_checks')}
    current = {row['id']: row['reference_id'] for row in data._query(
        f"SELECT id, ({data.CURRENT_REFERENCE}) AS reference_id FROM video_submissions AS submissions WHERE status = 'pending'")}
    references = data._query('SELECT id, level_id, challenge, state, admin_name, created_at FROM level_references ORDER BY id')
    for row in pending:
        row['same_video'] = len(videos[key(row)]) - 1
        same_map = [reference for reference in references
                    if (reference['level_id'], reference['challenge']) == (row['level_id'], row['challenge'])]
        row['reference'] = next((reference for reference in same_map if reference['id'] == current[row['id']]), None)
        row['new_reference'] = same_map[-1]['state'] if same_map and same_map[-1] is not row['reference'] else None
        row['hands'], row['sync'] = hands.get(row['id']), syncs.get(row['id'])
        check = checks.get(row['id'])
        # 기준이 바뀌었으면 예전 결과는 보여주지 않는다
        row['check'] = json.loads(check['result']) if check and check['reference_id'] == current[row['id']] else None
    return {'pending': pending, 'reviewed': _query("status != 'pending'", order='reviewed_at DESC, submissions.id DESC LIMIT 30')}


def get_file(submission_id):
    """(위치, 형식). 파일로 낸 영상이 아니거나 이미 지웠으면 None"""
    rows = data._query('SELECT file FROM video_submissions WHERE id = ? AND file IS NOT NULL', (submission_id,))
    path = rows and uploads.path_of(rows[0]['file'])
    return (path, uploads.TYPES[path.rsplit('.', 1)[1]]) if path else None


def _review(con, admin, submission_id, status, reason=None, note=None):
    con.execute('UPDATE video_submissions SET status = ?, reason = ?, note = ?, admin_id = ?, admin_name = ?, reviewed_at = ? WHERE id = ?',
                (status, reason, note, admin['id'], admin['username'], datetime.datetime.now().strftime(records.TIME_FORMAT), submission_id))


def _find_pending(con, submission_id):
    return records._one(con, "SELECT * FROM video_submissions WHERE id = ? AND status = 'pending'", submission_id)


def approve(admin, submission_id, exp=None, play=None):
    """(결과, 유저 ID, 새 티어). 클리어를 넣지 못하면 제출은 검토 중으로 남는다. play가 있으면 이 영상을 맵의 기준으로 쓴다"""
    with records._transaction() as (con, tasks):
        row = _find_pending(con, submission_id)
        if not row: return 'reviewed', None, None
        # 합작 파트는 맵의 일부만 플레이하므로 기준이 될 수 없다
        if play and (not row['file'] or row['part'] or not uploads.path_of(row['file'])): return 'wrong', None, None
        clear, tier = (con, tasks, admin, row['user_id']), None
        if row['challenge']: result, tier = records.try_challenge_clear(*clear, row['challenge'], row['created_at'])
        elif row['part']:
            level = records._one(con, 'SELECT quest_id FROM levels WHERE id = ?', row['level_id'])
            video = uploads.address(submission_id) if row['file'] else row['video']
            result = records.try_part(*clear, level['quest_id'], row['part'], video, row['created_at']) if level else 'wrong'
        else: result = records.try_level_clear(*clear, row['level_id'], row['created_at'], exp)
        if result not in ('wrong', 'already', 'taken'):
            _review(con, admin, submission_id, 'approved')
            if play:
                con.execute('INSERT INTO level_references (level_id, challenge, submission_id, start, end, admin_id, admin_name, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)',
                            (row['level_id'], row['challenge'], submission_id, *play, admin['id'], admin['username'],
                             datetime.datetime.now().strftime(records.TIME_FORMAT)))
    return result, row['user_id'], tier


def reject(admin, submission_id, reason, note):
    with records._transaction() as (con, _):
        row = _find_pending(con, submission_id)
        if not row: return 'reviewed'
        _review(con, admin, submission_id, 'rejected', reason, note)
        level = records._one(con, 'SELECT artist, song FROM levels WHERE id = ?', row['level_id'])
        name = row['challenge'] or (records._title(level) if level else '없는 레벨') + (f"ㅣ{row['part']}" if row['part'] else '')
        records._log(con, admin, row['user_id'], f'영상 제출 거절: {name}')
    return 'rejected'
