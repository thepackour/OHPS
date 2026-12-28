"""봇의 DB와 JSON에서 정보를 읽는다. DB는 읽기 전용으로만 연다."""
import json
import os
import sqlite3
from contextlib import closing
from pathlib import Path

from main.config import DB_PATH, EVENT_QUEST_INFO_PATH

JSON_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'db', 'json')

COLLAB, EVENT = 1, 2


def _query(sql, params=()):
    with closing(sqlite3.connect(f'{Path(DB_PATH).as_uri()}?mode=ro', uri=True, timeout=5)) as con:
        con.row_factory = sqlite3.Row
        return [dict(row) for row in con.execute(sql, params)]


def _load_json(filename):
    with open(os.path.join(JSON_DIR, filename), encoding='utf-8') as f:
        return json.load(f)


def get_quests():
    levels = {}
    for level in _query('SELECT * FROM levels ORDER BY id'):
        levels.setdefault(level['quest_id'], []).append(level)
    quests = _query('SELECT * FROM quests WHERE type != ? ORDER BY stars, id', (EVENT,))
    for quest in quests:
        quest['collab'] = quest['type'] == COLLAB
        quest['levels'] = levels.get(quest['id'], [])
    return quests


def get_event():
    """진행 중인 이벤트 퀘스트. 없으면 None"""
    try:
        with open(EVENT_QUEST_INFO_PATH, encoding='utf-8') as f:
            info = json.load(f)
    except FileNotFoundError:
        return None
    if not info['open']: return None
    return {**info['quest'], 'levels': list(info['levels'].values())}


def get_collab_quests():
    done = {}
    for row in _query('''
        SELECT levels.quest_id, progress.part FROM collab_quest_progress AS progress
        JOIN level_clears ON level_clears.id = progress.level_clear_id
        JOIN levels ON levels.id = level_clears.level_id
    '''):
        done.setdefault(row['quest_id'], set()).add(row['part'])

    all_parts = _load_json('collab_parts.json')
    quests = [quest for quest in get_quests() if quest['collab']]
    for quest in quests:
        parts = all_parts.get(str(quest['id']), {})
        for n, level in enumerate(quest['levels'], start=1):
            level['rows'] = []
            for row, info in parts.get(str(n), {}).items():
                tiles = [{'start': start, 'end': end, 'done': f'{n}-{row}-{k}' in done.get(quest['id'], ())}
                         for k, (start, end) in enumerate(info['tiles'], start=1)]
                level['rows'].append({'name': row, 'ref': info['ref'], 'tiles': tiles,
                                      'done': sum(tile['done'] for tile in tiles)})
    return quests


def get_challenges():
    """{티어 번호: [레벨, ...]}"""
    tiers = {}
    for key, level in _load_json('challenge_levels.json').items():
        tiers.setdefault(int(key.split('-')[0]), []).append(level)
    return tiers
