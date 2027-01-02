import json
import os
import shutil
import subprocess
import unittest

import imageio_ffmpeg
import numpy as np

from main.checker import app, frames, hands
from main.checker.compare import FPS, HEIGHT, STEP, WIDTH, compare
from test import test_submissions

LENGTH = 60  # 만든 플레이의 길이(초)


def make_play(seed, seconds=LENGTH):
    """1초마다 바뀌는 화면이 이어지는 가짜 플레이"""
    keys = np.random.default_rng(seed).integers(0, 255, (seconds + 1, HEIGHT, WIDTH, 3))
    times = np.arange(seconds * FPS) / FPS
    part = (times % 1)[:, None, None, None]
    return (keys[times.astype(int)] * (1 - part) + keys[times.astype(int) + 1] * part).astype(np.uint8)


def draw_hand():
    """손캠 크기의 그림에 살색 손바닥과 손가락 다섯 개"""
    y, x = np.mgrid[:hands.HEIGHT, :680]
    inside = np.full(x.shape, -1e9)
    for ax, ay, bx, by, radius in ((340, 384, 340, 262, 48), (305, 250, 285, 110, 16), (335, 240, 333, 85, 17), (367, 245, 380, 105, 16),
                                   (395, 262, 425, 150, 13), (300, 310, 222, 235, 18), (312, 262, 385, 268, 26)):
        part = np.clip(((x - ax) * (bx - ax) + (y - ay) * (by - ay)) / ((bx - ax) ** 2 + (by - ay) ** 2), 0, 1)
        inside = np.maximum(inside, radius - np.hypot(x - ax - part * (bx - ax), y - ay - part * (by - ay)))
    light = .55 + .45 * np.sqrt(np.clip(inside / 22, 0, 1))
    return np.where(inside[..., None] > 0, np.array([224, 172, 140]) * light[..., None], 60).astype(np.uint8)


class CompareTest(unittest.TestCase):
    def setUp(self):
        self.play, self.reference = make_play(0), make_play(0)[::STEP * FPS]
        self.menu = np.repeat(make_play(9, 1)[:1], 5 * FPS, 0)

    def check(self, *parts, boxes=()): return compare(self.reference, np.concatenate(parts), boxes)

    def test_full_clear(self):
        darker = (self.play * .6 + 20).astype(np.uint8)
        for video in ((self.play,), (self.menu, darker, self.menu)):
            result = self.check(*video)
            self.assertEqual((result['cover'], result['ended'], result['gaps']), (1, True, []))
        self.assertEqual(self.check(self.menu, self.play)['offset'], 5)
        # 죽은 뒤 처음부터 다시 시작해 끝까지 간 영상
        self.assertEqual(self.check(self.play[:300], self.menu, self.play)['cover'], 1)

    def test_not_full_clear(self):
        for video in ((self.play[:400],), (self.play[:550], self.menu), (self.play[:575], self.menu), (self.play[:400], self.menu, self.play[:500])):
            result = self.check(*video)
            self.assertLess(result['cover'], 1)
            self.assertFalse(result['ended'])
        for video in ((self.play[:300], self.play[330:]), (self.play[:300], self.menu, self.play[200:])):  # 잘라냄, 이어서 다시 시작함
            result = self.check(*video)
            self.assertLess(result['cover'], 1)
            self.assertTrue(result['gaps'])
        # 30초에 죽고 20초부터 다시 했으면 다시 시작한 곳만 알려준다
        self.assertTrue(20 < result['gaps'][0][0] < 35 < result['gaps'][-1][1] < 50)
        self.assertLess(compare(self.reference, make_play(1))['cover'], .3)
        self.assertLess(compare(self.reference, self.play[:30])['cover'], .3)
        json.dumps(result)

    def test_boxes_are_ignored(self):
        covered = self.play.copy()
        covered[:, 3:13, :22] = np.random.default_rng(5).integers(0, 255, (len(covered), 10, 22, 3))
        self.assertLess(self.check(covered)['cover'], 1)
        self.assertEqual(self.check(covered, boxes=['0,15,68.75,58'])['cover'], 1)
        self.assertEqual(self.check(self.play, boxes=['0,0,100,100'])['cover'], 1)


class CheckerTest(test_submissions.SubmissionTest):
    def setUp(self):
        super().setUp()
        for table in ('level_references', 'video_checks', 'hand_checks'): self.query(f'DELETE FROM {table}')
        self.addCleanup(shutil.rmtree, os.path.join(os.path.dirname(self.db_path), 'references'), True)
        self.login()

    def video(self, play, *options):
        """플레이를 실제 영상 파일로 만든 내용"""
        height, width = play.shape[1:3]
        path = os.path.join(os.path.dirname(self.db_path), 'made.mp4')
        subprocess.run([imageio_ffmpeg.get_ffmpeg_exe(), '-v', 'error', '-y', '-f', 'rawvideo', '-pix_fmt', 'bgr24', '-s', f'{width}x{height}',
                        '-r', str(FPS), '-i', '-', '-vf', 'scale=320:180:flags=neighbor', '-pix_fmt', 'yuv420p', *options, path], input=play.tobytes(), check=True)
        with open(path, 'rb') as f: return f.read()

    def send(self, content, target='level:1', **form):
        self.assertEqual(self.submit(target, '', upload=self.upload(content), **form), 'submitted')

    def pending(self): return json.loads(self.request('GET', '/api/admin/submissions')[1])['pending']
    def work(self): return app.make_reference() or app.check_submission()

    def test_reference_and_check(self):
        play = self.video(make_play(0))
        self.send(play)
        self.assertFalse(self.work())
        for start, end in (('0:00', ''), ('', '0:59'), ('x', '0:59'), ('0:59', '0:00'), ('0:10', '0:20'), ('0:00', '0:60')):
            self.assertEqual(self.review('approve', start=start, end=end), 'wrong-range')
        self.assertEqual(self.review('approve', start='0:00', end='0:58.5'), 'added')
        self.query("DELETE FROM level_clears")
        self.query("UPDATE video_submissions SET user_id = '5'")

        self.send(play)
        self.assertEqual([(row['reference'], row['new_reference'], row['check']) for row in self.pending()], [(None, 'waiting', None)])
        self.assertTrue(self.work())
        self.assertEqual(self.pending()[0]['reference']['admin_name'], 'jiseong')
        self.assertIsNone(self.pending()[0]['check'])
        self.assertTrue(self.work())
        self.assertFalse(self.work())
        self.assertEqual(self.pending()[0]['check'], {'cover': 1, 'ended': True, 'offset': 0, 'gaps': []})

        # 다른 레벨은 비교하지 않고, 만들지 못한 기준은 쓰지 않는다
        self.send(play, 'level:2')
        self.query("INSERT INTO level_references (level_id, submission_id, start, end, admin_id, admin_name, created_at) VALUES (1, 999, 0, 50, '1', 'a', '')")
        self.assertTrue(self.work())
        self.assertFalse(self.work())
        rows = self.pending()
        self.assertEqual([(bool(row['reference']), row['new_reference'], bool(row['check'])) for row in rows], [(True, 'failed', True), (False, None, False)])

        # 기준을 바꾸면 다시 비교한다
        self.query("UPDATE level_references SET state = 'waiting', submission_id = %d WHERE submission_id = 999" % rows[0]['id'])
        self.assertTrue(self.work())
        self.assertIsNone(self.pending()[0]['check'])
        self.assertTrue(self.work())
        self.assertTrue(self.pending()[0]['check'])

    def test_unreadable(self):
        self.query("INSERT INTO level_references (level_id, submission_id, start, end, state, admin_id, admin_name, created_at) VALUES (1, 1, 0, 50, 'ready', '1', 'a', '')")
        self.send(test_submissions.MP4)
        self.assertTrue(self.work())
        self.assertFalse(self.work())  # 같은 파일을 계속 다시 읽지 않는다
        self.assertEqual(self.pending()[0]['check'], {'error': True})

    def test_hands(self):
        # 화면 오른쪽 아래에만 손이 있는 영상. 나머지 화면에는 손이 없다
        scene = np.full((720, 1280, 3), 60, np.uint8)
        scene[336:, 600:] = draw_hand()[:, :, ::-1]
        # 키프레임이 하나뿐이어도 확인한다
        video = self.video(np.repeat(scene[None, ::2, ::2], 31 * FPS, 0), '-vf', 'null', '-g', '9999', '-preset', 'ultrafast')
        for level, form in (('1', {'handcam': '50,50,45,50'}), ('2', {'handcam': '0,0,30,40'}), ('3', {})):
            self.send(video, f'level:{level}', **form)
        self.assertIsNone(self.pending()[0]['hands'])
        self.assertTrue(app.check_hands())
        self.assertTrue(app.check_hands())
        self.assertFalse(app.check_hands())  # 손캠을 표시하지 않은 제출은 확인하지 않는다
        self.assertEqual([row['hands'] for row in self.pending()], [{'seen': 1}, {'seen': 0}, None])

    def test_hands_in_unreadable_video(self):
        self.send(test_submissions.MP4, handcam='50,50,45,50')
        self.assertTrue(app.check_hands())
        self.assertFalse(app.check_hands())
        self.assertEqual(self.pending()[0]['hands'], {'seen': None})

    def test_only_files_become_reference(self):
        self.submit('level:1')
        self.assertEqual(self.review('approve', start='0:00', end='1:00'), 'wrong')
        self.assertEqual(self.query('SELECT * FROM level_references'), [])

    def test_playlist_cannot_open_other_files(self):
        path = os.path.join(os.path.dirname(self.db_path), 'list.mp4')
        with open(path, 'w') as f: f.write('#EXTM3U\n#EXTINF:1,\nhttp://127.0.0.1:1/a.ts\n')
        with self.assertRaises(frames.Unreadable): frames.read_frames(path)


# 물려받은 테스트는 test_submissions에서 이미 실행한다
for name in dir(test_submissions.SubmissionTest):
    if name.startswith('test_'): setattr(CheckerTest, name, None)


if __name__ == '__main__': unittest.main()
