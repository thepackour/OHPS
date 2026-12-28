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
    """퀘스트마다 있는 채보(charts.json)를 앞 채보가 끝난 자리에 이어 붙인다.

    angles는 얼불춤 레벨 파일의 angleData처럼 다음 타일로 가는 방향이다.
    0은 오른쪽, 90은 위이고, 999(미드스핀)는 온 방향으로 되돌아간다. 0번 타일은 그리지 않는다.
    icons의 키는 타일 번호이고, 토끼는 빨라지는 곳, 달팽이는 느려지는 곳, 소용돌이는 회전 방향이 바뀌는 곳이다.
    """
    all_charts = _load_json('charts.json')
    points, spans, midspins, angle = [(0, 0)], [], set(), 0
    for quest in quests:
        chart = all_charts.get(str(quest['id']))
        if not chart: continue
        start = len(points)
        for value in chart['angles']:
            if value == 999: midspins.add(len(points) - 1)
            angle = angle + 180 if value == 999 else value
            x, y = points[-1]
            points.append((x + math.cos(math.radians(angle)), y - math.sin(math.radians(angle))))
        spans.append((quest, chart, start, len(points)))

    x, y = points[-1]
    points.append((x + math.cos(math.radians(angle)), y - math.sin(math.radians(angle))))
    charts = [{'quest': quest, 'effect': chart.get('effect'), 'icons': _icons(chart, points[start:end]),
               'tiles': [_tile(*points[i - 1:i + 2], i in midspins) for i in range(start, end)],
               'line': _path(points[start:end]), 'box': _box(points[start:end])}
              for quest, chart, start, end in spans]
    return {'charts': charts, 'box': _box(points[1:-1])}


def _icons(chart, points):
    """타일 위에 올릴 아이콘. 소용돌이는 바뀐 뒤의 회전 방향을 따라 뒤집는다"""
    icons, reverse = [], False
    for tile, kind in sorted((int(tile), kind) for tile, kind in chart.get('icons', {}).items()):
        if kind == 'twirl': reverse = not reverse
        x, y = points[tile - 1]
        icons.append({'kind': kind, 'x': round(x, 3), 'y': round(y, 3), 'flip': kind == 'twirl' and reverse})
    return icons


def _path(points):
    return 'M' + 'L'.join(f'{x:.3f} {y:.3f}' for x, y in points)


def _box(points, margin=0.9):
    xs, ys = zip(*points)
    return [round(n, 2) for n in (min(xs) - margin, min(ys) - margin,
                                  max(xs) - min(xs) + 2 * margin, max(ys) - min(ys) + 2 * margin)]


def _tile(before, center, after, midspin=False):
    """앞뒤 타일과의 중간 지점에서 끝나는 타일 하나. 안쪽은 테두리만큼 작게 그린다"""
    if midspin: return _midspin(before, center)
    def toward(point, length): return tuple(c + (p - c) * length for c, p in zip(center, point))
    turn = sum((c - b) * (a - c) for b, c, a in zip(before, center, after))
    return {'edge': _path([toward(before, .5), center, toward(after, .5)]),
            'fill': _path([toward(before, .43), center, toward(after, .43)]),
            'shape': 'sharp' if turn < -.3 else None}


def _midspin(before, center):
    """미드스핀 타일. 들어온 쪽은 반 칸이고, 반대쪽은 뾰족한 오각형이다"""
    (x, y), dx, dy = center, center[0] - before[0], center[1] - before[1]
    def pentagon(back, shoulder, half, tip):
        corners = [(back, half), (shoulder, half), (tip, 0), (shoulder, -half), (back, -half)]
        return _path([(x + a * dx - b * dy, y + a * dy + b * dx) for a, b in corners]) + 'Z'
    return {'edge': pentagon(-.5, 0, .29, .29), 'fill': pentagon(-.43, -.03, .22, .19), 'shape': 'midspin'}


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
