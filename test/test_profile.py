import json
import os
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

SCRIPT = '''
import asyncio, json, sqlite3, sys
import main.db as db, main.msgformat as msgformat
from main.config import DB_PATH

def show(user_id):
    user = {**db.find_user({'id': user_id}), 'image_url': 'https://example.com/a.png'}
    return {kind: asyncio.run(msgformat.profile_embed(kind, user)).to_dict() for kind in ('level', 'quest', 'play', 'all')}

for user_id in ('1', '2', '3'): db.add_user({'id': user_id, 'username': 'a'})
con = sqlite3.connect(DB_PATH)
con.executescript("""
UPDATE users SET exp = 250, main_hand = 'Left', details = '' WHERE id = '2';
INSERT INTO level_clears (user_id, level_id) VALUES ('2', 1), ('2', 4);
INSERT INTO quest_clears (user_id, quest_id) VALUES ('2', 1);
""")
con.executemany("INSERT INTO level_clears (user_id, level_id) VALUES ('3', ?)", [(n,) for n in range(1, 74)])
con.commit()
result = json.dumps([show('1'), show('2'), show('3')])
print('RESULT' + result)
'''


class ProfileTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with tempfile.TemporaryDirectory() as tmp:
            output = subprocess.run([sys.executable, '-c', SCRIPT], cwd=ROOT, check=True, stdout=subprocess.PIPE, encoding='utf-8',
                                    env={**os.environ, 'OHPS_DATA_DIR': tmp, 'PYTHONIOENCODING': 'utf-8'}).stdout
        cls.new, cls.played, cls.many = json.loads(output.split('RESULT')[-1])

    def fields(self, embed): return {field['name'].split('ㅣ')[-1]: field['value'] for field in embed['fields']}

    def test_new_user(self):
        fields = self.fields(self.new['all'])
        self.assertEqual((fields['Level'], fields['Total EXP'], fields['Completed Quests'], fields['Main Hand']),
                         ('1', '0', 'None', 'None'))

    def test_all_shows_every_section(self):
        for kind in ('level', 'quest', 'play'):
            self.assertLessEqual(self.fields(self.played[kind]).items(), self.fields(self.played['all']).items())

    def test_clears(self):
        fields = self.fields(self.played['quest'])
        self.assertEqual(fields['Completed Quests'].split('\n'), [
            "It's beginning!ㅣ5-X The Midnight Train", "It's beginning!ㅣRiya - Polygons (remaster)", "It's beginning!ㅣAll Clear"])
        self.assertEqual(fields['Lastly Completed Quest'], "It's beginning!ㅣRiya - Polygons (remaster)")

    def test_discord_accepts_every_field(self):
        for user in (self.new, self.played, self.many):
            for embed in user.values():
                for field in embed['fields']:
                    self.assertTrue(1 <= len(field['value']) <= 1024, field)


if __name__ == '__main__':
    unittest.main()
