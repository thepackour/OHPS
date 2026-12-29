import json
import os
import unittest
from unittest import mock

from test import test_register
from test.test_register import FORM

TIME = {'created_at': '2026-01-01T12:30'}


class FakeDiscord(test_register.FakeDiscord):
    roles = ['99']

    def __call__(self, request, timeout):
        response = super().__call__(request, timeout)
        if request.method == 'GET' and '/members/' in request.full_url:
            return test_register.Response(json.dumps({'roles': self.roles}).encode())
        return response


class AdminTest(test_register.ApiTest):
    def setUp(self):
        super().setUp()
        from main.api import records
        self.discord = FakeDiscord()
        self.queue = []
        for patch in (mock.patch.dict(os.environ, {'ADMIN_ROLE': '99'}),
                      mock.patch('urllib.request.urlopen', self.discord),
                      mock.patch.object(records, 'read_task_queue', lambda: self.queue),
                      mock.patch.object(records, 'write_task_queue', lambda tasks: setattr(self, 'queue', tasks))):
            patch.start()
            self.addCleanup(patch.stop)
        for table in ('level_clears', 'quest_clears', 'collab_quest_progress', 'admin_log'): self.query(f'DELETE FROM {table}')
        self.query("INSERT INTO users (id, username, exp) VALUES ('5', 'Player', 100), ('6', 'other', 0)")

    def post(self, path, **form): return self.request('POST', f'/api/admin/users/5{path}', form)[1].split('result=')[-1]
    def exp(self): return self.query("SELECT exp FROM users WHERE id = '5'")[0][0]
    def clear(self, *levels): return [self.post('/level-clears', level_id=level, **TIME) for level in levels]
    def ids(self, table): return [row[0] for row in self.query(f'SELECT id FROM {table} ORDER BY id')]

    def test_only_admins(self):
        paths = ('/api/admin', '/api/admin/users/5')
        def statuses(): return [self.request('GET', path)[0] for path in paths]
        def blocked(): return self.request('POST', '/api/admin/users/5/level-clears', {'level_id': 1, **TIME})
        self.assertEqual(statuses(), [401, 401])
        self.assertEqual(blocked(), (303, '/admin'))
        self.login()
        self.assertEqual(statuses(), [200, 200])
        self.discord.roles = ['98']  # 역할을 빼면 로그인한 채로도 바로 막힌다
        self.assertEqual(statuses(), [403, 403])
        self.assertEqual(blocked(), (303, '/admin'))
        self.discord.roles = ['99', '']
        for role in ('', None):
            with mock.patch.dict(os.environ):
                os.environ.pop('ADMIN_ROLE')
                if role is not None: os.environ['ADMIN_ROLE'] = role
                self.assertEqual(statuses(), [403, 403])
        self.discord.members = set()
        self.assertEqual(statuses(), [403, 403])
        self.discord.down = True
        self.assertEqual(statuses(), [503, 503])
        self.assertEqual(blocked(), (303, '/admin'))
        self.assertEqual(self.query('SELECT * FROM level_clears'), [])

    def test_other_site_cannot_post(self):
        self.login()
        for origin in ('https://act.sublumen.xyz', None):
            self.assertEqual(self.request('POST', '/api/admin/users/5/level-clears', {'level_id': 1, **TIME}, origin)[0], 403)
        self.assertEqual(self.query('SELECT * FROM level_clears'), [])

    def test_login_returns_to_admin(self):
        self.assertEqual(self.login('admin'), (303, '/admin'))

    def test_level_and_quest_clear(self):
        self.login()
        self.assertEqual(self.clear(1, 2, 3, 4), ['added'] * 3 + ['added-all'])
        self.assertEqual(self.exp(), 180)
        self.assertEqual([(task['type'], task['exp_before'], task['exp_after']) for task in self.queue[-2:]],
                         [('level clear', 140, 150), ('quest clear', 150, 180)])
        self.assertEqual(self.queue[0], {'type': 'level clear', 'submitted_at': '2026-01-01 12:30:00', 'user_id': '5',
                                         'level_id': 1, 'exp_before': 100, 'exp_after': self.queue[0]['exp_after']})
        self.assertEqual(self.clear(4), ['already'])
        self.assertEqual(self.post('/quest-clears', quest_id=1, **TIME), 'already')
        self.assertEqual((self.exp(), len(self.queue)), (180, 5))

        # 하나를 지우면 올클리어도 되돌린다. 두 번 눌러도 한 번만 지운다
        first = self.ids('level_clears')[0]
        self.assertEqual(self.post(f'/level-clears/{first}/delete'), 'deleted-all')
        self.assertEqual(self.post(f'/level-clears/{first}/delete'), 'wrong')
        self.assertEqual(self.query('SELECT * FROM quest_clears'), [])
        for clear in self.ids('level_clears'): self.assertEqual(self.post(f'/level-clears/{clear}/delete'), 'deleted')
        self.assertEqual((self.exp(), len(self.queue)), (100, 5))

        log = json.loads(self.request('GET', '/api/admin')[1])['log']
        self.assertEqual(len(log), 10)
        self.assertEqual((log[0]['admin_name'], log[0]['username']), ('jiseong', 'Player'))

    def test_quest_clear(self):
        self.login()
        self.assertEqual(self.post('/quest-clears', quest_id=1, **TIME), 'added')
        self.assertEqual(self.exp(), 130)
        # 레벨을 다 깨지 않고 따로 넣은 올클리어는 레벨 클리어를 지워도 남는다
        self.clear(1)
        self.assertEqual(self.post(f"/level-clears/{self.ids('level_clears')[0]}/delete"), 'deleted')
        clear = self.ids('quest_clears')[0]
        self.assertEqual(self.request('POST', f'/api/admin/users/6/quest-clears/{clear}/delete')[1], '/admin/users/6?result=wrong')
        self.assertEqual(self.post(f'/quest-clears/{clear}/delete'), 'deleted')
        self.assertEqual(self.exp(), 100)

    def test_deletes_collab_progress(self):
        self.login()
        self.clear(26)
        clear = self.ids('level_clears')[0]
        self.query(f"INSERT INTO collab_quest_progress (level_clear_id, part, video) VALUES ({clear}, '2-A-3', '')")
        self.assertEqual(json.loads(self.request('GET', '/api/admin/users/5')[1])['level_clears'][0]['parts'], 1)
        self.post(f'/level-clears/{clear}/delete')
        self.assertEqual(self.query('SELECT * FROM collab_quest_progress'), [])

    def test_wrong_input(self):
        self.login()
        for level in ('', 'x', '-1', '9999', '²', '9' * 30, 73):
            self.assertEqual(self.post('/level-clears', level_id=level, **TIME), 'wrong', level)
        self.assertEqual(self.post('/level-clears', level_id=1, created_at='어제'), 'wrong')
        self.assertEqual(self.post('/quest-clears', quest_id=19, **TIME), 'wrong')
        self.assertEqual(self.request('POST', '/api/admin/users/7/level-clears', {'level_id': 1, **TIME})[1],
                         '/admin/users/7?result=wrong')
        self.assertEqual(self.request('GET', '/api/admin/users/7')[0], 404)
        self.assertEqual((self.exp(), self.queue, self.query('SELECT * FROM admin_log')), (100, [], []))

    def test_edit_user(self):
        self.login()
        self.assertEqual(self.post('', exp=100, exp_before=100, **FORM), 'edited')
        self.assertEqual(self.post('', exp=250, exp_before=100, **FORM), 'edited')
        self.assertEqual(self.exp(), 250)
        # 그 사이 경험치가 바뀌었으면 옛 값으로 덮어쓰지 않는다
        self.assertEqual(self.post('', exp=300, exp_before=100, **FORM), 'changed')
        self.assertEqual(self.post('', exp=100, exp_before=100, **{**FORM, 'main_hand': 'Right'}), 'edited')
        self.assertEqual(self.query("SELECT exp, main_hand FROM users WHERE id = '5'"), [(250, 'Right')])
        self.assertEqual(self.post('', exp='', exp_before=250, **FORM), 'wrong')
        self.assertEqual([row[0] for row in self.query('SELECT detail FROM admin_log')][1:],
                         ['경험치 100 → 250', '사용하는 손: Left → Right'])

    def test_search(self):
        self.login()
        def search(q): return [user['id'] for user in json.loads(self.request('GET', f'/api/admin?q={q}')[1])['users']]
        self.assertEqual(search(''), ['5', '6'])
        self.assertEqual((search('PLAY'), search('6'), search('%25')), (['5'], ['6'], []))


if __name__ == '__main__':
    unittest.main()
