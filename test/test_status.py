import base64
import datetime
import io
import json
import os
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
from http.server import BaseHTTPRequestHandler, HTTPServer
from unittest import mock

from main import config
from main.status import app

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DAY, APRIL_FOOLS = datetime.date(2026, 12, 29), datetime.date(2027, 4, 1)


class Discord:
    """프로필 이미지를 바꾸는 요청을 받는 가짜 디스코드"""
    def __init__(self):
        self.images, self.error = [], None

    def __call__(self, request, timeout):
        if self.error: raise self.error
        assert (request.method, request.full_url) == ('PATCH', 'https://discord.com/api/v10/users/@me')
        assert request.get_header('Authorization') == 'Bot token'
        assert request.get_header('Content-type') == 'application/json'
        header, image = json.loads(request.data)['avatar'].split(',')
        assert header == 'data:image/png;base64'
        self.images.append(base64.b64decode(image))
        return io.BytesIO(b'{}')


def image(name):
    with open(os.path.join(app.IMAGE_DIR, name + '.png'), 'rb') as f: return f.read()


class OutageTest(unittest.TestCase):
    def test_only_long_problems_count(self):
        outage = app.Outage(False)
        for now, healthy in ((0, False), (540, False), (600, True), (660, False), (1200, False)):
            outage.update(healthy, now)
            self.assertFalse(outage.active, now)
        outage.update(False, 1260)
        self.assertTrue(outage.active)

    def test_only_long_recovery_counts(self):
        outage = app.Outage(True)
        for now, healthy in ((0, True), (540, True), (600, False), (660, True), (1200, True)):
            outage.update(healthy, now)
            self.assertTrue(outage.active, now)
        outage.update(True, 1260)
        self.assertFalse(outage.active)


class ImageTest(unittest.TestCase):
    def test_priority(self):
        for args, expected in (((True, True, APRIL_FOOLS), 'maintenance'), ((False, True, APRIL_FOOLS), 'outage'),
                               ((False, False, APRIL_FOOLS), 'april'), ((False, False, DAY), 'normal')):
            self.assertEqual(app.choose_image(*args), expected)


class DataTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = tmp.name
        self.discord = Discord()
        path = lambda name: os.path.join(self.dir, name)
        for patch in (mock.patch.object(app, 'AVATAR_PATH', path('avatar.json')),
                      mock.patch.object(config, 'HEARTBEAT_PATH', path('heartbeat.json')),
                      mock.patch.object(config, 'MAINTENANCE_PATH', path('maintenance.json')),
                      mock.patch.dict(os.environ, {'OHPS_TOKEN': 'token'}), mock.patch('builtins.print')):
            patch.start()
            self.addCleanup(patch.stop)


class AvatarTest(DataTest):
    def setUp(self):
        super().setUp()
        patch = mock.patch('urllib.request.urlopen', self.discord)
        patch.start()
        self.addCleanup(patch.stop)

    def test_uploads_only_when_image_changes(self):
        avatar = app.Avatar()
        for now, name in enumerate(('normal', 'normal', 'outage', 'outage', 'normal')): avatar.show(name, now)
        app.Avatar().show('normal', 10)  # 재시작해도 다시 올리지 않는다
        self.assertEqual(self.discord.images, [image('normal'), image('outage'), image('normal')])

    def test_uploads_replaced_image_file(self):
        app.Avatar().show('normal', 0)
        config.write_json(app.AVATAR_PATH, {'image': 'normal', 'sha256': 'old'})
        app.Avatar().show('normal', 0)
        self.assertEqual(len(self.discord.images), 2)

    def test_waits_as_long_as_discord_asks(self):
        avatar = app.Avatar()
        self.discord.error = urllib.error.HTTPError('', 429, 'Too Many Requests', {'Retry-After': '1800'}, io.BytesIO())
        avatar.show('normal', 0)
        self.discord.error = None
        avatar.show('normal', 1799)
        self.assertEqual(self.discord.images, [])
        avatar.show('normal', 1800)
        self.assertEqual(len(self.discord.images), 1)

    def test_retries_after_connection_error(self):
        avatar = app.Avatar()
        self.discord.error = urllib.error.URLError('down')
        avatar.show('normal', 0)
        self.discord.error = None
        avatar.show('normal', 599)
        self.assertEqual(self.discord.images, [])
        avatar.show('normal', 600)
        self.assertEqual(len(self.discord.images), 1)


class ProblemTest(DataTest):
    def setUp(self):
        super().setUp()
        test = self
        self.web_status = 200

        class Web(BaseHTTPRequestHandler):
            def do_GET(self):
                self.send_response(test.web_status if self.path == '/quests' else 404)
                self.end_headers()

            def log_message(self, *args): pass

        self.web = HTTPServer(('127.0.0.1', 0), Web)
        threading.Thread(target=self.web.serve_forever, daemon=True).start()
        self.addCleanup(self.web.server_close)
        self.addCleanup(self.web.shutdown)
        patch = mock.patch.object(app, 'WEB_URL', f'http://127.0.0.1:{self.web.server_port}/quests')
        patch.start()
        self.addCleanup(patch.stop)

    def test_healthy(self):
        config.write_heartbeat()
        self.assertEqual(app.find_problems(), [])

    def test_bot_never_connected(self):
        self.assertEqual(len(app.find_problems()), 1)

    def test_bot_stopped(self):
        config.write_json(config.HEARTBEAT_PATH, time.time() - 121)
        self.assertEqual(len(app.find_problems()), 1)

    def test_web_error(self):
        config.write_heartbeat()
        self.web_status = 503
        self.assertEqual(len(app.find_problems()), 1)


class BotTest(unittest.TestCase):
    def test_heartbeat_and_maintenance_message(self):
        script = '''
import asyncio, os
from types import SimpleNamespace
from unittest import mock
import main.OHPS_helper_ctx as ctx
from main import config

async def run():
    shown = mock.AsyncMock()
    ws = SimpleNamespace(open=False)
    with mock.patch.object(ctx, 'bot', SimpleNamespace(ws=ws, change_presence=shown)):
        await ctx.report_status.coro()
        assert not os.path.exists(config.HEARTBEAT_PATH) and not shown.called
        ws.open = True
        for on in (True, True, False, False):
            config.write_maintenance(on)
            await ctx.report_status.coro()
    assert config.read_heartbeat() > 0
    names = [call.kwargs['activity'] and call.kwargs['activity'].name for call in shown.call_args_list]
    assert names == ['under development', None], names
asyncio.run(run())
'''
        with tempfile.TemporaryDirectory() as tmp:
            env = {**os.environ, 'OHPS_DATA_DIR': tmp, 'PYTHONIOENCODING': 'utf-8', 'OHPS_TOKEN': 'token',
                   **dict.fromkeys(('ALPHA_TIER', 'BETA_TIER', 'GAMMA_TIER', 'DELTA_TIER', 'TEST_CHANNEL', 'OHPS_SERVER_ID'), '1')}
            result = subprocess.run([sys.executable, '-c', script], cwd=ROOT, env=env, encoding='utf-8', capture_output=True)
        self.assertEqual(result.returncode, 0, result.stderr)
