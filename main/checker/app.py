"""파일로 낸 영상을 맵의 기준 영상과 비교하고, 손캠에 손이 보이는지와 키뷰어와 손캠의 싱크가 일정한지 확인한다. CPU와 메모리를 많이 써서 API와 다른 컨테이너에서 실행한다.

기준 영상은 관리자가 승인하면서 고른 클리어 영상이다. 원본이 지워져도 되도록 작은 장면만 references 폴더에 남긴다.
결과는 관리자에게 보여주기만 하고, 승인과 거절은 관리자가 한다.
"""
import datetime
import json
import os
import time

import numpy as np

from main.api import data, uploads
from main.checker.compare import FPS, STEP, WINDOW, compare
from main.checker.frames import Unreadable, read_frames
from main.checker.hands import hand_ratio
from main.checker.sync import check_sync

CHECK_SECONDS = 10


def _path(reference_id):
    folder = os.path.join(os.path.dirname(data.DB_PATH), 'references')
    os.makedirs(folder, exist_ok=True)
    return os.path.join(folder, f'{reference_id}.npy')


def _read(row):
    path = row['file'] and uploads.path_of(row['file'])
    if not path: raise Unreadable(row['file'])
    return read_frames(path)


def _boxes(row): return [row[key] for key in ('keyviewer', 'handcam') if row[key]]


def make_reference():
    """아직 장면을 뽑지 않은 기준 하나를 만든다. 만들 것이 없으면 False"""
    rows = data._query('''
        SELECT refs.id, refs.start, refs.end, submissions.file FROM level_references AS refs
        LEFT JOIN video_submissions AS submissions ON submissions.id = refs.submission_id
        WHERE refs.state = 'waiting' ORDER BY refs.id LIMIT 1
    ''')
    if not rows: return False
    row, state = rows[0], 'ready'
    try:
        frames = _read(row)[round(row['start'] * FPS):round(row['end'] * FPS) + 1:STEP * FPS]
        if len(frames) < WINDOW: raise Unreadable(row['file'])
        with open(_path(row['id']) + '.tmp', 'wb') as f: np.save(f, frames)
        os.replace(_path(row['id']) + '.tmp', _path(row['id']))
    except Unreadable: state = 'failed'
    data._save('UPDATE level_references SET state = ? WHERE id = ?', (state, row['id']))
    return True


def check_submission():
    """지금 기준과 비교하지 않은 제출 하나를 비교한다. 비교할 것이 없으면 False"""
    rows = data._query(f'''
        SELECT submissions.id, submissions.file, submissions.keyviewer, submissions.handcam, refs.id AS reference_id,
               source.keyviewer AS source_keyviewer, source.handcam AS source_handcam
        FROM video_submissions AS submissions JOIN level_references AS refs ON refs.id = ({data.CURRENT_REFERENCE})
        LEFT JOIN video_submissions AS source ON source.id = refs.submission_id
        LEFT JOIN video_checks AS checks ON checks.submission_id = submissions.id
        WHERE submissions.status = 'pending' AND submissions.file IS NOT NULL AND submissions.part IS NULL
              AND checks.reference_id IS NOT refs.id
        ORDER BY submissions.id LIMIT 1
    ''')
    if not rows: return False
    row = rows[0]
    try:
        source = {'keyviewer': row['source_keyviewer'], 'handcam': row['source_handcam']}
        result = compare(np.load(_path(row['reference_id'])), _read(row), _boxes(row) + _boxes(source))
    except (Unreadable, FileNotFoundError): result = {'error': True}
    data._save('INSERT OR REPLACE INTO video_checks (submission_id, reference_id, result, created_at) VALUES (?, ?, ?, ?)',
               (row['id'], row['reference_id'], json.dumps(result), datetime.datetime.now().strftime('%Y-%m-%d %H:%M:%S')))
    return True


def check_hands():
    """손캠을 아직 확인하지 않은 제출 하나를 확인한다. 확인할 것이 없으면 False"""
    rows = data._query('''
        SELECT id, file, handcam FROM video_submissions
        WHERE status = 'pending' AND file IS NOT NULL AND handcam IS NOT NULL AND id NOT IN (SELECT submission_id FROM hand_checks)
        ORDER BY id LIMIT 1
    ''')
    if not rows: return False
    row = rows[0]
    path = uploads.path_of(row['file'])
    try: seen = hand_ratio(path, row['handcam']) if path else None
    except Unreadable: seen = None
    data._save('INSERT OR REPLACE INTO hand_checks (submission_id, seen, created_at) VALUES (?, ?, ?)',
               (row['id'], seen, datetime.datetime.now().strftime('%Y-%m-%d %H:%M:%S')))
    return True


def check_syncs():
    """키뷰어와 손캠의 싱크를 아직 확인하지 않은 제출 하나를 확인한다. 확인할 것이 없으면 False"""
    rows = data._query('''
        SELECT id, file, keyviewer, handcam FROM video_submissions
        WHERE status = 'pending' AND file IS NOT NULL AND keyviewer IS NOT NULL AND handcam IS NOT NULL
              AND id NOT IN (SELECT submission_id FROM sync_checks)
        ORDER BY id LIMIT 1
    ''')
    if not rows: return False
    row = rows[0]
    path = uploads.path_of(row['file'])
    try: result = check_sync(path, row['keyviewer'], row['handcam']) if path else {'error': True}
    except Unreadable: result = {'error': True}
    data._save('INSERT OR REPLACE INTO sync_checks (submission_id, result, created_at) VALUES (?, ?, ?)',
               (row['id'], json.dumps(result), datetime.datetime.now().strftime('%Y-%m-%d %H:%M:%S')))
    return True


def main():
    while True:
        try: worked = make_reference() or check_hands() or check_submission() or check_syncs()
        except Exception as e:  # 봇이 DB를 만들기 전이거나 DB를 잠시 읽지 못할 때
            print(f'영상을 확인하지 못함: {e!r}')
            worked = False
        if not worked: time.sleep(CHECK_SECONDS)


if __name__ == '__main__': main()
