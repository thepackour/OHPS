import json
import os
import shutil
import time
import unittest
from unittest import mock

from test import test_admin

VIDEO = 'https://youtu.be/abcdefghijk'
MP4 = b'\0\0\0\x20ftypisom' + b'x' * 2_100_000


class SubmissionTest(test_admin.AdminTest):
    """로그인한 유저(1)가 제출하고, 같은 유저가 관리자 역할로 검토한다"""
    def setUp(self):
        super().setUp()
        self.query('DELETE FROM video_submissions')
        self.folder = os.path.join(os.path.dirname(self.db_path), 'videos')
        self.addCleanup(shutil.rmtree, self.folder, True)
        self.query("INSERT INTO users (id, username) VALUES ('1', 'jiseong')")

    def submit(self, target, video=VIDEO, **form):
        return self.request('POST', '/api/submit', {'target': target, 'video': video, **form})[1].split('result=')[-1]

    def review(self, action, submission_id=None, **form):
        submission_id = submission_id or self.query("SELECT MAX(id) FROM video_submissions")[0][0]
        return self.request('POST', f'/api/admin/submissions/{submission_id}/{action}', form)[1].split('result=')[-1]

    def mine(self): return json.loads(self.request('GET', '/api/submissions')[1])
    def status(self): return [row[0] for row in self.query('SELECT status FROM video_submissions ORDER BY id')]

    def test_video_links(self):
        from main.api.submissions import clean_video
        same = 'https://www.youtube.com/watch?v=abcdefghijk'
        for link in (VIDEO, 'youtu.be/abcdefghijk?si=x', 'https://m.youtube.com/watch?app=desktop&v=abcdefghijk',
                     'http://youtube.com/shorts/abcdefghijk', 'https://www.youtube.com/live/abcdefghijk?feature=share', same):
            self.assertEqual(clean_video(link), same, link)
        for time, seconds in (('90', 90), ('90s', 90), ('1m30s', 90), ('1h1s', 3601)):
            self.assertEqual(clean_video(f'{VIDEO}?t={time}'), f'{same}&t={seconds}')
        for link in ('', 'abcdefghijk', 'https://youtu.be/short', 'https://youtube.com.evil.com/watch?v=abcdefghijk',
                     'https://evil.com/watch?v=abcdefghijk', 'javascript://youtu.be/abcdefghijk', 'https://www.youtube.com/@ohps',
                     'https://youtu.be/abcdefghij"', 'https://[', 'https://www.youtube.com/watch?v=' + 'a' * 12):
            self.assertIsNone(clean_video(link), link)

    def test_who_can_submit(self):
        self.assertEqual(self.submit('level:1'), '/submit')
        self.assertIsNone(self.mine())
        self.login()
        self.query("DELETE FROM users WHERE id = '1'")
        self.assertEqual(self.submit('level:1', quest=1, lang='en'), '/en/submit?quest=1')
        self.assertEqual(self.mine(), {'registered': False})
        self.assertEqual(self.request('POST', '/api/submit', {'target': 'level:1', 'video': VIDEO}, 'https://act.sublumen.xyz')[0], 403)
        self.assertEqual(self.status(), [])

    def test_login_returns_to_submit(self):
        import urllib.parse
        for to, address in (('submit?quest=7', '/submit?quest=7'), ('submit/tier', '/submit/tier'), ('submit', '/submit'),
                            ('/evil.com', '/register'), ('submit?quest=7&x=1', '/register'), ('submit\n', '/register')):
            url = self.request('GET', f'/api/auth/login?to={urllib.parse.quote(to)}')[1]
            state = dict(urllib.parse.parse_qsl(url.split('?')[1]))['state']
            self.assertEqual(self.request('GET', f'/api/auth/callback?code=abc&state={state}')[1], address)

    def test_level(self):
        self.login()
        for wrong in ('', 'level:', 'level:9999', 'level:73', 'level:26', 'x:1', 'level:²', 'part:x', 'challenge:x'):
            self.assertEqual(self.submit(wrong), 'wrong', wrong)
        self.assertEqual(self.submit('level:1', 'https://a.com'), 'wrong-video')
        self.assertEqual(self.submit('level:1'), 'submitted')
        self.assertEqual(self.submit('level:1'), 'already')
        self.query("UPDATE video_submissions SET created_at = '2026-01-01 12:30:00'")
        self.assertEqual(self.review('approve'), 'added')
        self.assertEqual(self.review('approve'), 'reviewed')
        self.assertEqual(self.review('reject', reason='strict'), 'reviewed')
        self.assertEqual(self.submit('level:1'), 'already')
        self.assertEqual(self.query('SELECT user_id, level_id, created_at FROM level_clears'), [('1', 1, '2026-01-01 12:30:00')])
        self.assertEqual([(task['type'], task['user_id']) for task in self.queue], [('level clear', '1')])

    def test_boxes(self):
        self.login()
        for wrong in ('x', '1,2,3', '1,2,30,40,5', '-1,2,30,40', '1,2,1.9,40', '1,2,30,1', '70.1,2,30,40', '1,60.1,30,40',
                      '1.25,2,30,40', '1,2,30,40;color:red', '1,2,30,40\n', '²,2,30,40', 'nan,2,30,40'):
            self.assertEqual(self.submit('level:1', keyviewer=wrong, handcam='0,0,50,50'), 'wrong', wrong)
            self.assertEqual(self.submit('level:1', handcam=wrong), 'wrong', wrong)
        self.assertEqual(self.status(), [])
        self.assertEqual(self.submit('level:1', keyviewer='0.5,70.1,30,29.9', handcam='70,60,30,40'), 'submitted')
        self.assertEqual(self.submit('level:2'), 'submitted')  # 장면을 불러오지 못하면 표시하지 않고 낸다
        rows = json.loads(self.request('GET', '/api/admin/submissions')[1])['pending']
        self.assertEqual([(row['keyviewer'], row['handcam']) for row in rows], [('0.5,70.1,30,29.9', '70,60,30,40'), (None, None)])

    def start(self, size): return json.loads(self.request('POST', '/api/uploads', {'size': size})[1])

    def append(self, token, offset, chunk, **options):
        status, body = self.request('PUT', f'/api/uploads/{token}?offset={offset}', body=chunk, **options)
        return json.loads(body)['size'] if status == 200 else status

    def upload(self, content=MP4):
        token = self.start(len(content))['id']
        for offset in range(0, len(content), 1_000_000): self.append(token, offset, content[offset:offset + 1_000_000])
        return token

    def age(self, days):
        """파일과 검토한 시각을 며칠 전으로 돌린다"""
        then = time.time() - days * 86400
        for name in os.listdir(self.folder): os.utime(os.path.join(self.folder, name), (then, then))
        self.query("UPDATE video_submissions SET reviewed_at = '%s' WHERE status != 'pending'" % time.strftime('%Y-%m-%d %H:%M:%S', time.localtime(then)))

    def clean(self):
        from main.api import uploads
        uploads.clean()
        return len(os.listdir(self.folder))

    def test_upload(self):
        self.login()
        token = self.start(len(MP4))['id']
        self.assertEqual(self.append(token, 0, MP4[:1_000_000]), 1_000_000)
        self.assertEqual(self.submit('level:1', '', upload=token), 'wrong-file')  # 아직 다 받지 않았다
        # 답을 못 받아 다시 보낸 조각과 건너뛴 조각은 붙이지 않는다
        self.assertEqual(self.append(token, 0, MP4[:1_000_000]), 1_000_000)
        self.assertEqual(self.append(token, 2_000_000, MP4[2_000_000:]), 1_000_000)
        self.assertEqual(self.append(token, 1_000_000, b'x' * 1_000_001), 413)
        self.assertEqual(self.append(token, 1_000_000, MP4[1_000_000:2_000_000]), 2_000_000)
        self.assertEqual(self.append(token, 2_000_000, b'x' * 900_000), 413)  # 말한 크기를 넘는다
        self.assertEqual(self.append(token, 2_000_000, MP4[2_000_000:]), len(MP4))
        self.assertEqual(self.submit('level:1', VIDEO, upload=token), 'wrong')  # 둘 중 하나만
        self.assertEqual(self.submit('level:1', '', upload=token, keyviewer='0,0,50,50', handcam='50,50,50,50'), 'submitted')
        self.assertEqual(self.submit('level:2', '', upload=token), 'wrong-file')
        self.assertEqual(self.submit('level:2', '', upload=self.upload()), 'submitted')
        rows = json.loads(self.request('GET', '/api/admin/submissions')[1])['pending']
        self.assertEqual([(row['video'], row['has_file'], row['same_video'], row['keyviewer']) for row in rows],
                         [('', True, 1, '0,0,50,50'), ('', True, 1, None)])
        self.assertNotIn('file', self.mine()['submissions'][0])
        with open(os.path.join(self.folder, rows[0]['file']), 'rb') as f: self.assertEqual(f.read(), MP4)
        self.assertEqual(self.review('approve', rows[0]['id']), 'added')

    def test_wrong_uploads(self):
        self.assertEqual(self.request('POST', '/api/uploads', {'size': 5})[0], 401)
        self.login()
        for size in ('', '0', '-1', '²', '1.5'): self.assertEqual(self.request('POST', '/api/uploads', {'size': size})[0], 400)
        self.assertEqual(self.start(200_000_001), {'error': 'big-file'})
        with mock.patch('shutil.disk_usage', lambda path: mock.Mock(free=3_000_000_500)):
            self.assertEqual(self.start(501), {'error': 'no-space'})
        token = self.start(4)['id']
        self.assertEqual(self.append(token, 0, b'abcd', origin='https://act.sublumen.xyz'), 403)
        self.assertEqual(self.append('0' * 32, 0, b'abcd'), 404)
        for wrong in ('0' * 32, '../ohps.db', '*', token + '.4'): self.assertEqual(self.submit('level:1', '', upload=wrong), 'wrong-file')
        self.assertEqual(self.submit('level:1', '', upload=self.upload(b'<html>' * 9)), 'wrong-file')
        self.assertEqual(len(os.listdir(self.folder)), 1)  # 새로 올리면 올리다 만 파일은 지운다
        # 다른 유저가 올리던 파일은 쓸 수 없다
        token = self.upload()
        name = os.listdir(self.folder)[0]
        os.rename(os.path.join(self.folder, name), os.path.join(self.folder, '5' + name[1:]))
        self.assertEqual(self.submit('level:1', '', upload=token), 'wrong-file')
        self.query("INSERT INTO video_submissions (user_id, video, file, created_at) WITH n(i) AS (SELECT 1 UNION ALL SELECT i + 1 FROM n WHERE i < 10) SELECT '1', '', 'x', '' FROM n")
        self.assertEqual(self.start(5), {'error': 'many-files'})

    def test_file_types(self):
        self.login()
        for level, head, kind in ((1, b'....ftypqt  ', 'mov'), (2, b'\x1aE\xdf\xa3..webm', 'webm'), (3, b'\x1aE\xdf\xa3..matroska', 'mkv')):
            self.assertEqual(self.submit(f'level:{level}', '', upload=self.upload(head)), 'submitted')
            self.assertTrue(self.query('SELECT file FROM video_submissions ORDER BY id DESC')[0][0].endswith('.' + kind))

    def test_only_admins_watch(self):
        from main.api import admin
        admin._seen.clear()
        self.login()
        self.submit('level:1', '', upload=self.upload())
        path = f"/api/admin/submissions/{self.query('SELECT id FROM video_submissions')[0][0]}/file"
        self.discord.roles = []
        self.assertEqual(self.request('GET', path)[0], 403)
        self.discord.roles = ['99']
        self.assertEqual(self.request('GET', path)[0], 200)
        calls = len(self.discord.calls)
        self.assertEqual(self.request('GET', path)[0], 200)
        self.assertEqual(len(self.discord.calls), calls)
        self.cookies.clear()
        self.assertEqual(self.request('GET', path)[0], 401)

    def test_old_files_are_deleted(self):
        self.login()
        self.submit('level:1', '', upload=self.upload())
        self.upload()  # 올리다 만 파일
        self.assertEqual(self.clean(), 2)
        self.age(30)
        self.assertEqual(self.clean(), 1)  # 검토 중이면 오래돼도 남긴다
        self.review('approve')
        self.age(6)
        self.assertEqual(self.clean(), 1)
        self.age(8)
        self.assertEqual(self.clean(), 0)
        row = json.loads(self.request('GET', '/api/admin/submissions')[1])['reviewed'][0]
        self.assertEqual((row['has_file'], bool(row['file'])), (False, True))
        self.assertEqual(self.request('GET', f"/api/admin/submissions/{row['id']}/file")[0], 404)

    def test_part_files_stay_until_reset(self):
        self.login()
        self.assertEqual(self.submit('part:7:3-A-1', '', upload=self.upload()), 'submitted')
        self.assertEqual(self.review('approve'), 'added')
        progress, video = self.query('SELECT id, video FROM collab_quest_progress')[0]
        self.assertEqual(self.request('GET', video.removeprefix('https://ohps.sublumen.xyz'))[0], 200)
        self.age(30)
        self.assertEqual(self.clean(), 1)
        self.request('POST', f'/api/admin/collab/{progress}/delete')
        self.assertEqual(self.clean(), 0)

    def test_reject_and_submit_again(self):
        self.login()
        self.submit('level:1')
        for wrong in ({}, {'reason': 'x'}, {'reason': 'other'}, {'reason': 'other', 'note': 'a' * 256}):
            self.assertEqual(self.review('reject', **wrong), 'wrong')
        self.assertEqual(self.review('reject', reason='camera', note='키뷰어가 안 보여요'), 'rejected')
        row = self.mine()['submissions'][0]
        self.assertEqual((row['status'], row['reason'], row['note'], row['song'] is not None), ('rejected', 'camera', '키뷰어가 안 보여요', True))
        self.assertNotIn('admin_name', row)
        self.assertEqual((self.query('SELECT * FROM level_clears'), self.queue), ([], []))
        self.assertEqual(self.submit('level:1'), 'submitted')
        found = json.loads(self.request('GET', '/api/admin/submissions')[1])
        self.assertEqual((len(found['pending']), found['pending'][0]['same_video'], found['reviewed'][0]['admin_name']), (1, 1, 'jiseong'))
        self.assertEqual(json.loads(self.request('GET', '/api/admin')[1])['pending'], 1)

    def test_clear_added_by_hand(self):
        self.login()
        self.submit('level:1')
        self.request('POST', '/api/admin/users/1/level-clears', {'level_id': 1, **test_admin.TIME})
        self.assertEqual(self.review('approve'), 'already')
        self.assertEqual(self.status(), ['pending'])
        self.assertEqual(self.review('reject', reason='other', note='-'), 'rejected')

    def test_part(self):
        self.login()
        self.query("INSERT INTO video_submissions (user_id, level_id, part, video, created_at) VALUES ('5', 27, '2-A-1', 'https://www.youtube.com/watch?v=abcdefghijk', '')")
        self.query("UPDATE video_submissions SET level_id = (SELECT id FROM levels WHERE quest_id = 7 ORDER BY id LIMIT 1 OFFSET 1)")
        self.assertEqual(self.mine()['pending_parts'], ['7:2-A-1'])
        self.assertEqual(self.submit('part:7:2-A-1'), 'taken')
        self.assertEqual(self.submit('part:7:2-A-3'), 'submitted')
        self.assertEqual(self.submit('part:7:2-A-4'), 'already')  # 레벨마다 한 파트만 낼 수 있다
        self.assertEqual(self.review('approve'), 'added')
        self.assertEqual(self.query('SELECT part, video FROM collab_quest_progress'), [('2-A-3', 'https://www.youtube.com/watch?v=abcdefghijk')])
        self.assertEqual(self.submit('part:7:2-A-3'), 'taken')
        self.assertEqual(self.submit('part:7:2-A-4'), 'already')

    def test_event(self):
        self.login()
        self.assertEqual(self.submit('level:73'), 'wrong')  # 열려 있지 않은 이벤트
        self.request('POST', '/api/admin/event', {'open': 1})
        self.assertEqual(self.submit('level:73'), 'submitted')
        self.assertEqual([self.review('approve'), self.review('approve', exp='x')], ['wrong', 'wrong'])
        self.assertEqual(self.status(), ['pending'])
        self.assertEqual(self.review('approve', exp=250), 'added-all')
        self.assertEqual(self.query("SELECT exp FROM users WHERE id = '1'"), [(250,)])

    def test_tier(self):
        self.login()
        self.assertEqual(self.submit('challenge:2-1', tier=1), 'wrong')
        self.assertIn('/submit/tier?', self.request('POST', '/api/submit', {'target': 'challenge:3-1', 'video': VIDEO, 'tier': 1})[1])
        self.assertEqual(self.submit('challenge:3-1'), 'already')
        self.assertEqual(self.review('approve'), 'added')
        results = []
        for n in range(2, 6):
            self.submit(f'challenge:3-{n}')
            results.append(self.review('approve'))
        self.assertEqual(results, ['added'] * 3 + ['tier-up'])
        self.assertIn('33', self.discord.roles)
        self.assertEqual((self.mine()['tier'], self.status()), (3, ['approved'] * 5))

    def test_only_admins_review(self):
        self.login()
        self.submit('level:1')
        self.discord.roles = []
        self.assertEqual(self.request('GET', '/api/admin/submissions')[0], 403)
        self.assertEqual(self.request('POST', '/api/admin/submissions/1/approve'), (303, '/admin'))
        self.assertEqual(self.status(), ['pending'])


# 물려받은 관리자 테스트를 두 번 돌리지 않는다
for name in dir(test_admin.AdminTest):
    if name.startswith('test_') and name not in vars(SubmissionTest): setattr(SubmissionTest, name, None)


if __name__ == '__main__':
    unittest.main()
