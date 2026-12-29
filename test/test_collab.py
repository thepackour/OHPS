import json
import os
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
NOW = '2026-01-01 00:00:00'

# 26번은 Assemble! (Easy)의 두 번째 레벨이다
SETUP = '''
import sqlite3
import main.db as db
from main.config import DB_PATH
db.add_user({'id': '1', 'username': 'a'})
with sqlite3.connect(DB_PATH) as con: con.execute("INSERT INTO level_clears (id, user_id, level_id) VALUES (1, '1', 26)")
'''

SHOW = '''
import asyncio, json
import main.db as db, main.msgformat as msgformat
from main.api.data import get_collab_quests
site = [f"{n}-{row['name']}-{k}" for quest in get_collab_quests() for n, level in enumerate(quest['levels'], 1)
        for row in level['rows'] for k, tile in enumerate(row['tiles'], 1) if tile['done']]
bot = [asyncio.run(msgformat.quest_embed(db.find_quest_by_name(f'Assemble! ({name})'))).to_dict() for name in ('Easy', 'Hard')]
result = json.dumps({'site': site, 'bot': bot})
print('RESULT' + result)
'''


class CollabTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.env = {**os.environ, 'OHPS_DATA_DIR': tmp.name, 'PYTHONIOENCODING': 'utf-8'}
        self.run_python('-c', SETUP)

    def run_python(self, *args, stdin=''):
        return subprocess.run([sys.executable, *args], cwd=ROOT, env=self.env, input=stdin,
                              encoding='utf-8', stdout=subprocess.PIPE, check=True).stdout

    def collab(self, *lines): return self.run_python('-m', 'main.admin', stdin='\n'.join(('5', *lines, '0', '0')) + '\n')

    def show(self): return json.loads(self.run_python('-c', SHOW).split('RESULT')[-1])

    def test_added_part_shows_on_site_and_bot(self):
        self.collab('1', '1', '2-a-3', 'https://example.com', NOW)
        shown = self.show()
        self.assertEqual(shown['site'], ['2-A-3'])
        easy, hard = ({field['name']: field['value'] for field in embed['fields']}['레벨ㅣLevels'] for embed in shown['bot'])
        self.assertIn('A Typeㅣ□ □ ■ □ □ □ □ □ □ □\n', easy)
        self.assertEqual(easy.count('■'), 1)
        self.assertNotIn('Type', hard)
        for text in (easy, hard): self.assertLessEqual(len(text), 1024)

    def test_part_can_be_changed(self):
        self.collab('1', '1', '2-A-3', '', NOW, '2', '1', 'part', '2-B-16')
        self.assertEqual(self.show()['site'], ['2-B-16'])

    def test_unknown_level_clear_is_refused(self):
        self.assertIn('No such level_clear', self.collab('1', '99', '2-A-3', '', NOW))
        self.assertEqual(self.show()['site'], [])


if __name__ == '__main__':
    unittest.main()
