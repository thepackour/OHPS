"""디스코드 API. 로그인한 유저의 정보를 받고, OHPS 서버에 있는지 확인하고, 티어 역할을 주고, 봇 프로필 이미지를 바꾼다."""
import base64
import json
import os
import urllib.error
import urllib.parse
import urllib.request

from main.config import SITE_URL

AUTHORIZE_URL = 'https://discord.com/oauth2/authorize'
API_URL = 'https://discord.com/api/v10'
REDIRECT_URI = SITE_URL + '/api/auth/callback'

UNKNOWN_MEMBER, UNKNOWN_USER = 10007, 10013


class NotMember(Exception):
    """OHPS 디스코드 서버에 없는 유저"""


def _call(method, path, authorization=None, form=None, data=None):
    headers = {'User-Agent': f'DiscordBot ({SITE_URL}, 1.0)'}
    if authorization: headers['Authorization'] = authorization
    body = urllib.parse.urlencode(form).encode() if form else b'' if method == 'PUT' else None
    if data is not None:
        headers['Content-Type'] = 'application/json'
        body = json.dumps(data).encode()
    request = urllib.request.Request(API_URL + path, data=body, headers=headers, method=method)
    with urllib.request.urlopen(request, timeout=10) as res:
        text = res.read()
    return json.loads(text) if text else None


def _call_member(method, user_id, path=''):
    server_id, token = os.environ['OHPS_SERVER_ID'], os.environ['OHPS_TOKEN']
    try:
        return _call(method, f'/guilds/{server_id}/members/{user_id}{path}', f'Bot {token}')
    except urllib.error.HTTPError as e:
        with e:
            if e.code == 404 and json.load(e).get('code') in (UNKNOWN_MEMBER, UNKNOWN_USER): raise NotMember() from None
        raise


def authorize_url(state, challenge):
    # identify는 ID와 이름만 준다. 이메일은 받지 않는다
    return AUTHORIZE_URL + '?' + urllib.parse.urlencode({
        'response_type': 'code', 'client_id': os.environ['OHPS_CLIENT_ID'], 'scope': 'identify',
        'redirect_uri': REDIRECT_URI, 'state': state,
        'code_challenge': challenge, 'code_challenge_method': 'S256',
    })


def login(code, verifier):
    """인증이 끝난 유저의 {'id', 'username'}. 디스코드 토큰은 저장하지 않는다."""
    token = _call('POST', '/oauth2/token', form={
        'grant_type': 'authorization_code', 'code': code, 'redirect_uri': REDIRECT_URI, 'code_verifier': verifier,
        'client_id': os.environ['OHPS_CLIENT_ID'], 'client_secret': os.environ['OHPS_CLIENT_SECRET'],
    })
    user = _call('GET', '/users/@me', f"Bearer {token['access_token']}")
    return {'id': user['id'], 'username': user['username']}


def get_roles(user_id):
    """유저가 가진 역할 ID들. 서버에 없는 유저면 NotMember"""
    return _call_member('GET', user_id)['roles']


def is_member(user_id):
    try:
        _call_member('GET', user_id)
        return True
    except NotMember:
        return False


def give_delta_tier(user_id):
    """δ 티어 역할을 준다. 서버에 없는 유저면 NotMember"""
    _call_member('PUT', user_id, f"/roles/{os.environ['DELTA_TIER']}")


def set_tier(user_id, tier):
    """티어 역할을 하나만 남긴다. 서버에 없는 유저면 NotMember"""
    tiers = [os.environ[name] for name in ('ALPHA_TIER', 'BETA_TIER', 'GAMMA_TIER', 'DELTA_TIER')]
    target, roles = tiers[tier - 1], get_roles(user_id)
    # 새 역할을 먼저 줘서, 도중에 실패해도 티어 역할이 하나도 없는 때가 없게 한다
    if target not in roles: _call_member('PUT', user_id, f'/roles/{target}')
    for role in tiers:
        if role != target and role in roles: _call_member('DELETE', user_id, f'/roles/{role}')


def set_avatar(png):
    image = 'data:image/png;base64,' + base64.b64encode(png).decode()
    _call('PATCH', '/users/@me', f"Bot {os.environ['OHPS_TOKEN']}", data={'avatar': image})
