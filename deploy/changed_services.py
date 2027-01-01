"""서버에서 도는 버전과 지금 커밋을 비교해, 다시 시작할 서비스를 한 줄로 출력한다.

표준 입력: 한 줄에 `컨테이너이름 실행중인커밋`. 줄이 없거나 커밋을 알 수 없는 서비스는 다시 시작한다.
"""
import subprocess
import sys

BOT, API, WEB, STATUS, CHECKER = ALL = ('ohps-bot', 'ohps-api', 'ohps-web', 'ohps-status', 'ohps-checker')

# 이미지나 실행 설정에 들어가는 경로. 나머지(문서, 테스트 등)는 바뀌어도 다시 시작하지 않는다
DEPLOYED = ('main/', 'requirements.txt', 'Dockerfile', '.dockerignore', 'docker-compose.yml')

# 일부 서비스만 쓰는 경로. 위에 있는 것이 먼저고, 여기 없는 경로는 모두 같이 쓰는 것으로 본다
OWNERS = (
    ('main/web/', {WEB}),
    ('main/db/json/charts.json', {WEB}),
    ('main/api/__init__.py', {API, STATUS, CHECKER}),
    ('main/api/discord.py', {API, STATUS, CHECKER}),
    ('main/api/', {API, CHECKER}),
    ('main/checker/', {CHECKER}),
    ('main/status/', {STATUS}),
    ('main/OHPS_helper_ctx.py', {BOT}),
    ('main/admin.py', {BOT}),  # 관리자 도구는 ohps-bot 안에서 실행한다
    ('main/calc/', {BOT}),
    ('main/debug/', {BOT}),
    ('main/dto/', {BOT}),
    ('main/msgformat/', {BOT}),
    ('main/sheet/', {BOT}),
)


def services_for(path):
    if not path.startswith(DEPLOYED): return set()
    for prefix, services in OWNERS:
        if path.startswith(prefix): return services
    return set(ALL)


def changed_files(revision):
    """revision부터 지금 커밋까지 바뀐 파일. 비교할 수 없으면 None"""
    result = subprocess.run(['git', 'diff', '--name-only', '--no-renames', '-z', revision, 'HEAD', '--'],
                            capture_output=True, text=True, encoding='utf-8')
    return result.stdout.split('\0')[:-1] if result.returncode == 0 else None


def services_to_restart(running):
    restart = []
    for service in ALL:
        files = changed_files(running[service]) if running.get(service) else None
        if files is None or any(service in services_for(path) for path in files):
            restart.append(service)
    return restart


if __name__ == '__main__':
    lines = [line.split() for line in sys.stdin]
    print(*services_to_restart({line[0]: line[1] for line in lines if len(line) == 2}))
