"""관리자가 퀘스트, 레벨, 이벤트 퀘스트를 고친다. 결과 값과 기록 방식은 records.py와 같다.

이벤트 퀘스트의 정보는 DB와 event_quest_info.json 두 곳에 있다. DB를 먼저 고치고 JSON을 맞춘다.
"""
from main.api import data
from main.api.records import _log, _one, _title, _transaction
from main.config import read_json, read_maintenance, write_json, write_maintenance

NO_USER = ''  # 유저와 관계없는 변경 기록
CLEAR_COUNT = '(SELECT COUNT(*) FROM level_clears WHERE level_id = levels.id)'


def _read_event():
    return read_json(data.EVENT_QUEST_INFO_PATH, None)


def _is_event(quest_id):
    event = _read_event()
    return bool(event) and event['quest']['quest_id'] == quest_id


def _write_event(**changes):
    """이벤트 정보를 고치고, 레벨 목록을 DB에 맞춘다"""
    event = _read_event()
    event['quest'].update(changes)
    levels = data._query('SELECT * FROM levels WHERE quest_id = ? ORDER BY id', (event['quest']['quest_id'],))
    event['levels'] = {str(n): {**{key: level[key] for key in ('artist', 'song', 'creator', 'exp', 'url')},
                                'level_id': [level['id']]} for n, level in enumerate(levels, start=1)}
    write_json(data.EVENT_QUEST_INFO_PATH, event)


def _find_quest(con, quest_id):
    """고칠 수 있는 퀘스트. 지난 이벤트 퀘스트와 없는 퀘스트는 None"""
    quest = _one(con, 'SELECT * FROM quests WHERE id = ?', quest_id)
    return quest if quest and (quest['type'] != data.EVENT or _is_event(quest_id)) else None


def get_quests():
    event = _read_event()
    quests = data._query('''
        SELECT quests.*, (SELECT COUNT(*) FROM levels WHERE quest_id = quests.id) AS levels FROM quests
        WHERE type != ? OR id = ? ORDER BY type = ? DESC, stars, id
    ''', (data.EVENT, event['quest']['quest_id'] if event else None, data.EVENT))
    return {'quests': quests, 'open': bool(event and event['open'])}


def get_quest(quest_id):
    """퀘스트와 레벨. 이벤트 퀘스트면 event에 이벤트 정보가 있다. 없는 퀘스트면 None"""
    quests = data._query('SELECT * FROM quests WHERE id = ?', (quest_id,))
    event = _read_event() if _is_event(quest_id) else None
    if not quests or quests[0]['type'] == data.EVENT and not event: return None
    levels = data._query(f'SELECT *, {CLEAR_COUNT} AS clears FROM levels WHERE quest_id = ? ORDER BY id', (quest_id,))
    return {'quest': quests[0], 'levels': levels, 'event': event and {**event['quest'], 'open': event['open']},
            'has_parts': _has_parts(quest_id)}


def _has_parts(quest_id):
    # 파트 목록은 레벨을 순서로 가리키므로, 레벨을 지우면 다른 레벨의 파트로 밀린다
    return str(quest_id) in data._load_json('collab_parts.json')


def _insert_level(con, quest_id, level):
    con.execute('''
        INSERT INTO levels (quest_id, artist, song, creator, exp, url)
        VALUES (:quest_id, :artist, :song, :creator, :exp, :url)
    ''', {**level, 'quest_id': quest_id})


def add_quest(admin, quest, level):
    """(결과, 퀘스트 ID). 레벨이 없는 퀘스트는 봇이 보여주지 못하므로 첫 레벨과 함께 만든다"""
    with _transaction() as (con, _):
        if _one(con, 'SELECT id FROM quests WHERE name = ?', quest['name']): return 'same-name', None
        quest_id = con.execute('INSERT INTO quests (name, stars, type, req, exp) VALUES (:name, :stars, 0, :req, :exp)',
                               quest).lastrowid
        _insert_level(con, quest_id, level)
        _log(con, admin, NO_USER, f"퀘스트 추가: {quest['name']}ㅣ{_title(level)}")
    return 'added', quest_id


def edit_quest(admin, quest_id, changes, event_changes):
    with _transaction() as (con, _):
        quest = _find_quest(con, quest_id)
        if not quest: return 'wrong'
        if _one(con, 'SELECT id FROM quests WHERE name = ? AND id != ?', changes['name'], quest_id): return 'same-name'
        changes = {**{key: quest[key] for key in ('name', 'stars', 'req', 'exp')}, **changes}
        con.execute('UPDATE quests SET name = :name, stars = :stars, req = :req, exp = :exp WHERE id = :id',
                    {**changes, 'id': quest_id})
        changed = [f'{key} {quest[key]} → {changes[key]}' for key in ('name', 'stars', 'req', 'exp') if quest[key] != changes[key]]
        _log(con, admin, NO_USER, ', '.join([f"퀘스트 수정: {quest['name']}", *changed]))
    if quest['type'] == data.EVENT:
        _write_event(name=changes['name'], stars=changes['stars'], exp=changes['exp'], **event_changes)
    return 'edited'


def delete_quest(admin, quest_id):
    """클리어 기록이 없는 일반 퀘스트를 레벨과 함께 지운다"""
    with _transaction() as (con, _):
        quest = _find_quest(con, quest_id)
        if not quest or quest['type'] != 0: return 'wrong'
        if (_one(con, 'SELECT id FROM quest_clears WHERE quest_id = ?', quest_id)
                or _one(con, f'SELECT id FROM levels WHERE quest_id = ? AND {CLEAR_COUNT} > 0', quest_id)): return 'has-clears'
        con.execute('DELETE FROM levels WHERE quest_id = ?', (quest_id,))
        con.execute('DELETE FROM quests WHERE id = ?', (quest_id,))
        _log(con, admin, NO_USER, f"퀘스트 삭제: {quest['name']}")
    return 'deleted'


def add_level(admin, quest_id, level):
    with _transaction() as (con, _):
        quest = _find_quest(con, quest_id)
        if not quest: return 'wrong'
        _insert_level(con, quest_id, level)
        _log(con, admin, NO_USER, f"레벨 추가: {quest['name']}ㅣ{_title(level)}")
    if quest['type'] == data.EVENT: _write_event()
    return 'added'


def edit_level(admin, quest_id, level_id, level):
    with _transaction() as (con, _):
        quest = _find_quest(con, quest_id)
        old = _one(con, 'SELECT * FROM levels WHERE id = ? AND quest_id = ?', level_id, quest_id)
        if not quest or not old: return 'wrong'
        con.execute('''
            UPDATE levels SET artist = :artist, song = :song, creator = :creator, exp = :exp, url = :url WHERE id = :id
        ''', {**level, 'id': level_id})
        changed = [f"{key} {old[key] or '없음'} → {level[key] or '없음'}" for key in level if (old[key] or None) != (level[key] or None)]
        _log(con, admin, NO_USER, ', '.join([f"레벨 수정: {quest['name']}ㅣ{_title(old)}", *changed]))
    if quest['type'] == data.EVENT: _write_event()
    return 'edited'


def delete_level(admin, quest_id, level_id):
    with _transaction() as (con, _):
        quest = _find_quest(con, quest_id)
        level = _one(con, f'SELECT *, {CLEAR_COUNT} AS clears FROM levels WHERE id = ? AND quest_id = ?', level_id, quest_id)
        if not quest or not level or _has_parts(quest_id): return 'wrong'
        if level['clears']: return 'has-clears'
        if not _one(con, 'SELECT id FROM levels WHERE quest_id = ? AND id != ?', quest_id, level_id): return 'last-level'
        con.execute('DELETE FROM levels WHERE id = ?', (level_id,))
        _log(con, admin, NO_USER, f"레벨 삭제: {quest['name']}ㅣ{_title(level)}")
    if quest['type'] == data.EVENT: _write_event()
    return 'deleted'


def set_event_open(admin, on):
    event = _read_event()
    if not event: return 'wrong'
    with _transaction() as (con, _):
        _log(con, admin, NO_USER, f"이벤트 {'열기' if on else '닫기'}: {event['quest']['name']}")
        write_json(data.EVENT_QUEST_INFO_PATH, {**event, 'open': on})
    return 'opened' if on else 'closed'


def set_maintenance(admin, on):
    with _transaction() as (con, _):
        _log(con, admin, NO_USER, f"점검 {'켜기' if on else '끄기'}")
        write_maintenance(on)


def is_maintenance():
    return read_maintenance()
