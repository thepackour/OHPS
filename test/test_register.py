import base64
import hashlib
import io
import json
import os
import sqlite3
import subprocess
import sys
import tempfile
import unittest
import urllib.error
import urllib.parse
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ENV = {'OHPS_CLIENT_ID': '10', 'OHPS_CLIENT_SECRET': 'secret', 'OHPS_TOKEN': 'token', 'OHPS_SERVER_ID': '20',
       'DELTA_TIER': '30'}
FORM = {'main_hand': 'Left', 'number_of_keys': '4', 'multi_input_direction': 'L to R', 'details': ''}


class Response(io.BytesIO):
    pass


class FakeDiscord:
    """디스코드 대신 답한다. members는 서버에 있는 유저 ID, calls는 받은 요청이다"""
    def __init__(self):
        self.members, self.calls, self.down = {'1'}, [], False

    def __call__(self, request, timeout):
        path = request.full_url.removeprefix('https://discord.com/api/v10')
        self.calls.append((request.method, path, request.headers.get('Authorization'),
                           dict(urllib.parse.parse_qsl((request.data or b'').decode()))))
        if self.down: raise urllib.error.URLError('down')
        if path == '/oauth2/token': return Response(b'{"access_token": "user-token"}')
        if path == '/users/@me': return Response(b'{"id": "1", "username": "jiseong", "email": null}')
        if path.split('/')[4] in self.members: return Response(b'' if request.method == 'PUT' else b'{}')
        raise urllib.error.HTTPError(request.full_url, 404, '', {}, io.BytesIO(b'{"code": 10007}'))


class ApiTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        subprocess.run([sys.executable, '-c', 'import main.db'], cwd=ROOT, check=True, capture_output=True,
                       env={**os.environ, 'OHPS_DATA_DIR': tmp.name, 'PYTHONIOENCODING': 'utf-8'})
        cls.db_path = os.path.join(tmp.name, 'ohps.db')

    def setUp(self):
        from main.api import app, data
        self.app, self.discord, self.cookies = app.app, FakeDiscord(), {}
        for patch in (mock.patch.dict(os.environ, ENV), mock.patch.object(data, 'DB_PATH', self.db_path),
                      mock.patch('urllib.request.urlopen', self.discord)):
            patch.start()
            self.addCleanup(patch.stop)
        self.query('DELETE FROM users')

    def query(self, sql):
        con = sqlite3.connect(self.db_path)
        try:
            rows = con.execute(sql).fetchall()
            con.commit()
            return rows
        finally: con.close()

    def request(self, method, path, form=None, origin='https://ohps.sublumen.xyz', body=None):
        """서버를 띄우지 않고 앱을 직접 부른다. 브라우저처럼 쿠키를 기억한다"""
        import asyncio
        path, _, query = path.partition('?')
        headers = [(b'cookie', '; '.join(f'{k}={v}' for k, v in self.cookies.items()).encode())]
        if origin: headers.append((b'origin', origin.encode()))
        sent = []
        if body is None: body = urllib.parse.urlencode(form or {}).encode()

        async def receive():
            nonlocal body
            # 본문을 다 준 뒤에는 연결이 끊길 때까지 기다린다. 바로 답하면 파일을 보내는 응답이 끝나지 않는다
            if body is None: await asyncio.Event().wait()
            message, body = {'type': 'http.request', 'body': body, 'more_body': False}, None
            return message
        async def send(message): sent.append(message)
        asyncio.run(self.app({'type': 'http', 'asgi': {'version': '3.0'}, 'http_version': '1.1', 'method': method,
                              'scheme': 'https', 'path': path, 'raw_path': path.encode(), 'root_path': '',
                              'query_string': query.encode(), 'headers': headers,
                              'client': ('127.0.0.1', 1), 'server': ('ohps.sublumen.xyz', 443)}, receive, send))
        self.set_cookies = [v.decode() for k, v in sent[0]['headers'] if k == b'set-cookie']
        for cookie in self.set_cookies:
            name, _, value = cookie.split(';')[0].partition('=')
            if 'Max-Age=0' in cookie: self.cookies.pop(name, None)
            else: self.cookies[name] = value
        location = dict(sent[0]['headers']).get(b'location', b'').decode()
        return sent[0]['status'], location or b''.join(m.get('body', b'') for m in sent[1:]).decode()

    def login(self, lang='ko'):
        url = self.request('GET', f'/api/auth/login?lang={lang}')[1]
        self.asked = dict(urllib.parse.parse_qsl(url.split('?')[1]))
        return self.request('GET', f"/api/auth/callback?code=abc&state={self.asked['state']}")

    def me(self): return json.loads(self.request('GET', '/api/me')[1])


class RegisterTest(ApiTest):
    def test_login(self):
        self.assertIsNone(self.me())
        self.assertEqual(self.login('en'), (303, '/en/register'))
        self.assertEqual(self.asked['scope'], 'identify')
        sent = self.discord.calls[0][3]
        self.assertEqual(sent['redirect_uri'], 'https://ohps.sublumen.xyz/api/auth/callback')
        challenge = base64.urlsafe_b64encode(hashlib.sha256(sent['code_verifier'].encode()).digest()).decode()
        self.assertEqual(self.asked['code_challenge'], challenge.rstrip('='))
        for cookie in self.set_cookies:
            for part in ('__Host-', 'HttpOnly', 'Secure', 'SameSite=lax', 'Path=/'): self.assertIn(part, cookie)
        self.assertEqual(self.me(), {'id': '1', 'username': 'jiseong', 'profile': None, 'member': True})
        self.assertEqual(json.loads(self.request('GET', '/api/auth/user')[1]), {'username': 'jiseong'})
        self.assertEqual(self.request('POST', '/api/auth/logout')[0], 303)
        self.assertEqual(self.request('GET', '/api/auth/user')[1], 'null')
        self.assertIsNone(self.me())

    def test_login_must_be_started_here(self):
        self.request('GET', '/api/auth/login')
        self.assertEqual(self.request('GET', '/api/auth/callback?code=abc&state=other')[1], '/register?result=error')
        self.cookies.clear()
        self.assertEqual(self.request('GET', '/api/auth/callback?code=abc&state=')[1], '/register?result=error')
        self.assertEqual(self.discord.calls, [])
        self.assertIsNone(self.me())

    def test_cancelled_login(self):
        self.request('GET', '/api/auth/login?lang=en')
        state = json.loads(base64.urlsafe_b64decode(self.cookies['__Host-ohps-login'].split('.')[0]))['state']
        self.assertEqual(self.request('GET', f'/api/auth/callback?error=access_denied&state={state}')[1], '/en/register')
        self.assertIsNone(self.me())

    def test_forged_cookies(self):
        self.login()
        name, (payload, signature) = '__Host-ohps-user', self.cookies['__Host-ohps-user'].split('.')
        other = base64.urlsafe_b64encode(json.dumps({'id': '2', 'username': 'x', 'until': 9e12}).encode()).decode()
        self.request('GET', '/api/auth/login')
        for value in (f'{other}.{signature}', other, f'{other}.', self.cookies['__Host-ohps-login'], 'é.é'):
            with self.subTest(value):
                self.cookies[name] = value
                self.assertIsNone(self.me())
        self.cookies[name] = f'{payload}.{signature}'
        self.assertEqual(self.me()['id'], '1')
        with mock.patch('time.time', return_value=9e10): self.assertIsNone(self.me())

    def test_register_and_edit(self):
        self.login()
        self.assertEqual(self.request('POST', '/api/register', FORM), (303, '/register?result=registered'))
        self.assertEqual(self.discord.calls[-1][:3], ('PUT', '/guilds/20/members/1/roles/30', 'Bot token'))
        self.assertEqual(self.query('SELECT id, username, exp, tier, main_hand, details FROM users'),
                         [('1', 'jiseong', 0, 4, 'Left', None)])

        self.query('UPDATE users SET exp = 500, tier = 2')
        calls = len(self.discord.calls)
        edited = {**FORM, 'main_hand': 'Right', 'details': '<b>\r\n한글 & +', 'lang': 'en'}
        self.assertEqual(self.request('POST', '/api/register', edited)[1], '/en/register?result=submitted')
        self.assertEqual(self.query('SELECT exp, tier, main_hand, details FROM users'), [(500, 2, 'Right', '<b>\n한글 & +')])
        self.assertEqual(len(self.discord.calls), calls)
        self.assertEqual(self.me()['profile']['main_hand'], 'Right')

    def test_not_registered(self):
        self.assertEqual(self.request('POST', '/api/register', FORM), (303, '/register'))
        self.login()
        self.assertEqual(self.request('POST', '/api/register', FORM, origin='https://act.sublumen.xyz')[0], 403)
        self.assertEqual(self.request('POST', '/api/register', FORM, origin=None)[0], 403)
        for wrong in ({'main_hand': ' '}, {'number_of_keys': 'a' * 256}, {'details': 'a' * 1024}):
            self.assertEqual(self.request('POST', '/api/register', {**FORM, **wrong})[1], '/register?result=wrong')
        self.discord.down = True
        self.assertEqual(self.request('POST', '/api/register', FORM)[1], '/register?result=error')
        self.discord.down, self.discord.members = False, set()
        self.assertEqual(self.request('POST', '/api/register', FORM), (303, '/register'))
        self.assertFalse(self.me()['member'])
        self.assertEqual(self.query('SELECT * FROM users'), [])


if __name__ == '__main__':
    unittest.main()
