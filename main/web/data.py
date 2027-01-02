"""API에서 받은 정보를 화면에 맞게 바꾼다. DB는 직접 열지 않는다."""
import json
import math
import os
import re
import urllib.parse
import urllib.request

API_URL = os.getenv('OHPS_API_URL') or 'http://127.0.0.1:8001'
CHARTS_PATH = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'db', 'json', 'charts.json')

REQUIREMENTS = {
    1: ('한손 클리어', 'One-handed clear'),
    2: ('한손 완벽한 플레이', 'One-handed Pure Perfect'),
    3: ('한손 3키 클리어', 'One-handed 3 key Clear'),
}
COLLAB_REQUIREMENT = ('원하는 파트 하나만 한손 클리어', 'Complete only one part you want')

# 거절한 이유. 영상과 관련된 것 말고는 제출 화면의 필독 사항과 같다
REASONS = {
    'one-hand': ('한손 클리어 영상만 인정됩니다.', 'Only one-handed clear video is allowed.'),
    'strict': ('엄격 판정만 인정됩니다.', 'Only strict clear is allowed.'),
    'camera': ('제출 영상에는 키뷰어, 손캠이 필요합니다.', 'Submission video must include keyviewer and hand-cam.'),
    'video': ('영상을 볼 수 없습니다.', 'The video cannot be played.'),
    'other': ('기타', 'Other'),
}

# 유저가 영상 화면에 표시한 곳
HANDS = .18  # 손캠에서 손이 보인 장면이 이보다 적으면 손이 없는 것으로 본다
SAME_KEYS = .35  # 손캠의 움직임으로 키뷰어를 맞힌 정도가 이보다 적으면 서로 다른 화면으로 본다
OTHER_MAP = .3  # 기준 영상과 일치하는 구간이 이보다 적으면 다른 맵으로 본다
BOXES = {'keyviewer': ('키뷰어', 'Keyviewer'), 'handcam': ('손캠', 'Hand-cam')}

# 퀘스트 색은 첫 번째부터 무지개 순서로 돌아간다
COLORS = ('red', 'orange', 'yellow', 'green', 'sky', 'indigo', 'violet')

# 같은 서버 안의 API를 부르므로 프록시 설정을 쓰지 않는다
_opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def _get(path, headers={}):
    with _opener.open(urllib.request.Request(f'{API_URL}/api{path}', headers=headers), timeout=15) as res:
        return json.load(res)


def _load_charts():
    with open(CHARTS_PATH, encoding='utf-8') as f:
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


def _with_style(quests):
    for i, quest in enumerate(quests):
        quest['color'] = COLORS[i % len(COLORS)]
        quest['req'] = COLLAB_REQUIREMENT if quest['collab'] else REQUIREMENTS.get(quest['req'], ('', ''))
        quest['levels'] = [with_link(level) for level in quest['levels']]
    return quests


def get_quests():
    return _with_style(_get('/quests'))


def get_collab_quests():
    # 퀘스트 색은 전체 목록에서의 순서로 정해지므로 퀘스트 화면과 맞춘다
    colors = {quest['id']: quest['color'] for quest in get_quests()}
    quests = _with_style(_get('/collab'))
    for quest in quests: quest['color'] = colors[quest['id']]
    return quests


def get_event():
    """진행 중인 이벤트 퀘스트. 없으면 None"""
    event = _get('/event')
    return event and {**event, 'levels': [with_link(level) for level in event['levels']]}


def get_challenges():
    """{티어 번호: [레벨, ...]}"""
    return {int(tier): [with_link(level) for level in levels] for tier, levels in _get('/challenges').items()}


def get_username(cookie):
    """화면 위쪽에 보여줄 이름. API가 꺼져 있어도 화면은 보여야 하므로 오류는 넘긴다"""
    if not cookie: return None
    try: user = _get('/auth/user', {'Cookie': cookie})
    except OSError: return None
    return user and user['username']


def get_me(cookie):
    """디스코드로 로그인한 유저. 로그인하지 않았으면 None"""
    return _get('/me', {'Cookie': cookie}) if cookie else None


def _get_mine(cookie):
    """로그인한 유저의 클리어와 제출한 영상. 로그인하지 않았으면 None"""
    mine = _get('/submissions', {'Cookie': cookie}) if cookie else None
    if mine and mine['registered']: mine['submissions'] = [_with_names(row) for row in mine['submissions']]
    return mine


def _with_names(row):
    return {**with_link({**row, 'song': row['song'] or ''}), 'reason': REASONS.get(row['reason']),
            'video_id': row['video'].partition('v=')[2][:11], 'start': row['video'].partition('&t=')[2],
            'boxes': {box: row[box].split(',') for box in BOXES if row[box]}}


def get_submit(cookie, quest_id=''):
    """영상을 제출할 퀘스트 목록과 고른 퀘스트. 레벨마다 제출할 수 없으면 state에 이유가 있다"""
    quests, event = get_quests(), _get('/event')
    if event:
        quests.insert(0, {**event, 'id': event['quest_id'], 'color': 'grey', 'event': True, 'collab': False,
                          'req': (event['req_kor'], event['req_eng']),
                          'levels': [with_link({**level, 'id': level['level_id'][0]}) for level in event['levels']]})
    mine = _get_mine(cookie)
    quest = next((quest for quest in quests if str(quest['id']) == quest_id), None)
    if quest:
        if quest['collab']: quest = {**next(q for q in get_collab_quests() if q['id'] == quest['id']), 'collab': True}
        cleared, pending, parts = set(), {}, set()
        if mine and mine['registered']:
            cleared, parts = set(mine['cleared']), set(mine['pending_parts'])
            pending = {row['level_id']: row for row in mine['submissions'] if row['status'] == 'pending'}
        for n, level in enumerate(quest['levels'], start=1):
            level['state'] = 'done' if level['id'] in cleared else 'pending' if level['id'] in pending else None
            for row in level.get('rows', ()):
                for k, tile in enumerate(row['tiles'], start=1):
                    tile['part'] = f"{quest['id']}:{n}-{row['name']}-{k}"
                    tile['state'] = 'done' if tile['done'] else 'pending' if tile['part'] in parts else None
    return {'quests': quests, 'quest': quest, 'mine': mine}


def get_submit_tier(cookie):
    """다음 티어의 챌린지 레벨"""
    mine, tier, levels = _get_mine(cookie), None, []
    if mine and mine['registered']:
        tier = mine['tier'] - 1
        pending = {row['challenge'] for row in mine['submissions'] if row['status'] == 'pending'}
        levels = [{**level, 'state': 'done' if level['id'] in mine['challenges'] else 'pending' if level['id'] in pending else None}
                  for level in get_challenges().get(tier, [])]
    return {'mine': mine, 'tier': tier, 'levels': levels}


def _clock(seconds): return f'{int(seconds) // 60}:{int(seconds) % 60:02d}'


def _describe_check(row):
    """기준 영상과 비교한 결과 {'text', 'good', 'gaps'}. 비교하지 않는 제출이면 None"""
    if row['part'] or not row['has_file']: return None
    check, reference = row['check'], row['reference']
    if not reference:
        return {'text': {'waiting': '기준 영상을 만드는 중입니다.',
                         'failed': '기준 영상을 읽지 못해서 0~100% 통과를 확인하지 못했습니다. 다른 영상을 기준으로 골라주세요.',
                         None: '이 맵의 기준 영상이 없어서 0~100% 통과를 확인하지 못했습니다.'}[row['new_reference']]}
    if not check: return {'text': '기준 영상과 비교하는 중입니다. 잠시 뒤 새로고침해 주세요.'}
    if check.get('error'): return {'text': '영상을 읽지 못해서 기준 영상과 비교하지 못했습니다.'}
    cover = int(check['cover'] * 100)  # 99.9%를 100%로 보여주지 않는다
    if not check['gaps']: return {'text': '기준 영상과 처음부터 끝까지 일치합니다.', 'good': True}
    if check['cover'] < OTHER_MAP: return {'text': f'기준 영상과 {cover}%만 일치합니다. 다른 맵일 수 있습니다.'}
    text = f'기준 영상과 {cover}% 일치합니다. ' + ('다르거나 끊긴 곳을 확인해 주세요.' if check['ended'] else '마지막 부분이 다르거나 없습니다.')
    return {'text': text, 'gaps': [(start, f'{_clock(start)} ~ {_clock(end)}') for start, end in check['gaps']]}


def _describe_hands(row):
    """손캠에 손이 보이는지 확인한 결과 {'text', 'kind'}. 파일로 낸 제출이 아니면 None"""
    if not row['has_file']: return None
    if not row['handcam']: return {'text': '유저가 손캠 위치를 표시하지 않아서 손이 보이는지 확인하지 못했습니다.', 'kind': 'note'}
    if not row['hands']: return {'text': '손캠에 손이 보이는지 확인하는 중입니다.', 'kind': 'note'}
    seen = row['hands']['seen']
    if seen is None: return {'text': '영상을 읽지 못해서 손캠을 확인하지 못했습니다.', 'kind': 'warn'}
    if seen < HANDS: return {'text': f'손캠에서 손을 찾지 못했습니다. 손이 보인 장면은 {int(seen * 100)}%입니다.', 'kind': 'warn'}
    return {'text': '손캠에 손이 보입니다.', 'kind': 'good'}


def _describe_sync(row):
    """키뷰어와 손캠의 싱크를 확인한 결과 {'text', 'kind', 'moved'}. 파일로 낸 제출이 아니면 None"""
    if not row['has_file']: return None
    if not row['keyviewer'] or not row['handcam']:
        return {'text': '유저가 키뷰어와 손캠 위치를 모두 표시하지 않아서 싱크를 확인하지 못했습니다.', 'kind': 'note'}
    sync = row['sync']
    if not sync: return {'text': '키뷰어와 손캠의 싱크를 확인하는 중입니다.', 'kind': 'note'}
    if sync.get('error'): return {'text': '영상이 너무 짧거나 읽을 수 없어서 키뷰어와 손캠의 싱크를 확인하지 못했습니다.', 'kind': 'warn'}
    if sync['match'] < SAME_KEYS: return {'text': '손캠의 움직임이 키뷰어와 맞지 않습니다. 같은 플레이인지 확인해 주세요.', 'kind': 'warn'}
    if not sync['moved']: return {'text': '손캠이 키뷰어와 같이 움직이고, 싱크가 달라진 곳을 찾지 못했습니다.', 'kind': 'good'}
    return {'text': '키뷰어와 손캠의 싱크가 중간에 달라진 것 같습니다. 이 구간을 확인해 주세요.', 'kind': 'warn',
            'moved': [(start, f'{_clock(start)} ~ {_clock(end)}') for start, end in sync['moved']]}


def get_admin_submissions(cookie):
    found = _get('/admin/submissions', {'Cookie': cookie or ''})
    for row in found['pending']:
        row['req'] = COLLAB_REQUIREMENT if row['part'] else REQUIREMENTS.get(row['req'], ('', ''))
        row['checked'], row['hands_checked'], row['sync_checked'] = _describe_check(row), _describe_hands(row), _describe_sync(row)
    return {**{key: [_with_names(row) for row in rows] for key, rows in found.items()}, 'reasons': REASONS, 'names': BOXES}


def get_admin_home(q, cookie):
    """관리자 첫 화면의 유저 목록과 변경 기록"""
    home = _get('/admin?' + urllib.parse.urlencode({'q': q}), {'Cookie': cookie or ''})
    for user in home['users']: user['level'] = level_of(user['exp'] or 0)
    return {**home, 'q': q}


def get_admin_user(user_id, cookie):
    """관리자가 볼 유저 한 명. quests에는 아직 깨지 않아 추가할 수 있는 레벨과 올클리어만 남긴다"""
    found = _get(f"/admin/users/{urllib.parse.quote(user_id, safe='')}", {'Cookie': cookie or ''})
    found['user']['level'] = level_of(found['user']['exp'] or 0)
    levels = {clear['level_id'] for clear in found['level_clears']}
    quests = {clear['quest_id'] for clear in found['quest_clears']}
    for quest in found['quests']:
        quest['levels'] = [with_link(level) for level in quest['levels'] if level['id'] not in levels]
        quest['cleared'] = quest['id'] in quests
    found['level_clears'] = [{**clear, 'title': with_link(clear)['title'] if clear['song'] else None}
                             for clear in found['level_clears']]
    # 파트가 있는 합작 레벨은 파트를 골라서 추가한다
    with_parts = {level['id'] for quest in found['collab'] for level in quest['levels'] if level['rows']}
    for quest in found['quests']: quest['levels'] = [level for level in quest['levels'] if level['id'] not in with_parts]
    cleared = {clear['level'] for clear in found['challenge_clears']}
    found['next_tier'] = found['user']['tier'] - 1
    found['challenges'] = [with_link(level) for level in found['challenges'].get(str(found['next_tier']), [])
                           if level['id'] not in cleared]
    found['challenge_clears'] = [{**clear, 'title': with_link(clear)['title'] if clear['song'] else clear['level']}
                                 for clear in found['challenge_clears']]
    return found


def get_admin_quests(cookie):
    return {**_get('/admin/quests', {'Cookie': cookie or ''}), 'requirements': REQUIREMENTS}


def get_admin_quest(quest_id, cookie):
    found = _get(f"/admin/quests/{urllib.parse.quote(quest_id, safe='')}", {'Cookie': cookie or ''})
    return {**found, 'levels': [with_link(level) | {'url': level['url'] or ''} for level in found['levels']],
            'requirements': REQUIREMENTS}


def get_admin_collab(cookie):
    quests = _get('/admin/collab', {'Cookie': cookie or ''})
    for quest in quests: quest['levels'] = [with_link(level) for level in quest['levels']]
    return {'quests': quests}


def get_track(quests):
    """퀘스트마다 있는 채보(charts.json)를 앞 채보가 끝난 자리에 이어 붙인다.

    angles는 얼불춤 레벨 파일의 angleData처럼 다음 타일로 가는 방향이다.
    0은 오른쪽, 90은 위이고, 999(미드스핀)는 온 방향으로 되돌아간다. 0번 타일은 그리지 않는다.
    marks는 색을 칠할 타일 번호다. rabbit은 빨라지는 곳, snail은 느려지는 곳, twirl은 회전 방향이 바뀌는 곳이다.
    """
    all_charts = _load_charts()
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
    charts = []
    for quest, chart, start, end in spans:
        marks = chart.get('marks', {})
        tiles = [{**_tile(*points[i - 1:i + 2], i in midspins), 'mark': marks.get(str(i - start + 1))}
                 for i in range(start, end)]
        charts.append({'quest': quest, 'effect': chart.get('effect'), 'tiles': tiles,
                       'line': _path(points[start:end]), 'box': _box(points[start:end])})
    return {'charts': charts, 'box': _box(points[1:-1])}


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


def min_exp(level):
    # main.calc.minEXP와 같은 값. 웹 컨테이너가 numpy를 불러오지 않도록 따로 둔다
    return math.ceil((1.2 ** level - 1.2) / 0.012)


def level_of(exp):
    # main.calc.EXPtoLevel과 같은 값
    return int(math.log(0.012 * exp + 1.2) / math.log(1.2))
