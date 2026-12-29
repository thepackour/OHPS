"""디스코드로 로그인하고 유저를 등록한다. 봇의 /register와 /details가 하던 일이다."""
import base64
import hashlib
import hmac
import re
import secrets
import urllib.parse

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import RedirectResponse

from main.api import data, discord, session
from main.config import SITE_URL

DAY = 24 * 60 * 60
# users 테이블의 칸 길이
MAX_LENGTH = {'main_hand': 255, 'number_of_keys': 255, 'multi_input_direction': 255, 'details': 1023}
OPTIONAL = {'details'}
RETURN_TO = re.compile(r'register|submit(/tier|\?quest=[0-9]{1,9})?')

router = APIRouter(prefix='/api')


def back(lang, result=None, to='register'):
    """to 화면으로 돌아간다. lang이 admin이면 관리자 화면이다. result는 화면에 보여줄 결과다"""
    if lang == 'admin': return RedirectResponse('/admin', status_code=303)
    if result: to += f"{'&' if '?' in to else '?'}result={result}"
    return RedirectResponse(f"{'/en' if lang == 'en' else ''}/{to}", status_code=303)


def clean_details(form):
    return {key: form.get(key, '').replace('\r\n', '\n').strip() or None for key in MAX_LENGTH}


async def read_form(request: Request):
    # 다른 사이트나 다른 서브도메인에서 대신 보낸 요청은 받지 않는다
    if request.headers.get('origin') != SITE_URL: raise HTTPException(403)
    if int(request.headers.get('content-length') or 0) > 20000: raise HTTPException(413)
    return dict(urllib.parse.parse_qsl((await request.body()).decode(errors='replace')))


@router.get('/auth/login')
def login(lang: str = 'ko', to: str = 'register'):
    # 로그인한 뒤 돌아갈 화면. 다른 사이트로 보내지 못하게 정해진 것만 받는다
    if not RETURN_TO.fullmatch(to): to = 'register'
    state, verifier = secrets.token_urlsafe(32), secrets.token_urlsafe(48)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b'=').decode()
    response = RedirectResponse(discord.authorize_url(state, challenge), status_code=303)
    session.write(response, 'login', {'state': state, 'verifier': verifier, 'lang': lang, 'to': to}, 600)
    return response


@router.get('/auth/callback')
def callback(request: Request, state: str = '', code: str = ''):
    started = session.read(request, 'login')
    if not started or not hmac.compare_digest(started['state'].encode(), state.encode()): return back('ko', 'error')
    if code:
        try:
            user = discord.login(code, started['verifier'])
        except OSError as e:
            print(f'디스코드 로그인 실패: {e}')
            response = back(started['lang'], 'error')
        else:
            response = back(started['lang'], to=started.get('to', 'register'))
            session.write(response, 'user', user, 7 * DAY)
    else: response = back(started['lang'], to=started.get('to', 'register'))  # 디스코드 화면에서 취소함
    session.clear(response, 'login')
    return response


@router.post('/auth/logout')
def logout(form: dict = Depends(read_form)):
    response = back(form.get('lang'))
    session.clear(response, 'user')
    return response


@router.get('/auth/user')
def user(request: Request):
    """로그인한 유저의 이름. 모든 화면에서 부르므로 DB와 디스코드를 쓰지 않는다"""
    user = session.read(request, 'user')
    return user and {'username': user['username']}


@router.get('/me')
def me(request: Request):
    """로그인한 유저. profile은 등록한 내용이고, 등록하지 않았으면 None"""
    user = session.read(request, 'user')
    if not user: return None
    profile = data.find_user(user['id'])
    return {'id': user['id'], 'username': user['username'], 'profile': profile,
            'member': bool(profile) or discord.is_member(user['id'])}


@router.post('/register')
def register(request: Request, form: dict = Depends(read_form)):
    lang = form.get('lang')
    user = session.read(request, 'user')
    if not user: return back(lang)

    details = clean_details(form)
    for key, value in details.items():
        if value is None and key not in OPTIONAL or value and len(value) > MAX_LENGTH[key]: return back(lang, 'wrong')

    if data.find_user(user['id']):
        data.save_user(user, details)
        return back(lang, 'submitted')
    try:
        # 역할을 먼저 준다. 여기서 실패하면 등록되지 않으므로 다시 시도할 수 있다
        discord.give_delta_tier(user['id'])
    except discord.NotMember:
        return back(lang)
    except OSError as e:
        print(f'티어 역할을 주지 못함: {e}')
        return back(lang, 'error')
    data.save_user(user, details)
    return back(lang, 'registered')
