"""관리자가 유저와 클리어 기록을 보고 고친다. 고친 내용은 admin_log에 남긴다.

고치는 함수는 화면에 보여줄 결과를 돌려준다. 'wrong'이면 아무것도 바뀌지 않았다.
"""
import datetime
import sqlite3
import threading
from contextlib import closing, contextmanager
from pathlib import Path

from main.api import data
from main.config import read_task_queue, write_task_queue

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
    level_clears = data._query('''
        SELECT level_clears.id, level_clears.created_at, level_id, levels.artist, levels.song, levels.exp,
               quests.name AS quest, (SELECT COUNT(*) FROM collab_quest_progress WHERE level_clear_id = level_clears.id) AS parts
        FROM level_clears LEFT JOIN levels ON levels.id = level_id LEFT JOIN quests ON quests.id = levels.quest_id
        WHERE user_id = ? ORDER BY level_clears.created_at DESC, level_clears.id DESC
    ''', (user_id,))
    quest_clears = data._query('''
        SELECT quest_clears.id, quest_clears.created_at, quest_id, quests.name AS quest, quests.exp
        FROM quest_clears LEFT JOIN quests ON quests.id = quest_id
        WHERE user_id = ? ORDER BY quest_clears.created_at DESC, quest_clears.id DESC
    ''', (user_id,))
    return {'user': users[0], 'level_clears': level_clears, 'quest_clears': quest_clears, 'quests': data.get_quests()}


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
    con.execute('INSERT INTO quest_clears (user_id, quest_id, created_at) VALUES (?, ?, ?)',
                (user_id, quest['id'], created_at))
    before, after = _add_exp(con, user_id, _reward(quest))
    tasks.append({'type': 'quest clear', 'submitted_at': created_at, 'user_id': user_id, 'quest_id': quest['id'],
                  'exp_before': before, 'exp_after': after})
    _log(con, admin, user_id, f"올클리어 추가: {quest['name']} (경험치 {before} → {after})")


def add_level_clear(admin, user_id, level_id, created_at):
    """레벨 클리어를 넣는다. 퀘스트의 레벨을 모두 깼으면 올클리어도 넣는다"""
    with _transaction() as (con, tasks):
        level = _one(con, 'SELECT * FROM levels WHERE id = ?', level_id)
        quest = level and _one(con, 'SELECT * FROM quests WHERE id = ?', level['quest_id'])
        if not quest or quest['type'] == data.EVENT or not _one(con, 'SELECT id FROM users WHERE id = ?', user_id):
            return 'wrong'
        if _one(con, 'SELECT id FROM level_clears WHERE user_id = ? AND level_id = ?', user_id, level_id): return 'already'
        con.execute('INSERT INTO level_clears (user_id, level_id, created_at) VALUES (?, ?, ?)',
                    (user_id, level_id, created_at))
        before, after = _add_exp(con, user_id, _reward(level))
        tasks.append({'type': 'level clear', 'submitted_at': created_at, 'user_id': user_id, 'level_id': level_id,
                      'exp_before': before, 'exp_after': after})
        _log(con, admin, user_id, f"레벨 클리어 추가: {quest['name']}ㅣ{_title(level)} (경험치 {before} → {after})")

        if (con.execute(ALL_CLEARED, (quest['id'], user_id)).fetchone()[0]
                and not _one(con, 'SELECT id FROM quest_clears WHERE user_id = ? AND quest_id = ?', user_id, quest['id'])):
            _insert_quest_clear(con, tasks, admin, user_id, quest, created_at)
            return 'added-all'
    return 'added'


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
    before, after = _add_exp(con, user_id, -_reward(quest))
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
        before, after = _add_exp(con, user_id, -_reward(level))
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
