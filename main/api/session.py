"""서명한 쿠키. 내용은 유저도 볼 수 있지만 고치면 서명이 맞지 않아 버려진다."""
import base64
import hashlib
import hmac
import json
import os
import time

from main.config import SITE_URL

SECURE = SITE_URL.startswith('https://')
# __Host-가 붙은 쿠키는 다른 서브도메인에서 덮어쓸 수 없다
PREFIX = '__Host-ohps-' if SECURE else 'ohps-'


def _sign(name, payload):
    # 쿠키 이름까지 서명해서 로그인 도중의 쿠키를 로그인된 쿠키로 쓰지 못하게 한다
    key = hashlib.sha256(b'ohps cookie ' + os.environ['OHPS_CLIENT_SECRET'].encode()).digest()
    return hmac.new(key, f'{name}.{payload}'.encode(), hashlib.sha256).hexdigest()


def write(response, name, value, seconds):
    payload = base64.urlsafe_b64encode(json.dumps({**value, 'until': int(time.time()) + seconds}).encode()).decode()
    response.set_cookie(PREFIX + name, f'{payload}.{_sign(name, payload)}', max_age=seconds,
                        path='/', secure=SECURE, httponly=True, samesite='lax')


def read(request, name):
    payload, _, signature = request.cookies.get(PREFIX + name, '').partition('.')
    if not signature or not hmac.compare_digest(signature.encode(), _sign(name, payload).encode()): return None
    value = json.loads(base64.urlsafe_b64decode(payload))
    return value if value['until'] > time.time() else None


def clear(response, name):
    response.delete_cookie(PREFIX + name, path='/', secure=SECURE, httponly=True, samesite='lax')
