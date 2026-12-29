import json
import os
import sqlite3
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
NOW = '2026-01-01 00:00:00'

# 디스코드 채널만 가짜로 바꾸고, 봇이 알림을 보내는 함수를 그대로 실행한다
SEND = '''
import asyncio, json
import main.OHPS_helper_ctx as bot
from main.config import read_task_queue

class Channel:
    sent = []
    async def send(self, content=None, *, embed=None):
        self.sent.append({'content': content, **embed.to_dict()})

bot.channel = Channel()
asyncio.run(bot.complete_task_queue.coro())
result = json.dumps({'sent': Channel.sent, 'left': read_task_queue()})
print('RESULT' + result)
'''

QUESTS = '''
import asyncio, json
import main.db as db, main.msgformat as msgformat
names = [q['name'] for q in db.get_quest_name_list()]
quests = [q for q in map(db.find_quest_by_name, names) if q['type'] == 0]
result = json.dumps({q['name']: asyncio.run(msgformat.quest_embed(q)).to_dict() for q in quests})
print('RESULT' + result)
'''


class NoticeTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = tmp.name
        names = ('OHPS_TOKEN', 'ALPHA_TIER', 'BETA_TIER', 'GAMMA_TIER', 'DELTA_TIER', 'TEST_CHANNEL', 'OHPS_SERVER_ID')
        self.env = {**os.environ, **{name: '1' for name in names}, 'OHPS_DATA_DIR': self.dir, 'PYTHONIOENCODING': 'utf-8'}
        self.run_python('-c', "import main.db as db; [db.add_user({'id': i, 'username': n}) for i, n in (('1', 'a'), ('2', 'b'))]")

    def run_python(self, *args, stdin=''):
        return subprocess.run([sys.executable, *args], cwd=ROOT, env=self.env, input=stdin,
                              encoding='utf-8', stdout=subprocess.PIPE, check=True).stdout

    def admin(self, *lines): self.run_python('-m', 'main.admin', stdin='\n'.join(lines) + '\n')

    def clear_levels(self, user_id, *level_ids):
        lines = [line for level_id in level_ids for line in ('1', user_id, str(level_id), NOW, 'y')]
        self.admin('2', *lines, '0', '0')

    def clear_challenges(self, user_id, *levels):
        lines = [line for level in levels for line in ('1', user_id, level, NOW)]
        self.admin('6', *lines, '0', '0')

    def query(self, sql):
        con = sqlite3.connect(os.path.join(self.dir, 'ohps.db'))
        try: return con.execute(sql).fetchall()
        finally: con.close()

    def send(self):
        result = json.loads(self.run_python('-c', SEND).split('RESULT')[-1])
        self.assertEqual(result['left'], [])
        return result['sent']

    def fields(self, embed): return {field['name'].split('ㅣ')[-1]: field['value'] for field in embed['fields']}

    def test_level_and_quest_clear(self):
        self.clear_levels('1', 1, 2, 3, 4)
        sent = self.send()
        self.assertEqual([embed['title'].split('ㅣ')[-1] for embed in sent], ['Level Clear'] * 4 + ['Quest Clear'])
        self.assertEqual({embed['content'] for embed in sent}, {'<@1>'})
        self.assertEqual(self.fields(sent[3]), {
            'Player name': 'a', 'EXP & Level': '40 EXP → 50 EXP (+10)\n2 Level → 3 Level', 'Quest name': "It's beginning!",
            'Played level': 'Riya - Polygons (remaster) (by Editor AlriC) (10 EXP)'})
        self.assertEqual(self.fields(sent[4]), {
            'Player name': 'a', 'EXP & Level': '50 EXP → 80 EXP (+30)\n3 Level → 4 Level', 'Quest name': "It's beginning!"})
        self.assertEqual(self.query("SELECT exp FROM users WHERE id = '1'"), [(80,)])

    def test_quest_clear_counts_only_own_levels_and_only_once(self):
        self.clear_levels('1', 1, 2)
        self.clear_levels('2', 3, 4)
        self.assertEqual(self.query('SELECT * FROM quest_clears'), [])
        self.clear_levels('1', 3, 4, 4)
        self.assertEqual(self.query('SELECT user_id, quest_id FROM quest_clears'), [('1', 1)])

    def test_added_quest_clear(self):
        self.admin('2', '2', '1', '2', NOW, 'y', '0', '0')
        self.assertEqual(self.fields(self.send()[0])['Quest name'], "It's beginning!!!")

    def test_challenge_clear_and_tier_up(self):
        self.clear_challenges('1', '3-1', '3-2')
        self.clear_challenges('2', '3-3', '3-4', '3-5')
        self.clear_challenges('1', '3-3', '3-4', '3-5')
        sent = self.send()
        self.assertEqual([embed['title'].split('ㅣ')[-1] for embed in sent], ['Challenge Clear'] * 8 + ['Tier Elevation'])
        self.assertNotIn('EXP', self.fields(sent[0])['Played level'])
        self.assertEqual(self.fields(sent[-1]), {'Player name': 'a', 'Tier': 'Tier 4ㅣδelta → **Tier 3ㅣγamma**'})

    def test_quest_search_by_name(self):
        embeds = json.loads(self.run_python('-c', QUESTS).split('RESULT')[-1])
        self.assertEqual(len(embeds), 16)
        self.assertEqual(self.fields(embeds["It's beginning!"])['Levels'].split('\n')[-3:],
                         ['**Level #4** ', 'Riya - Polygons (remaster) (by Editor AlriC) (10 EXP)', ''])
        for name, embed in embeds.items():
            for field in embed['fields']: self.assertLessEqual(len(field['value']), 1024, name)


if __name__ == '__main__':
    unittest.main()
