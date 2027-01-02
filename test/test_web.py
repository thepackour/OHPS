import hashlib
import json
import os
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PAGES = ('/', '/quests', '/collab', '/levels', '/tiers', '/register', '/submit', '/submit?quest=1', '/submit?quest=7', '/submit/tier')


class WebTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import uvicorn
        from main.api import app as api, data as api_data
        from main.web import app, data
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        subprocess.run([sys.executable, '-c', 'import main.db'], cwd=ROOT, check=True, capture_output=True,
                       env={**os.environ, 'OHPS_DATA_DIR': tmp.name, 'PYTHONIOENCODING': 'utf-8'})
        cls.data, cls.api_data = data, api_data
        cls.db_path = os.path.join(tmp.name, 'ohps.db')
        cls.event_path = os.path.join(tmp.name, 'event_quest_info.json')
        api_data.DB_PATH, api_data.EVENT_QUEST_INFO_PATH = cls.db_path, cls.event_path

        def serve(asgi):
            server = uvicorn.Server(uvicorn.Config(asgi, port=0, log_level='error'))
            thread = threading.Thread(target=server.run)
            thread.start()
            cls.addClassCleanup(thread.join)
            cls.addClassCleanup(setattr, server, 'should_exit', True)
            deadline = time.time() + 10
            while not server.started and time.time() < deadline: time.sleep(0.05)
            return f'http://127.0.0.1:{server.servers[0].sockets[0].getsockname()[1]}'

        cls.api_url, cls.web_url = serve(api.app), serve(app.app)
        data.API_URL = cls.api_url

    def get(self, path, base=None):
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        try:
            with opener.open(urllib.request.Request((base or self.web_url) + path, headers={'Cookie': 'a=b'})) as res: return res.status, res.read().decode()
        except urllib.error.HTTPError as e:
            with e: return e.code, e.read().decode()

    def execute(self, sql):
        con = sqlite3.connect(self.db_path)
        con.executescript(sql)
        con.close()

    def test_pages_in_both_languages(self):
        for page in PAGES:
            for prefix, lang in (('', 'ko'), ('/en', 'en')):
                with self.subTest(prefix + page):
                    status, html = self.get(prefix + page)
                    self.assertEqual(status, 200)
                    self.assertIn(f'<html lang="{lang}">', html)

    def test_css_address_has_version(self):
        with open(os.path.join(ROOT, 'main', 'web', 'static', 'style.css'), 'rb') as f:
            version = hashlib.sha256(f.read()).hexdigest()[:10]
        self.assertIn(f'/static/style.css?v={version}"', self.get('/')[1])
        self.assertEqual(self.get(f'/static/style.css?v={version}')[0], 200)

    def test_quests_follow_db(self):
        self.execute("UPDATE quests SET name = '<b>바뀐 이름' WHERE id = 1")
        self.addCleanup(self.execute, "UPDATE quests SET name = 'It''s beginning!' WHERE id = 1")
        html = self.get('/quests')[1]
        self.assertIn('&lt;b&gt;바뀐 이름', html)
        self.assertNotIn('DU;ETude', html)
        self.assertEqual(html.count('<article'), 18)

    def test_open_event_is_shown(self):
        with open(self.event_path, encoding='utf-8') as f: info = json.load(f)
        self.addCleanup(self.write_event, info)
        self.write_event({**info, 'open': True})
        self.assertIn('DU;ETude', self.get('/quests')[1])

    def write_event(self, info):
        with open(self.event_path, 'w', encoding='utf-8') as f: json.dump(info, f)

    def test_collab_progress(self):
        self.execute("""
        INSERT INTO level_clears (id, user_id, level_id) VALUES (1, '1', 26);
        INSERT INTO collab_quest_progress (level_clear_id, part, video) VALUES (1, '2-A-3', '');
        """)
        self.addCleanup(self.execute, 'DELETE FROM collab_quest_progress; DELETE FROM level_clears')
        quest = self.data.get_collab_quests()[0]
        done = [(n, row['name'], k) for n, level in enumerate(quest['levels'], 1) for row in level['rows']
                for k, tile in enumerate(row['tiles'], 1) if tile['done']]
        self.assertEqual(done, [(2, 'A', 3)])

    def test_charts_are_connected(self):
        quests = self.data.get_quests()
        track = self.data.get_track(quests)
        names = {str(quest['id']): quest['name'] for quest in quests}
        for quest_id, chart in self.data._load_charts().items():
            self.assertEqual(names[quest_id], chart['name'])
        ends = [(chart['tiles'][0]['edge'].split('L')[0][1:], chart['tiles'][-1]['edge'].split('L')[-1])
                for chart in track['charts']]
        for (_, end), (start, _) in zip(ends, ends[1:]):
            for a, b in zip(end.split(), start.split()): self.assertAlmostEqual(float(a), float(b), delta=.002)

    def test_midspin_goes_back(self):
        self.addCleanup(setattr, self.data, '_load_charts', self.data._load_charts)
        self.data._load_charts = lambda: {'1': {'angles': [0, 90, 999, 0]}}
        chart = self.data.get_track([{'id': 1}])['charts'][0]
        self.assertEqual(chart['line'], 'M1.000 0.000L1.000 -1.000L1.000 0.000L2.000 0.000')
        self.assertEqual([tile['shape'] for tile in chart['tiles']], [None, 'midspin', None, None])

    def test_exp_matches_bot(self):
        from main.calc import minEXP
        self.assertEqual([self.data.min_exp(n) for n in range(1, 61)], [int(minEXP(n)) for n in range(1, 61)])

    def test_register_page(self):
        self.assertIn('href="/api/auth/login?lang=en"', self.get('/en/')[1])
        self.addCleanup(setattr, self.data, 'get_me', self.data.get_me)
        def show(**me):
            self.data.get_me = lambda cookie: {'id': '1', 'username': '<b>x', 'member': True, 'profile': None, **me}
            status, html = self.get('/en/register?result=registered')
            self.assertEqual(status, 200)
            self.assertIn('&lt;b&gt;x', html)
            self.assertIn('Successfully registered!', html)
            return html
        self.assertIn('action="/api/register"', show())
        self.assertNotIn('action="/api/register"', show(member=False))
        # 봇에서 자유롭게 적었던 값도 고를 수 있게 남긴다
        html = show(profile={'main_hand': 'Right', 'number_of_keys': '"4', 'multi_input_direction': '둘 다', 'details': None})
        for checked in ('Right', '둘 다'): self.assertIn(f'value="{checked}" required checked', html)
        self.assertIn('value="&#34;4"', html)
        self.assertEqual(html.count('type="radio"'), 5)

    def test_admin_pages(self):
        from unittest import mock
        from main.api import discord, session
        self.assertEqual(self.get('/admin')[0], 401)
        self.assertIn('/api/auth/login?lang=admin', self.get('/admin/users/1')[1])
        self.execute("""
        INSERT INTO users (id, username, exp) VALUES ('1', '<b>x', 100);
        INSERT INTO level_clears (id, user_id, level_id) VALUES (1, '1', 1), (2, '1', 9999);
        INSERT INTO quest_clears (user_id, quest_id) VALUES ('1', 19);
        """)
        self.addCleanup(self.execute, 'DELETE FROM users; DELETE FROM level_clears; DELETE FROM quest_clears')
        with (mock.patch.object(session, 'read', lambda request, name: {'id': '1', 'username': 'admin'}),
              mock.patch.object(discord, 'get_roles', lambda user_id: ['99']),
              mock.patch.dict(os.environ, {'ADMIN_ROLE': '99'})):
            self.assertIn('&lt;b&gt;x', self.get('/admin')[1])
            self.assertEqual(self.get('/admin/users/2')[0], 404)
            status, html = self.get('/admin/users/1?result=added')
            self.assertEqual(status, 200)
            self.assertIn('클리어를 추가했습니다.', html)
            self.assertNotIn('<option value="1">', html.split('올클리어 추가')[0])  # 이미 깬 레벨은 고를 수 없다
            self.assertIn('없는 레벨', html)
            self.assertIn('<option value="3-1">', html)
            self.assertIn('<option value="7:2-A-1">', html)
            self.execute("INSERT INTO collab_quest_progress (level_clear_id, part, video) VALUES (3, '2-A-1', 'https://a');"
                         "INSERT INTO level_clears (id, user_id, level_id) VALUES (3, '1', 26)")
            self.assertIn('https://a', self.get('/admin/collab')[1])
            self.assertNotIn('<option value="7:2-A-1">', self.get('/admin/users/1')[1])
            self.execute('DELETE FROM collab_quest_progress')
            for path in ('/admin/quests', '/admin/quests/1', '/admin/quests/7', '/admin/quests/19'):
                with self.subTest(path): self.assertEqual(self.get(path)[0], 200)
            self.assertIn('2024.01.24', self.get('/admin/quests/19')[1])
            for path in ('/admin/quests/99', '/admin/quests/x'): self.assertEqual(self.get(path)[0], 404)
            os.environ['ADMIN_ROLE'] = '98'
            self.assertEqual(self.get('/admin/users/1')[0], 403)

    def test_submit_pages(self):
        from unittest import mock
        from main.api import discord, session
        self.assertIn('/api/auth/login?lang=en&to=submit%3Fquest%3D7', self.get('/en/submit?quest=7')[1])
        self.assertIn('href="/en/submit?quest=7" lang="en"', self.get('/submit?quest=7')[1])
        for page in ('/', '/quests', '/collab', '/tiers'): self.assertNotIn('forms.gle', self.get(page)[1])
        with (mock.patch.object(session, 'read', lambda request, name: {'id': '1', 'username': 'x'}),
              mock.patch.object(discord, 'get_roles', lambda user_id: ['99']),
              mock.patch.dict(os.environ, {'ADMIN_ROLE': '99'})):
            self.assertIn('href="/register"><b>등록', self.get('/submit?quest=1')[1])
            self.execute("""
            INSERT INTO users (id, username) VALUES ('1', '<b>x');
            INSERT INTO level_clears (user_id, level_id) VALUES ('1', 1);
            INSERT INTO video_submissions (user_id, level_id, part, challenge, video, created_at, status, reason, note) VALUES
                ('1', 2, NULL, NULL, 'https://www.youtube.com/watch?v=abcdefghijk&t=90', '2026-01-01 12:30:00', 'pending', NULL, NULL),
                ('1', 9999, NULL, NULL, 'https://www.youtube.com/watch?v=abcdefghijk', '2026-01-01 12:30:00', 'pending', NULL, NULL),
                ('1', NULL, NULL, '3-1', 'https://www.youtube.com/watch?v=abcdefghijk', '2026-01-01 12:30:00', 'rejected', 'camera', '<i>note');
            UPDATE video_submissions SET keyviewer = '0.5,70.1,30,29.9', handcam = '70,60,30,40' WHERE level_id = 2;
            """)
            self.addCleanup(self.execute, 'DELETE FROM users; DELETE FROM level_clears; DELETE FROM video_submissions')
            html = self.get('/submit?quest=1')[1]
            for name in ('keyviewer', 'handcam'): self.assertIn(f'<input type="hidden" name="{name}">', html)
            for level, state in ((1, ' disabled'), (2, ' disabled'), (3, '')):
                self.assertIn(f'value="level:{level}" required{state}>', html)
            self.assertIn('value="part:7:2-A-1" required>', self.get('/submit?quest=7')[1])
            html = self.get('/submit/tier')[1]
            for text in ('value="challenge:3-1" required>', '키뷰어, 손캠이 필요합니다. &lt;i&gt;note'): self.assertIn(text, html)
            html = self.get('/admin/submissions')[1]
            for text in ('embed/abcdefghijk?start=90', '없는 레벨', '&lt;b&gt;x', '같은 영상으로 낸 제출이 2개'): self.assertIn(text, html)
            self.assertIn('class="box keyviewer" style="left:0.5%;top:70.1%;width:30%;height:29.9%"></b>', html)
            self.assertEqual(html.count('class="box '), 2)  # 표시하지 않은 제출에는 네모가 없다
            self.assertIn('영상 제출 (2)', self.get('/admin')[1])
            # 파일로 낸 영상. 지운 뒤에도 화면은 나온다
            self.execute("UPDATE video_submissions SET video = '', file = 'a-b.mp4' WHERE level_id = 2")
            self.assertIn('영상 파일이 없습니다.', self.get('/admin/submissions')[1])
            folder = os.path.join(os.path.dirname(self.db_path), 'videos')
            os.makedirs(folder, exist_ok=True)
            with open(os.path.join(folder, 'a-b.mp4'), 'wb'): pass
            self.assertRegex(self.get('/admin/submissions')[1], r'<video src="/api/admin/submissions/[0-9]+/file"')
            self.assertIn('이 맵의 기준 영상이 없어서', self.get('/admin/submissions')[1])
            self.execute('''
                INSERT INTO level_references (level_id, submission_id, start, end, state, admin_id, admin_name, created_at) VALUES (2, 1, 0, 60, 'ready', '1', 'boss', '2026-01-02 00:00:00');
                INSERT INTO video_checks SELECT id, 1, '{}', '' FROM video_submissions WHERE level_id = 2;
            ''')
            for result, texts in (({'error': True}, ['영상을 읽지 못해서']),
                                  ({'cover': 1, 'ended': True, 'gaps': []}, ['class="good">기준 영상과 처음부터 끝까지 일치합니다.']),
                                  ({'cover': .1, 'ended': False, 'gaps': [[0, 70]]}, ['다른 맵일 수 있습니다']),
                                  ({'cover': .999, 'ended': False, 'gaps': [[61.5, 70]]},
                                   ['기준 영상과 99% 일치합니다. 마지막 부분이 다르거나 없습니다.', 'data-seek="61.5">1:01 ~ 1:10<', 'boss님이 2026-01-02'])):
                self.execute(f"UPDATE video_checks SET result = '{json.dumps(result)}'")
                html = self.get('/admin/submissions')[1]
                for text in texts: self.assertIn(text, html)
            self.execute('UPDATE video_submissions SET handcam = NULL WHERE level_id = 2')
            self.assertIn('손캠 위치를 표시하지 않아서', self.get('/admin/submissions')[1])
            self.execute("UPDATE video_submissions SET handcam = '0,80,24,20' WHERE level_id = 2")
            self.assertIn('손이 보이는지 확인하는 중입니다.', self.get('/admin/submissions')[1])
            for seen, text in (('NULL', 'class="warn">영상을 읽지 못해서 손캠을'), ('0.179', 'class="warn">손캠에서 손을 찾지 못했습니다. 손이 보인 장면은 17%'),
                               ('0.18', 'class="good">손캠에 손이 보입니다.')):
                self.execute(f"INSERT OR REPLACE INTO hand_checks SELECT id, {seen}, '' FROM video_submissions WHERE level_id = 2")
                self.assertIn(text, self.get('/admin/submissions')[1])
            self.assertIn('싱크를 확인하는 중입니다.', self.get('/admin/submissions')[1])
            for result, texts in (({'error': True}, ['class="warn">영상이 너무 짧거나 읽을 수 없어서']),
                                  ({'match': .1, 'moved': []}, ['class="warn">손캠의 움직임이 키뷰어와 맞지 않습니다.']),
                                  ({'match': .8, 'moved': []}, ['class="good">손캠이 키뷰어와 같이 움직이고,']),
                                  ({'match': .8, 'moved': [[61.5, 90]]}, ['class="warn">키뷰어와 손캠의 싱크가 중간에', 'data-seek="61.5">1:01 ~ 1:30<'])):
                self.execute(f"INSERT OR REPLACE INTO sync_checks SELECT id, '{json.dumps(result)}', '' FROM video_submissions WHERE level_id = 2")
                html = self.get('/admin/submissions')[1]
                for text in texts: self.assertIn(text, html)
            self.execute('UPDATE video_submissions SET keyviewer = NULL WHERE level_id = 2')
            self.assertIn('위치를 모두 표시하지 않아서', self.get('/admin/submissions')[1])
            html = self.get('/submit?quest=1')[1]
            for text in ('<span class="chip">영상 파일</span>', 'data-mb="200" data-chunk="1000000"', '200 MB까지'): self.assertIn(text, html)

    def test_level_matches_bot(self):
        from main.calc import EXPtoLevel
        exps = [*range(3000), *(self.data.min_exp(n) + d for n in range(1, 61) for d in (0, 1))]
        self.assertEqual([self.data.level_of(exp) for exp in exps], [int(EXPtoLevel(exp)) for exp in exps])

    def test_api_returns_json(self):
        quests = json.loads(self.get('/api/quests', self.api_url)[1])
        self.assertEqual(len(quests), 18)
        self.assertTrue(all(quest['levels'] for quest in quests))
        self.assertEqual(json.loads(self.get('/api/event', self.api_url)[1]), None)
        self.assertEqual(self.get('/api/health', self.api_url)[0], 200)

    def test_missing_db(self):
        self.api_data.DB_PATH = self.db_path + '.none'
        self.addCleanup(setattr, self.api_data, 'DB_PATH', self.db_path)
        self.assertEqual(self.get('/api/quests', self.api_url)[0], 503)
        self.assertEqual(self.get('/quests')[0], 503)
        self.assertEqual(self.get('/')[0], 200)

    def test_api_down(self):
        self.addCleanup(setattr, self.data, 'API_URL', self.data.API_URL)
        self.data.API_URL = 'http://127.0.0.1:1'
        self.assertEqual(self.get('/quests')[0], 503)
        self.assertEqual(self.get('/health')[0], 200)


if __name__ == '__main__':
    unittest.main()
