"""웹사이트에 보여줄 데이터를 봇의 DB와 JSON에서 읽는다. DB는 읽기 전용으로만 연다."""
import json
import math
import os
import re
import sqlite3
from contextlib import closing
from pathlib import Path

from main.config import DB_PATH, EVENT_QUEST_INFO_PATH

JSON_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'db', 'json')

COLLAB, EVENT = 1, 2

REQUIREMENTS = {
    1: ('한손 클리어', 'One-handed clear'),
    2: ('한손 완벽한 플레이', 'One-handed Pure Perfect'),
    3: ('한손 3키 클리어', 'One-handed 3 key Clear'),
}
COLLAB_REQUIREMENT = ('원하는 파트 하나만 한손 클리어', 'Complete only one part you want')

# 시트의 퀘스트 머리글 색 순서
COLORS = ('red', 'orange', 'yellow', 'green', 'teal', 'blue', 'sky', 'purple', 'pink', 'brick')


def _query(sql, params=()):
    with closing(sqlite3.connect(f'{Path(DB_PATH).as_uri()}?mode=ro', uri=True, timeout=5)) as con:
        con.row_factory = sqlite3.Row
        return [dict(row) for row in con.execute(sql, params)]


def _load_json(filename):
    with open(os.path.join(JSON_DIR, filename), encoding='utf-8') as f:
        return json.load(f)


def with_link(level):
    """레벨에 표시할 이름과 링크 버튼 정보를 붙인다."""
    url = level.get('url') or ''
    official = None if level['artist'] else re.match(r'[A-Z0-9]+-X\b', level['song'])
    if not url.startswith(('https://', 'http://')):
        kind, label, url = ('official', official[0], None) if official else (None, None, None)
    elif 'youtu' in url: kind, label = 'youtube', 'Youtube'
    elif 'steamcommunity.com' in url: kind, label = 'workshop', 'Workshop'
    else: kind, label = 'download', 'Download'
    title = f"{level['artist']} - {level['song']}" if level['artist'] else level['song']
    return {**level, 'title': title, 'url': url, 'link_kind': kind, 'link_label': label}


def get_quests():
    levels = {}
    for level in _query('SELECT * FROM levels ORDER BY id'):
        levels.setdefault(level['quest_id'], []).append(with_link(level))
    quests = _query('SELECT * FROM quests WHERE type != ? ORDER BY stars, id', (EVENT,))
    for i, quest in enumerate(quests):
        quest['color'] = COLORS[i % len(COLORS)]
        quest['collab'] = quest['type'] == COLLAB
        quest['req'] = COLLAB_REQUIREMENT if quest['collab'] else REQUIREMENTS.get(quest['req'], ('', ''))
        quest['levels'] = levels.get(quest['id'], [])
    return quests


def get_track(quests):
    """퀘스트를 얼불춤 타일처럼 잇는다. 같은 난이도는 오른쪽으로, 난이도가 오르면 위로 한 칸"""
    col, row, tiles, steps = 1, 1, [], []
    for i, quest in enumerate(quests):
        if i and quest['stars'] > quests[i - 1]['stars']: row += 1
        elif i: col += 1
        if not i or quest['stars'] > quests[i - 1]['stars']: steps.append({'stars': quest['stars'], 'col': col, 'row': row})
        tiles.append({'quest': quest, 'col': col, 'row': row})
    return {'tiles': tiles, 'steps': steps, 'cols': col, 'rows': row}


def get_event():
    """진행 중인 이벤트 퀘스트. 없으면 None"""
    try:
        with open(EVENT_QUEST_INFO_PATH, encoding='utf-8') as f:
            info = json.load(f)
    except FileNotFoundError:
        return None
    if not info['open']: return None
    return {**info['quest'], 'levels': [with_link(level) for level in info['levels'].values()]}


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
        tiers.setdefault(int(key.split('-')[0]), []).append(with_link(level))
    return tiers


def min_exp(level):
    # main.calc.minEXP와 같은 값. 웹 컨테이너가 numpy를 불러오지 않도록 따로 둔다
    return math.ceil((1.2 ** level - 1.2) / 0.012)
