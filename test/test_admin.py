import io
import json
import os
import unittest
import urllib.error
from unittest import mock

from test import test_register
from test.test_register import FORM

TIME = {'created_at': '2026-01-01T12:30'}


class FakeDiscord(test_register.FakeDiscord):
    def __init__(self):
        super().__init__()
        self.members.add('5')
        self.roles, self.readonly = ['99'], False

    def __call__(self, request, timeout):
        if self.readonly and request.method != 'GET':
            raise urllib.error.HTTPError(request.full_url, 403, '', {}, io.BytesIO(b'{"code": 50013}'))
        response = super().__call__(request, timeout)
        if request.method == 'GET' and '/members/' in request.full_url:
            return test_register.Response(json.dumps({'roles': self.roles}).encode())
        if '/roles/' in request.full_url:
            role = request.full_url.split('/')[-1]
            if request.method == 'PUT': self.roles.append(role)
            else: self.roles.remove(role)
        return response


class AdminTest(test_register.ApiTest):
    def setUp(self):
        super().setUp()
        from main.api import records
        self.discord = FakeDiscord()
        self.queue = []
        for patch in (mock.patch.dict(os.environ, {'ADMIN_ROLE': '99', 'ALPHA_TIER': '31', 'BETA_TIER': '32', 'GAMMA_TIER': '33'}),
                      mock.patch('urllib.request.urlopen', self.discord),
                      mock.patch.object(records, 'read_task_queue', lambda: self.queue),
                      mock.patch.object(records, 'write_task_queue', lambda tasks: setattr(self, 'queue', tasks))):
            patch.start()
            self.addCleanup(patch.stop)
        for table in ('level_clears', 'quest_clears', 'collab_quest_progress', 'challenge_submission', 'admin_log'): self.query(f'DELETE FROM {table}')
        from main.api import catalog, data
        self.event_path = os.path.join(os.path.dirname(self.db_path), 'event_quest_info.json')
        self.maintenance = True
        for patch in (mock.patch.object(data, 'EVENT_QUEST_INFO_PATH', self.event_path),
                      mock.patch.object(catalog, 'read_maintenance', lambda: self.maintenance),
                      mock.patch.object(catalog, 'write_maintenance', lambda on: setattr(self, 'maintenance', on))):
            patch.start()
            self.addCleanup(patch.stop)
        # 퀘스트를 고치는 테스트가 다른 테스트에 영향을 주지 않게 되돌린다
        with open(self.db_path, 'rb') as f: saved_db = f.read()
        with open(self.event_path, 'rb') as f: saved_event = f.read()
        self.addCleanup(self.restore, saved_db, saved_event)
        self.query("INSERT INTO users (id, username, exp) VALUES ('5', 'Player', 100), ('6', 'other', 0)")

    def restore(self, db, event):
        with open(self.db_path, 'wb') as f: f.write(db)
        with open(self.event_path, 'wb') as f: f.write(event)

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
        self.part('2-A-3')
        clear = self.ids('level_clears')[0]
        self.assertEqual(json.loads(self.request('GET', '/api/admin/users/5')[1])['level_clears'][0]['parts'], '2-A-3')
        self.post(f'/level-clears/{clear}/delete')
        self.assertEqual(self.query('SELECT * FROM collab_quest_progress'), [])

    def part(self, part, quest=7, video='https://youtu.be/x'):
        return self.post('/parts', part=f'{quest}:{part}', video=video, **TIME)

    def test_collab_part(self):
        self.login()
        self.assertEqual(self.part('2-A-3'), 'added')
        exp = self.exp()
        self.assertGreater(exp, 100)
        self.assertEqual([task['type'] for task in self.queue], ['level clear'])
        self.assertEqual(self.part('2-A-4'), 'already')  # 레벨마다 한 파트만 할 수 있다
        self.assertIn('taken', self.request('POST', '/api/admin/users/6/parts', {'part': '7:2-A-3', 'video': 'https://a', **TIME})[1])
        for wrong in ({'part': '2-A-11'}, {'part': '9-A-1'}, {'part': '3-A-1', 'quest': 1}, {'part': ''},
                      {'part': '3-A-1', 'video': 'javascript:alert(1)'}):
            self.assertEqual(self.part(**wrong), 'wrong', wrong)
        self.assertEqual(self.exp(), exp)

        # 파트 없이 있던 레벨 클리어에는 파트만 채운다
        progress = self.ids('collab_quest_progress')[0]
        self.assertEqual(self.request('POST', f'/api/admin/collab/{progress}/delete')[1], '/admin/collab?result=deleted')
        self.assertEqual(self.part('2-A-4'), 'part-only')
        self.assertEqual((self.exp(), len(self.queue)), (exp, 1))
        tile = json.loads(self.request('GET', '/api/admin/collab')[1])[0]['levels'][1]['rows'][0]['tiles'][3]
        self.assertEqual((tile['done'], tile['progress'][0]['username']), (True, 'Player'))

    def test_collab_reset(self):
        self.login()
        def reset(): return self.request('POST', '/api/admin/collab/reset', {'quest_id': 7, 'row': '3-A'})[1].split('=')[-1]
        self.part('3-A-1')
        self.query("INSERT INTO collab_quest_progress (level_clear_id, part, video) SELECT 1000, '3-B-1', ''")
        self.query("INSERT INTO level_clears (id, user_id, level_id) SELECT 1000, '6', level_id FROM level_clears")
        self.assertEqual(reset(), 'wrong')  # 아직 다 모이지 않았다
        for k in range(2, 6): self.query(f"INSERT INTO collab_quest_progress (level_clear_id, part, video) VALUES (1000, '3-A-{k}', '')")
        self.assertEqual(reset(), 'reset')
        self.assertEqual(self.query('SELECT part FROM collab_quest_progress'), [('3-B-1',)])
        self.assertEqual(len(self.ids('level_clears')), 2)

    def tier(self): return self.query("SELECT tier FROM users WHERE id = '5'")[0][0]
    def challenge(self, level): return self.post('/challenge-clears', level=level, **TIME)

    def test_challenge_and_tier(self):
        self.login()
        self.discord.roles.append('30')
        self.assertEqual([self.challenge('2-1'), self.challenge('4-1'), self.challenge('')], ['wrong'] * 3)
        self.assertEqual([self.challenge(f'3-{n}') for n in (1, 1, 2, 3, 4, 5)],
                         ['added', 'already', 'added', 'added', 'added', 'tier-up'])
        self.assertEqual((self.tier(), self.discord.roles), (3, ['99', '33']))
        self.assertEqual([task['type'] for task in self.queue], ['challenge clear'] * 5 + ['tier up'])
        self.assertEqual(self.queue[-1]['tier'], 3)
        self.assertEqual(self.challenge('2-1'), 'added')
        clears = self.ids('challenge_submission')
        self.assertEqual(self.post(f'/challenge-clears/{clears[-1]}/delete'), 'deleted-challenge')
        self.assertEqual(self.post(f'/challenge-clears/{clears[0]}/delete'), 'tier-down')
        self.assertEqual((self.tier(), self.discord.roles, len(self.queue)), (4, ['99', '30'], 7))
        self.assertEqual(self.post(f'/challenge-clears/{clears[1]}/delete'), 'deleted-challenge')

    def test_edit_tier(self):
        self.login()
        for tier in ('0', '5', ''): self.assertEqual(self.post('/tier', tier=tier), 'wrong')
        # 역할을 바꾸지 못해도 티어는 저장하고, 다시 누르면 역할을 맞춘다
        self.discord.readonly = True
        self.assertEqual(self.post('/tier', tier=2), 'role-error')
        self.assertEqual((self.tier(), self.discord.roles), (2, ['99']))
        self.discord.readonly = False
        self.assertEqual(self.post('/tier', tier=2), 'tier')
        self.assertEqual(self.discord.roles, ['99', '32'])
        self.assertEqual(self.query('SELECT detail FROM admin_log'), [('티어 4 → 2',)])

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


    QUEST = {'name': '새 퀘스트', 'stars': 2, 'req': 1, 'exp': 40}
    LEVEL = {'artist': 'A', 'song': 'S', 'creator': 'C', 'level_exp': 5, 'url': ''}
    EVENT = {'name': 'DU;ETude', 'stars': 5, 'exp': '???', 'period': '2027.01.01 ~ 2027.01.31',
             'req_kor': 'ㄱ', 'req_eng': 'a', 'desc_kor': 'ㄴ', 'desc_eng': 'b'}

    def quests(self, path='', **form): return self.request('POST', f'/api/admin/quests{path}', form)[1]
    def event(self):
        with open(self.event_path, encoding='utf-8') as f: return json.load(f)

    def test_quests(self):
        self.login()
        address = self.quests(**self.QUEST, **self.LEVEL)
        quest_id = int(address.split('/')[-1].split('?')[0])
        self.assertEqual(address, f'/admin/quests/{quest_id}?result=added')
        self.assertIn('same-name', self.quests(**self.QUEST, **self.LEVEL))
        for wrong in ({'name': ''}, {'stars': 6}, {'req': 0}, {'exp': 'x'}, {'song': ' '}, {'level_exp': ''}, {'url': 'javascript:1'}):
            self.assertEqual(self.quests(**{**self.QUEST, **self.LEVEL, **wrong}), '/admin/quests?result=wrong', wrong)
        self.assertIn('edited', self.quests(f'/{quest_id}', **{**self.QUEST, 'exp': 70}))
        self.assertIn('same-name', self.quests(f'/{quest_id}', **{**self.QUEST, 'name': "It's beginning!"}))
        self.assertIn('added', self.quests(f'/{quest_id}/levels', **self.LEVEL))
        first, second = [row[0] for row in self.query(f'SELECT id FROM levels WHERE quest_id = {quest_id}')]
        self.assertIn('wrong', self.quests(f'/1/levels/{first}', **self.LEVEL))
        self.assertIn('deleted', self.quests(f'/{quest_id}/levels/{second}/delete'))
        self.assertIn('last-level', self.quests(f'/{quest_id}/levels/{first}/delete'))

        # 경험치를 고쳐도 클리어를 지우면 받은 만큼만 되돌린다
        self.assertEqual(self.clear(first), ['added-all'])
        self.assertEqual(self.exp(), 175)
        self.quests(f'/{quest_id}/levels/{first}', **{**self.LEVEL, 'level_exp': 500})
        self.quests(f'/{quest_id}', **{**self.QUEST, 'exp': 900})
        self.assertIn('has-clears', self.quests(f'/{quest_id}/delete'))
        self.assertEqual(self.post(f"/level-clears/{self.ids('level_clears')[0]}/delete"), 'deleted-all')
        self.assertEqual(self.exp(), 100)
        self.assertEqual(self.quests(f'/{quest_id}/delete'), '/admin/quests?result=deleted')
        self.assertEqual(self.query(f'SELECT * FROM levels WHERE quest_id = {quest_id}'), [])

    def test_collab_quest(self):
        self.login()
        self.assertIn('edited', self.quests('/7', name='Assemble! (Easy)', stars=2, exp=310))
        self.assertEqual(self.query('SELECT type, req, exp FROM quests WHERE id = 7'), [(1, 0, 310)])
        self.assertIn('wrong', self.quests('/7/delete'))
        self.assertIn('wrong', self.quests('/7/levels/26/delete'))  # 파트가 다른 레벨로 밀린다

    def test_event(self):
        self.login()
        self.assertEqual(self.request('POST', '/api/admin/event', {'open': 1})[1], '/admin/quests?result=opened')
        self.assertTrue(self.event()['open'])
        self.assertIn('wrong', self.quests('/19', **{**self.EVENT, 'period': '언젠가'}))
        self.assertIn('edited', self.quests('/19', **{**self.EVENT, 'name': '새 이벤트'}))
        self.assertIn('added', self.quests('/19/levels', **self.LEVEL))
        info = self.event()
        self.assertEqual((info['open'], info['quest']['name'], info['quest']['period'], info['quest']['quest_id']),
                         (True, '새 이벤트', '2027.01.01 ~ 2027.01.31', 19))
        self.assertEqual([level['song'] for level in info['levels'].values()], ['Etude WoO (Etude without opus)', 'S'])
        self.assertEqual(self.query('SELECT name, exp FROM quests WHERE id = 19'), [('새 이벤트', '???')])
        self.assertEqual(json.loads(self.request('GET', '/api/event')[1])['name'], '새 이벤트')

        # 이벤트 클리어는 줄 경험치를 직접 정한다
        self.assertEqual(self.clear(73), ['wrong'])
        self.assertEqual(self.post('/level-clears', level_id=73, exp='', **TIME), 'wrong')
        self.assertEqual(self.post('/level-clears', level_id=1, exp=5, **TIME), 'wrong')
        self.assertEqual(self.post('/level-clears', level_id=73, exp=250, **TIME), 'added')
        self.assertEqual((self.exp(), self.queue[-1]['exp_after']), (350, 350))
        self.assertEqual(self.post(f"/level-clears/{self.ids('level_clears')[0]}/delete"), 'deleted')
        self.assertEqual(self.exp(), 100)
        self.request('POST', '/api/admin/event', {'open': 0})
        self.assertEqual(self.request('GET', '/api/event')[1], 'null')

    def test_maintenance(self):
        self.login()
        self.request('POST', '/api/admin/maintenance', {'on': 0})
        self.assertIs(self.maintenance, False)
        self.request('POST', '/api/admin/maintenance', {})
        self.assertIs(self.maintenance, False)
        self.assertEqual(self.query('SELECT user_id, detail FROM admin_log'), [('', '점검 끄기')])


if __name__ == '__main__':
    unittest.main()
