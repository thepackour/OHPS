"""관리자가 유저와 클리어 기록을 보고 고친다. 고친 내용은 admin_log에 남긴다.

고치는 함수는 화면에 보여줄 결과를 돌려준다. 'wrong'이면 아무것도 바뀌지 않았다.
"""
import datetime
import sqlite3
import threading
from contextlib import closing, contextmanager
from pathlib import Path

from main.api import data
from main.config import read_json, read_task_queue, write_task_queue

TIME_FORMAT = '%Y-%m-%d %H:%M:%S'
LABELS = {'main_hand': '사용하는 손', 'number_of_keys': '사용하는 키', 'multi_input_direction': '계단 방향',
          'details': '기타 세부사항'}
# 이 유저가 깨지 않은 레벨이 퀘스트에 없으면 1
ALL_CLEARED = '''
    SELECT NOT EXISTS (SELECT 1 FROM levels WHERE quest_id = ? AND id NOT IN (
        SELECT level_id FROM level_clears WHERE user_id = ?))
'''

_lock = threading.Lock()


@contextmanager
def _transaction():
    """읽고 계산해 쓰는 동안 다른 곳에서 고치지 못하게 한다. 알림은 저장에 성공한 뒤에만 대기열에 넣는다"""
    tasks = []
    with _lock, closing(sqlite3.connect(f'{Path(data.DB_PATH).as_uri()}?mode=rw', uri=True, timeout=5)) as con:
        con.row_factory = sqlite3.Row
        with con:
            con.execute('BEGIN IMMEDIATE')
            yield con, tasks
        if tasks: write_task_queue(read_task_queue() + tasks)


def _one(con, sql, *params):
    row = con.execute(sql, params).fetchone()
    return dict(row) if row else None


def _reward(row):
    # 이벤트 퀘스트의 보상은 숫자가 아니라 '???'이다
    return row['exp'] if row and isinstance(row['exp'], int) else 0


def _received(clear, row):
    """클리어로 받은 경험치. 저장된 값이 없는 예전 기록은 지금 보상으로 본다"""
    return _reward(row) if clear['exp'] is None else clear['exp']


def _title(level):
    return f"{level['artist']} - {level['song']}" if level['artist'] else level['song']


def _add_exp(con, user_id, amount):
    """바꾸기 전과 바꾼 뒤의 경험치"""
    before = _one(con, 'SELECT exp FROM users WHERE id = ?', user_id)['exp'] or 0
    after = max(0, before + amount)
    con.execute('UPDATE users SET exp = ? WHERE id = ?', (after, user_id))
    return before, after


def _log(con, admin, user_id, detail):
    con.execute('INSERT INTO admin_log (admin_id, admin_name, user_id, detail, created_at) VALUES (?, ?, ?, ?, ?)',
                (admin['id'], admin['username'], user_id, detail, datetime.datetime.now().strftime(TIME_FORMAT)))


def parse_time(text):
    """<input type="datetime-local">의 값을 DB 형식으로 바꾼다. 잘못된 값이면 None"""
    try: return datetime.datetime.fromisoformat(text).strftime(TIME_FORMAT)
    except ValueError: return None


def search_users(q):
    """이름의 일부나 디스코드 ID로 찾는다. 경험치 순으로 50명까지"""
    return data._query('''
        SELECT id, username, exp, tier FROM users
        WHERE id = :q OR instr(lower(username), lower(:q)) ORDER BY exp DESC, username LIMIT 50
    ''', {'q': q})


def get_log():
    return data._query('''
        SELECT admin_log.*, users.username FROM admin_log LEFT JOIN users ON users.id = admin_log.user_id
        ORDER BY admin_log.id DESC LIMIT 30
    ''')


def get_user(user_id):
    """유저의 정보와 클리어 기록, 추가할 수 있는 퀘스트와 레벨. 없는 유저면 None"""
    users = data._query('SELECT * FROM users WHERE id = ?', (user_id,))
    if not users: return None
    challenges = data.get_challenges()
    names = {level['id']: level for levels in challenges.values() for level in levels}
    challenge_clears = [{**names.get(clear['level'], {'artist': None, 'song': None}), **clear} for clear in data._query('''
        SELECT id, level, created_at FROM challenge_submission WHERE user_id = ? ORDER BY created_at DESC, id DESC
    ''', (user_id,))]
    level_clears = data._query('''
        SELECT level_clears.id, level_clears.created_at, level_id, levels.artist, levels.song, COALESCE(level_clears.exp, levels.exp) AS exp,
               quests.name AS quest, (SELECT group_concat(part, ', ') FROM collab_quest_progress WHERE level_clear_id = level_clears.id) AS parts
        FROM level_clears LEFT JOIN levels ON levels.id = level_id LEFT JOIN quests ON quests.id = levels.quest_id
        WHERE user_id = ? ORDER BY level_clears.created_at DESC, level_clears.id DESC
    ''', (user_id,))
    quest_clears = data._query('''
        SELECT quest_clears.id, quest_clears.created_at, quest_id, quests.name AS quest, COALESCE(quest_clears.exp, quests.exp) AS exp
        FROM quest_clears LEFT JOIN quests ON quests.id = quest_id
        WHERE user_id = ? ORDER BY quest_clears.created_at DESC, quest_clears.id DESC
    ''', (user_id,))
    return {'user': users[0], 'level_clears': level_clears, 'quest_clears': quest_clears, 'quests': data.get_quests(),
            'challenge_clears': challenge_clears, 'challenges': challenges, 'collab': data.get_collab_quests(), 'event': get_event_levels()}


def get_event_levels():
    """이벤트를 닫은 뒤에도 제출한 클리어를 넣을 수 있게, 열려 있지 않아도 보여준다"""
    event = read_json(data.EVENT_QUEST_INFO_PATH, None)
    if not event: return None
    return {'name': event['quest']['name'],
            'levels': data._query('SELECT * FROM levels WHERE quest_id = ? ORDER BY id', (event['quest']['quest_id'],))}


def get_collab():
    """합작 퀘스트마다 완료된 파트를 누가 냈는지까지 붙인다"""
    owners = {}
    for row in data._query('''
        SELECT progress.id, progress.part, progress.video, progress.created_at, levels.quest_id, level_clears.user_id, users.username
        FROM collab_quest_progress AS progress JOIN level_clears ON level_clears.id = progress.level_clear_id
        JOIN levels ON levels.id = level_clears.level_id LEFT JOIN users ON users.id = level_clears.user_id
    '''):
        owners.setdefault((row['quest_id'], row['part']), []).append(row)
    quests = data.get_collab_quests()
    for quest in quests:
        for n, level in enumerate(quest['levels'], start=1):
            for row in level['rows']:
                for k, tile in enumerate(row['tiles'], start=1):
                    tile['progress'] = owners.get((quest['id'], f"{n}-{row['name']}-{k}"), [])
    return quests


def edit_user(admin, user_id, exp, exp_before, details):
    with _transaction() as (con, _):
        user = _one(con, 'SELECT * FROM users WHERE id = ?', user_id)
        if not user: return 'wrong'
        # 화면을 연 뒤에 클리어가 추가됐다면, 옛 경험치로 되돌리지 않는다
        if exp == exp_before: exp = user['exp']
        elif exp_before != user['exp']: return 'changed'
        changes = [f"경험치 {user['exp']} → {exp}"] if exp != user['exp'] else []
        changes += [f"{label}: {user[key] or '없음'} → {details[key] or '없음'}"
                    for key, label in LABELS.items() if (user[key] or None) != details[key]]
        if changes:
            con.execute('''
                UPDATE users SET exp = :exp, main_hand = :main_hand, number_of_keys = :number_of_keys,
                multi_input_direction = :multi_input_direction, details = :details WHERE id = :id
            ''', {'id': user_id, 'exp': exp, **details})
            _log(con, admin, user_id, ', '.join(changes))
    return 'edited'


def _insert_quest_clear(con, tasks, admin, user_id, quest, created_at):
    exp = _reward(quest)
    con.execute('INSERT INTO quest_clears (user_id, quest_id, created_at, exp) VALUES (?, ?, ?, ?)',
                (user_id, quest['id'], created_at, exp))
    before, after = _add_exp(con, user_id, exp)
    tasks.append({'type': 'quest clear', 'submitted_at': created_at, 'user_id': user_id, 'quest_id': quest['id'],
                  'exp_before': before, 'exp_after': after})
    _log(con, admin, user_id, f"올클리어 추가: {quest['name']} (경험치 {before} → {after})")


def _insert_level_clear(con, tasks, admin, user_id, quest, level, created_at, exp=None):
    """레벨 클리어를 넣는다. 퀘스트의 레벨을 모두 깼으면 올클리어도 넣는다"""
    if exp is None: exp = _reward(level)
    con.execute('INSERT INTO level_clears (user_id, level_id, created_at, exp) VALUES (?, ?, ?, ?)',
                (user_id, level['id'], created_at, exp))
    before, after = _add_exp(con, user_id, exp)
    tasks.append({'type': 'level clear', 'submitted_at': created_at, 'user_id': user_id, 'level_id': level['id'],
                  'exp_before': before, 'exp_after': after})
    _log(con, admin, user_id, f"레벨 클리어 추가: {quest['name']}ㅣ{_title(level)} (경험치 {before} → {after})")

    if (con.execute(ALL_CLEARED, (quest['id'], user_id)).fetchone()[0]
            and not _one(con, 'SELECT id FROM quest_clears WHERE user_id = ? AND quest_id = ?', user_id, quest['id'])):
        _insert_quest_clear(con, tasks, admin, user_id, quest, created_at)
        return 'added-all'
    return 'added'


def try_level_clear(con, tasks, admin, user_id, level_id, created_at, exp=None):
    """이벤트 퀘스트는 정확도와 제출 순서에 따라 보상이 달라서 exp를 직접 정한다. 나머지는 정해진 보상을 준다"""
    level = _one(con, 'SELECT * FROM levels WHERE id = ?', level_id)
    quest = level and _one(con, 'SELECT * FROM quests WHERE id = ?', level['quest_id'])
    if not quest or (quest['type'] == data.EVENT) != (exp is not None) or not _one(con, 'SELECT id FROM users WHERE id = ?', user_id):
        return 'wrong'
    if _one(con, 'SELECT id FROM level_clears WHERE user_id = ? AND level_id = ?', user_id, level_id): return 'already'
    return _insert_level_clear(con, tasks, admin, user_id, quest, level, created_at, exp)


def add_level_clear(admin, user_id, level_id, created_at, exp=None):
    with _transaction() as (con, tasks): return try_level_clear(con, tasks, admin, user_id, level_id, created_at, exp)


def add_quest_clear(admin, user_id, quest_id, created_at):
    with _transaction() as (con, tasks):
        quest = _one(con, 'SELECT * FROM quests WHERE id = ?', quest_id)
        if not quest or quest['type'] == data.EVENT or not _one(con, 'SELECT id FROM users WHERE id = ?', user_id):
            return 'wrong'
        if _one(con, 'SELECT id FROM quest_clears WHERE user_id = ? AND quest_id = ?', user_id, quest_id): return 'already'
        _insert_quest_clear(con, tasks, admin, user_id, quest, created_at)
    return 'added'


def _remove_quest_clear(con, admin, user_id, clear):
    quest = _one(con, 'SELECT * FROM quests WHERE id = ?', clear['quest_id'])
    con.execute('DELETE FROM quest_clears WHERE id = ?', (clear['id'],))
    before, after = _add_exp(con, user_id, -_received(clear, quest))
    _log(con, admin, user_id, f"올클리어 삭제: {quest['name'] if quest else '없는 퀘스트'} (경험치 {before} → {after})")


def delete_level_clear(admin, user_id, clear_id):
    """레벨 클리어를 지운다. 이 때문에 올클리어 조건이 깨지면 올클리어도 지운다"""
    with _transaction() as (con, _):
        clear = _one(con, 'SELECT * FROM level_clears WHERE id = ? AND user_id = ?', clear_id, user_id)
        if not clear: return 'wrong'
        level = _one(con, 'SELECT * FROM levels WHERE id = ?', clear['level_id'])
        quest = level and _one(con, 'SELECT * FROM quests WHERE id = ?', level['quest_id'])
        def all_cleared(): return quest and con.execute(ALL_CLEARED, (quest['id'], user_id)).fetchone()[0]

        was_all_cleared = all_cleared()
        con.execute('DELETE FROM collab_quest_progress WHERE level_clear_id = ?', (clear_id,))
        con.execute('DELETE FROM level_clears WHERE id = ?', (clear_id,))
        before, after = _add_exp(con, user_id, -_received(clear, level))
        name = f"{quest['name'] if quest else '없는 퀘스트'}ㅣ{_title(level)}" if level else '없는 레벨'
        _log(con, admin, user_id, f'레벨 클리어 삭제: {name} (경험치 {before} → {after})')

        if was_all_cleared and not all_cleared():
            quest_clear = _one(con, 'SELECT * FROM quest_clears WHERE user_id = ? AND quest_id = ? ORDER BY id DESC',
                               user_id, quest['id'])
            if quest_clear:
                _remove_quest_clear(con, admin, user_id, quest_clear)
                return 'deleted-all'
    return 'deleted'


def delete_quest_clear(admin, user_id, clear_id):
    with _transaction() as (con, _):
        clear = _one(con, 'SELECT * FROM quest_clears WHERE id = ? AND user_id = ?', clear_id, user_id)
        if not clear: return 'wrong'
        _remove_quest_clear(con, admin, user_id, clear)
    return 'deleted'


def find_part(quest_id, part):
    """합작 파트가 있는 레벨. 없는 파트면 None"""
    for quest in data.get_collab_quests():
        for n, level in enumerate(quest['levels'], start=1):
            for row in level['rows']:
                if quest['id'] == quest_id and part in (f"{n}-{row['name']}-{k}" for k in range(1, len(row['tiles']) + 1)):
                    return quest, level
    return None


def try_part(con, tasks, admin, user_id, quest_id, part, video, created_at):
    """합작 파트를 완료로 바꾸고 레벨 클리어도 넣는다. 레벨마다 한 파트만 할 수 있다"""
    found = find_part(quest_id, part)
    if not found or not _one(con, 'SELECT id FROM users WHERE id = ?', user_id): return 'wrong'
    quest, level = found
    if is_part_done(con, quest_id, part): return 'taken'
    find_clear = 'SELECT id FROM level_clears WHERE user_id = ? AND level_id = ?'
    clear, result = _one(con, find_clear, user_id, level['id']), 'added'
    if clear:
        # 파트 없이 레벨 클리어만 기록된 경우에는 파트만 채운다. 경험치는 이미 받았다
        if _one(con, 'SELECT id FROM collab_quest_progress WHERE level_clear_id = ?', clear['id']): return 'already'
        result = 'part-only'
    else:
        result = _insert_level_clear(con, tasks, admin, user_id, quest, level, created_at)
        clear = _one(con, find_clear, user_id, level['id'])
    con.execute('INSERT INTO collab_quest_progress (level_clear_id, part, video, created_at) VALUES (?, ?, ?, ?)',
                (clear['id'], part, video, created_at))
    _log(con, admin, user_id, f"합작 파트 추가: {quest['name']}ㅣ{part}")
    return result


def is_part_done(con, quest_id, part):
    return bool(_one(con, '''
        SELECT progress.id FROM collab_quest_progress AS progress JOIN level_clears ON level_clears.id = level_clear_id
        JOIN levels ON levels.id = level_id WHERE quest_id = ? AND part = ?
    ''', quest_id, part))


def add_part(admin, user_id, quest_id, part, video, created_at):
    with _transaction() as (con, tasks): return try_part(con, tasks, admin, user_id, quest_id, part, video, created_at)


def delete_part(admin, progress_id):
    """파트를 완료 전으로 되돌린다. 레벨 클리어와 경험치는 그대로 둔다"""
    with _transaction() as (con, _):
        found = _one(con, '''
            SELECT part, user_id FROM collab_quest_progress JOIN level_clears ON level_clears.id = level_clear_id
            WHERE collab_quest_progress.id = ?
        ''', progress_id)
        if not found: return 'wrong'
        con.execute('DELETE FROM collab_quest_progress WHERE id = ?', (progress_id,))
        _log(con, admin, found['user_id'], f"합작 파트 삭제: {found['part']}")
    return 'deleted'


def reset_row(admin, quest_id, row):
    """모든 파트가 완료된 행('1-A')의 진행도를 비운다. 레벨 클리어와 경험치는 그대로 둔다"""
    with _transaction() as (con, _):
        rows = {f"{n}-{r['name']}": r for quest in data.get_collab_quests() if quest['id'] == quest_id
                for n, level in enumerate(quest['levels'], start=1) for r in level['rows']}
        if row not in rows or rows[row]['done'] < len(rows[row]['tiles']): return 'wrong'
        done = con.execute('''
            SELECT progress.id, progress.part, level_clears.user_id FROM collab_quest_progress AS progress
            JOIN level_clears ON level_clears.id = level_clear_id JOIN levels ON levels.id = level_id
            WHERE quest_id = ? AND part LIKE ?
        ''', (quest_id, row + '-%')).fetchall()
        for progress in done:
            con.execute('DELETE FROM collab_quest_progress WHERE id = ?', (progress['id'],))
            _log(con, admin, progress['user_id'], f"합작 진행도 리셋: {progress['part']}")
    return 'reset'


def _challenges_done(con, user_id, tier):
    cleared = {row['level'] for row in con.execute('SELECT level FROM challenge_submission WHERE user_id = ?', (user_id,))}
    return all(level['id'] in cleared for level in data.get_challenges()[tier])


def _set_tier(con, admin, user_id, before, after):
    con.execute('UPDATE users SET tier = ? WHERE id = ?', (after, user_id))
    _log(con, admin, user_id, f'티어 {before} → {after}')


def set_tier(admin, user_id, tier):
    """티어를 직접 바꾼다. 디스코드 역할은 부른 쪽에서 맞춘다"""
    with _transaction() as (con, _):
        user = _one(con, 'SELECT tier FROM users WHERE id = ?', user_id)
        if not user: return 'wrong'
        if user['tier'] != tier: _set_tier(con, admin, user_id, user['tier'], tier)
    return 'tier'


def challenge_tier(level):
    """챌린지 레벨이 속한 티어. 없는 레벨이면 None"""
    return next((tier for tier, levels in data.get_challenges().items() if level in (l['id'] for l in levels)), None)


def try_challenge_clear(con, tasks, admin, user_id, level, created_at):
    """(결과, 새 티어). 티어의 챌린지 레벨을 모두 깨면 한 단계 승급한다. 승급하지 않았으면 새 티어는 None"""
    user, tier = _one(con, 'SELECT tier FROM users WHERE id = ?', user_id), challenge_tier(level)
    # 티어는 한 단계씩만 오르므로 바로 위 티어의 레벨만 받는다
    if not user or tier is None or tier != user['tier'] - 1: return 'wrong', None
    if _one(con, 'SELECT id FROM challenge_submission WHERE user_id = ? AND level = ?', user_id, level):
        return 'already', None
    con.execute('INSERT INTO challenge_submission (user_id, level, created_at) VALUES (?, ?, ?)', (user_id, level, created_at))
    tasks.append({'type': 'challenge clear', 'submitted_at': created_at, 'user_id': user_id, 'level': level})
    _log(con, admin, user_id, f'챌린지 클리어 추가: {level}')
    if not _challenges_done(con, user_id, tier): return 'added', None
    tasks.append({'type': 'tier up', 'submitted_at': created_at, 'user_id': user_id, 'tier': tier})
    _set_tier(con, admin, user_id, tier + 1, tier)
    return 'tier-up', tier


def add_challenge_clear(admin, user_id, level, created_at):
    with _transaction() as (con, tasks): return try_challenge_clear(con, tasks, admin, user_id, level, created_at)


def delete_challenge_clear(admin, user_id, clear_id):
    """(결과, 새 티어). 이 때문에 지금 티어의 승급 조건이 깨지면 한 단계 내린다"""
    with _transaction() as (con, _):
        clear = _one(con, 'SELECT * FROM challenge_submission WHERE id = ? AND user_id = ?', clear_id, user_id)
        user = _one(con, 'SELECT tier FROM users WHERE id = ?', user_id)
        if not clear or not user: return 'wrong', None
        tier = user['tier']
        checked = tier in data.get_challenges()
        was_done = checked and _challenges_done(con, user_id, tier)
        con.execute('DELETE FROM challenge_submission WHERE id = ?', (clear_id,))
        _log(con, admin, user_id, f"챌린지 클리어 삭제: {clear['level']}")
        if not was_done or _challenges_done(con, user_id, tier): return 'deleted-challenge', None
        _set_tier(con, admin, user_id, tier, tier + 1)
        return 'tier-down', tier + 1
