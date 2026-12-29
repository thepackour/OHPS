"""봇 프로필 이미지를 서비스 상태에 맞춘다. 봇이 멈춰도 바꿀 수 있도록 봇과 다른 컨테이너에서 실행한다."""
import datetime
import hashlib
import http.client
import os
import time
import urllib.error
import urllib.request

from main.api import discord
from main.config import AVATAR_PATH, read_heartbeat, read_json, read_maintenance, require_env, write_json

# 이 화면은 웹사이트, API, DB가 모두 정상이어야 열린다
WEB_URL = os.getenv('OHPS_WEB_URL', 'http://127.0.0.1:8000') + '/quests'
IMAGE_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'images')
KST = datetime.timezone(datetime.timedelta(hours=9))

CHECK_SECONDS = 60
HEARTBEAT_SECONDS = 120  # 봇은 30초마다 기록한다
OUTAGE_SECONDS = 600     # 이만큼 이어져야 장애나 복구로 본다. 이미지가 자주 바뀌지 않게 한다
RETRY_SECONDS = 600
NETWORK_ERRORS = (OSError, http.client.HTTPException)  # 연결 오류, 시간 초과, 4xx와 5xx 응답


def find_problems():
    problems = []
    if time.time() - read_heartbeat() > HEARTBEAT_SECONDS: problems.append('봇이 디스코드에 연결되어 있지 않음')
    try:
        with urllib.request.urlopen(WEB_URL, timeout=10): pass
    except NETWORK_ERRORS as e:
        problems.append(f'웹사이트를 열 수 없음 ({e})')
    return problems


class Outage:
    def __init__(self, active):
        self.active = active
        self.since = None  # 지금 판단과 다른 상태가 시작된 시각

    def update(self, healthy, now):
        if healthy != self.active:
            self.since = None
            return
        if self.since is None: self.since = now
        if now - self.since >= OUTAGE_SECONDS:
            self.active, self.since = not self.active, None


def choose_image(maintenance, outage, today):
    if maintenance: return 'maintenance'
    if outage: return 'outage'
    if (today.month, today.day) == (4, 1): return 'april'
    return 'normal'


class Avatar:
    def __init__(self):
        self.current = read_json(AVATAR_PATH, {})
        self.retry_at = 0

    def show(self, image, now):
        with open(os.path.join(IMAGE_DIR, image + '.png'), 'rb') as f: png = f.read()
        # 이미지 파일을 바꿔 배포했을 때도 다시 올리도록 내용까지 비교한다
        target = {'image': image, 'sha256': hashlib.sha256(png).hexdigest()}
        if target == self.current or now < self.retry_at: return
        try:
            discord.set_avatar(png)
        except NETWORK_ERRORS as e:
            wait = RETRY_SECONDS
            if isinstance(e, urllib.error.HTTPError):
                with e:
                    try: wait = max(wait, float(e.headers.get('Retry-After', 0)))
                    except ValueError: pass
            self.retry_at = now + wait
            print(f'프로필 이미지를 {image}(으)로 바꾸지 못함: {e}. {wait:.0f}초 뒤 다시 시도')
            return
        self.current = target
        print(f'프로필 이미지를 {image}(으)로 바꿈')
        # 저장에 실패해 종료되면 재시작할 때마다 이미지를 다시 올리게 되므로 넘어간다
        try: write_json(AVATAR_PATH, target)
        except OSError as e: print(f'프로필 이미지 기록을 저장하지 못함: {e}')


def run():
    require_env('OHPS_TOKEN')
    avatar = Avatar()
    outage = Outage(avatar.current.get('image') == 'outage')
    last_problems = []
    while True:
        problems = find_problems()
        if problems != last_problems: print('상태:', ', '.join(problems) or '정상')
        last_problems = problems
        now = time.monotonic()
        outage.update(not problems, now)
        avatar.show(choose_image(read_maintenance(), outage.active, datetime.datetime.now(KST)), now)
        time.sleep(CHECK_SECONDS)


if __name__ == '__main__':
    try: run()
    except KeyboardInterrupt: pass
