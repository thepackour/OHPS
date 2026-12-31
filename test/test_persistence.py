import json
import os
import sqlite3
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class PersistenceTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = tmp.name
        self.env = {**os.environ, 'OHPS_DATA_DIR': self.dir, 'PYTHONIOENCODING': 'utf-8'}

    def run_python(self, *args, stdin=''):
        return subprocess.run([sys.executable, *args], cwd=ROOT, env=self.env, input=stdin,
                              encoding='utf-8', capture_output=True, check=True).stdout

    def start_bot_db(self):
        self.run_python('-c', 'import main.db')

    def query(self, sql):
        con = sqlite3.connect(os.path.join(self.dir, 'ohps.db'))
        try: return con.execute(sql).fetchall()
        finally: con.close()

    def admin(self, *lines):
        return self.run_python('-m', 'main.admin', stdin='\n'.join(lines) + '\n')

    def test_records_survive_restart(self):
        self.start_bot_db()
        counts = self.query('SELECT (SELECT COUNT(*) FROM quests), (SELECT COUNT(*) FROM levels)')
        self.run_python('-c', "import main.db as db; db.add_user({'id': 1, 'username': 'a'})")
        self.start_bot_db()
        self.assertEqual(self.query('SELECT id, username FROM users'), [('1', 'a')])
        self.assertEqual(self.query('SELECT (SELECT COUNT(*) FROM quests), (SELECT COUNT(*) FROM levels)'), counts)

    def test_event_quest_points_to_seeded_rows(self):
        self.start_bot_db()
        with open(os.path.join(self.dir, 'event_quest_info.json'), encoding='utf-8') as f:
            info = json.load(f)
        self.assertEqual(self.query(f"SELECT name FROM quests WHERE id = {info['quest']['quest_id']}"),
                         [(info['quest']['name'],)])
        level = info['levels']['1']
        self.assertEqual(self.query(f"SELECT song FROM levels WHERE id = {level['level_id'][0]}"), [(level['song'],)])

    def test_clear_exp_is_added_to_old_db(self):
        self.start_bot_db()
        con = sqlite3.connect(os.path.join(self.dir, 'ohps.db'))
        con.executescript("INSERT INTO level_clears (user_id, level_id) VALUES ('1', 1);"
                          'ALTER TABLE level_clears DROP COLUMN exp; ALTER TABLE quest_clears DROP COLUMN exp')
        con.close()
        self.start_bot_db()
        self.assertEqual(self.query('SELECT user_id, level_id, exp FROM level_clears'), [('1', 1, None)])
        self.assertEqual(self.query('SELECT exp FROM quest_clears'), [])

    def test_video_boxes_are_added_to_old_db(self):
        self.start_bot_db()
        con = sqlite3.connect(os.path.join(self.dir, 'ohps.db'))
        con.executescript("INSERT INTO video_submissions (user_id, level_id, video, created_at) VALUES ('1', 1, 'x', '');"
                          'ALTER TABLE video_submissions DROP COLUMN keyviewer; ALTER TABLE video_submissions DROP COLUMN handcam;'
                          'ALTER TABLE video_submissions DROP COLUMN file')
        con.close()
        self.start_bot_db()
        self.assertEqual(self.query('SELECT user_id, video, keyviewer, handcam, file FROM video_submissions'), [('1', 'x', None, None, None)])

    def test_admin_shares_data_with_bot(self):
        self.start_bot_db()
        self.run_python('-c', "import main.db as db; db.add_user({'id': 1, 'username': 'a'})")
        self.admin('2', '1', '1', '1', '2026-01-01 00:00:00', 'y', '0', '0')
        self.assertEqual(self.query('SELECT user_id, level_id FROM level_clears'), [('1', 1)])
        with open(os.path.join(self.dir, 'task_queue.json'), encoding='utf-8') as f:
            self.assertEqual([t['type'] for t in json.load(f)], ['level clear'])

    def test_admin_delete_and_add_quest_are_saved(self):
        self.start_bot_db()
        self.run_python('-c', "import main.db as db; db.add_user({'id': 1, 'username': 'a'})")
        self.admin('1', '4', '1', 'y', '0', '4', '1', 'new quest', '1', '0', '1', '10', 'y', '0', '0')
        self.assertEqual(self.query('SELECT * FROM users'), [])
        self.assertEqual(self.query("SELECT stars, exp FROM quests WHERE name = 'new quest'"), [(1, 10)])

    def test_admin_turns_maintenance_off_and_on(self):
        read = lambda: self.run_python('-c', 'from main.config import read_maintenance; print(read_maintenance())').strip()
        self.assertEqual(read(), 'True')
        self.admin('7', '2', '0', '0')
        self.assertEqual(read(), 'False')
        self.admin('7', '1', '0', '0')
        self.assertEqual(read(), 'True')

    def test_old_db_gets_urls_once(self):
        self.start_bot_db()
        con = sqlite3.connect(os.path.join(self.dir, 'ohps.db'))
        # url 열이 생기기 전의 DB로 되돌린다
        con.executescript("""
        ALTER TABLE levels DROP COLUMN url;
        UPDATE levels SET song = 'Mad Piano Party' WHERE id = 39;
        UPDATE quests SET exp = 350 WHERE name = 'Burning Piano';
        INSERT INTO users (id, username, exp) VALUES ('1', 'a', 500);
        """)
        con.close()
        self.start_bot_db()
        with open(os.path.join(ROOT, 'main', 'db', 'json', 'levels.json'), encoding='utf-8') as f:
            seed = [(level['song'], level['url']) for level in json.load(f)]
        self.assertEqual(self.query(f'SELECT song, url FROM levels ORDER BY id LIMIT {len(seed)}'), seed)
        self.assertEqual(self.query("SELECT exp FROM quests WHERE name = 'Burning Piano'"), [(320,)])
        self.assertEqual(self.query('SELECT id, exp FROM users'), [('1', 500)])

        self.admin('3', '2', '1', 'url', 'https://example.com', '0', '0')
        self.start_bot_db()
        self.assertEqual(self.query('SELECT url FROM levels WHERE id = 1'), [('https://example.com',)])


if __name__ == '__main__':
    unittest.main()
