# 서버 배포

`main`에 병합하면 [Deploy 워크플로우](../.github/workflows/deploy.yml)가 이미지를 빌드해 `ghcr.io/thepackour/ohps-helper`에 올리고, SSH로 서버에 접속해 새 이미지로 바뀐 서비스만 다시 시작한다.

sublumen 서버의 하위 서비스로, `~/sublumen/ohps/` 폴더만 쓴다. 다섯 컨테이너는 같은 이미지에서 실행 명령만 다르다.

| 컨테이너 | 하는 일 | 주소 |
|---|---|---|
| `ohps-bot` | 디스코드 봇. DB를 만들고 쓴다 | 없음 |
| `ohps-api` | DB를 읽어 JSON으로 주고, 디스코드 로그인과 유저 등록, 관리자 페이지의 요청을 처리한다 | `https://ohps.sublumen.xyz/api/` |
| `ohps-web` | API에서 정보를 받아 화면을 만든다 | `https://ohps.sublumen.xyz` |
| `ohps-status` | 봇, API, 웹사이트가 정상인지 1분마다 확인하고 봇 프로필 이미지를 바꾼다 | 없음 |
| `ohps-checker` | 파일로 낸 영상을 맵의 기준 영상과 비교하고, 손캠에 손이 보이는지와 키뷰어와 손캠의 싱크가 일정한지 확인한다 | 없음 |

API와 웹사이트는 공용 `web` 네트워크에 붙고, 공용 nginx가 주소를 나눠 준다.

서버에 필요한 것: SSH 접속(GitHub에서 접근 가능해야 함), Docker, Docker Compose v2.

## 다시 시작하는 서비스

컨테이너마다 지금 도는 커밋과 새 커밋을 비교해, 그 서비스가 쓰는 파일이 바뀌었을 때만 다시 시작한다. 규칙은 [changed_services.py](../deploy/changed_services.py)에 있다.

| 바뀐 파일 | 다시 시작 |
|---|---|
| `main/OHPS_helper_ctx.py`, `main/admin.py`, `main/msgformat/` 등 봇 코드 | `ohps-bot` |
| `main/api/` (`discord.py`는 `ohps-status`도) | `ohps-api`, `ohps-checker` |
| `main/web/`, `main/db/json/charts.json` | `ohps-web` |
| `main/status/` | `ohps-status` |
| `main/checker/` | `ohps-checker` |
| `main/config.py`, 나머지 `main/db/`, `requirements.txt`, `Dockerfile`, `docker-compose.yml`, 목록에 없는 새 파일 | 전부 |
| 문서, 테스트, 워크플로우 | 없음 |

멈춰 있거나 어느 커밋인지 알 수 없는 컨테이너도 다시 시작한다. Actions에서 Run workflow로 직접 실행하면 모든 서비스를 모두 새 이미지와 `.env`에 맞춘다.

## 처음 한 번만 할 일

### 1. 서버에 `.env` 만들기
배포에 쓸 계정으로 접속해서 `~/sublumen/ohps/.env`를 만들고 [.env.example](../.env.example)의 항목을 채운다.

```sh
mkdir -p ~/sublumen/ohps && nano ~/sublumen/ohps/.env
chmod 600 ~/sublumen/ohps/.env
```

웹사이트의 디스코드 로그인에는 [디스코드 개발자 포털](https://discord.com/developers/applications)에서 봇 애플리케이션의 OAuth2 메뉴를 쓴다. Redirects에 `https://ohps.sublumen.xyz/api/auth/callback`을 추가하고, Client ID와 Client Secret을 `.env`에 넣는다. Client Secret을 바꾸면 로그인한 유저는 모두 다시 로그인해야 한다.

`ADMIN_ROLE`에는 관리자 페이지에 들어갈 수 있는 디스코드 역할의 ID를 넣는다. 비워 두면 아무도 들어갈 수 없다.

이 계정은 `sudo` 없이 `docker ps`가 실행되어야 한다.

### 2. 배포용 SSH 키 만들기
```sh
ssh-keygen -t ed25519 -f ohps_deploy -N "" -C ohps-deploy
```
`ohps_deploy.pub`의 내용을 서버의 `~/.ssh/authorized_keys`에 한 줄 추가한다.

### 3. GitHub 시크릿 등록
저장소의 Settings > Secrets and variables > Actions에 등록한다.

| 이름 | 값 |
|---|---|
| `SERVER_HOST` | 서버 주소 |
| `SERVER_USER` | SSH 계정 |
| `SERVER_SSH_KEY` | `ohps_deploy` 파일의 전체 내용 |
| `SERVER_KNOWN_HOSTS` | `ssh-keyscan -p 포트 서버주소`의 출력 |
| `SERVER_PORT` | SSH 포트 (22번이면 생략) |

등록한 뒤에는 만든 키 파일을 PC에서 지워도 된다.

### 4. 실행
Actions > Deploy > Run workflow를 누르거나 `main`에 병합한다. 같은 토큰으로 두 곳에서 실행하면 명령어에 중복으로 응답하므로 PC에서 돌리던 봇은 끈다.

### 5. 도메인 연결
서버의 `~/sublumen/proxy/`에서 한다. 4번까지 끝나 컨테이너가 떠 있어야 한다.

1. DNS에 `ohps.sublumen.xyz` A 레코드를 추가한다. IP는 `sublumen.xyz`와 같다.
2. 인증서를 받는다.
   ```sh
   cd ~/sublumen/proxy
   docker compose run --rm --entrypoint certbot certbot \
     certonly --webroot -w /var/www/certbot -d ohps.sublumen.xyz
   ```
3. 이 저장소의 [ohps.sublumen.xyz.conf](../deploy/nginx/ohps.sublumen.xyz.conf)를 `nginx/conf.d/`에 넣는다. 폴더가 root 소유라 `sudo`가 필요하다.
4. 검사하고 반영한다.
   ```sh
   docker compose exec nginx nginx -t && docker compose exec nginx nginx -s reload
   ```

## 운영

모두 서버의 `~/sublumen/ohps`에서 실행한다.

| 할 일 | 명령어 |
|---|---|
| 관리자 도구 | `docker compose exec ohps-bot python -m main.admin` |
| 로그 보기 | `docker compose logs -f --tail 100 ohps-bot` |
| API, 웹사이트 로그 | `docker compose logs -f --tail 100 ohps-api ohps-web` |
| 상태 확인 로그 | `docker compose logs -f --tail 100 ohps-status` |
| 영상 비교 로그 | `docker compose logs -f --tail 100 ohps-checker` |
| `.env` 수정 후 적용 | `docker compose up -d` |
| 백업 | `docker compose exec ohps-bot python -c "import sqlite3; sqlite3.connect('/data/ohps.db').backup(sqlite3.connect('/data/backup.db'))"` 후 `docker compose cp ohps-bot:/data/backup.db .` |

### 웹 관리자 페이지

`https://ohps.sublumen.xyz/admin`에 디스코드로 로그인해서 쓴다. 유저의 경험치, 타법, 티어를 고치고, 레벨 클리어, 올클리어, 챌린지 클리어, 합작 파트를 추가하거나 삭제한다. 바꾼 내용은 `admin_log` 테이블에 남고 첫 화면에 최근 30개가 나온다.

- `ADMIN_ROLE` 역할이 있는 사람만 들어갈 수 있다. 요청할 때마다 확인하므로 역할을 빼면 바로 막힌다.
- 클리어를 추가하면 경험치가 오르고 디스코드에 알림이 올라간다. 삭제하면 경험치만 되돌리고, 이미 올라간 알림은 남는다.
- 티어의 챌린지 레벨을 모두 깨면 티어와 디스코드 역할이 함께 바뀐다. 봇의 역할이 티어 역할보다 위에 있고 역할 관리 권한이 있어야 한다.
- 합작 파트를 추가하면 레벨 클리어도 함께 들어간다. 한 행이 모두 차면 `/admin/collab`에서 진행도를 리셋한다.
- `/admin/quests`에서 퀘스트와 레벨을 고치고, 이벤트 퀘스트의 내용을 바꾸거나 열고 닫는다. 새 이벤트는 지금 이벤트의 내용을 바꿔서 만든다.
- 점검은 첫 화면에서 켜고 끈다.
- 유저 삭제는 터미널의 관리자 도구로 한다.

### 봇 프로필 이미지

이미지는 자주 바꾸지 않고, 유저가 알아야 하고 오래 이어지는 상태만 나타낸다. 위에 있는 상태가 먼저다.

| 상태 | 이미지 | 바뀌는 때 |
|---|---|---|
| 정식으로 열기 전, 예고한 점검 | `</>` | 관리자 페이지 첫 화면이나 관리자 도구의 `7. status`에서 직접 켜고 끈다. 처음에는 켜져 있다 |
| 장애 | 주황색 `*;` | 봇, 웹사이트, API, DB 중 하나라도 10분 동안 멈추면. 10분 동안 정상이면 돌아온다 |
| 만우절 | `&\|^` | 4월 1일 하루 (한국 시간) |
| 정상 | `>_` | 그 밖의 모든 때 |

점검이 켜져 있으면 봇의 상태 메시지에 "under development"가 나온다. 서버 전체나 인터넷이 끊기면 `ohps-status`도 멈추므로 이미지가 바뀌지 않는다. 이미지 파일은 `main/status/images/`에 있고, 바꿔서 배포하면 새 이미지로 다시 올린다.

## 데이터

DB, 알림 대기열(`task_queue.json`), 이벤트 퀘스트 정보(`event_quest_info.json`), 점검 여부(`maintenance.json`)는 `ohps-helper-data` 볼륨(`/data`)에 있고 재시작하거나 새로 배포해도 남는다. `docker compose down -v`는 이 볼륨까지 지우므로 쓰지 않는다.

유저가 파일로 낸 영상도 같은 볼륨의 `/data/videos/`에 있다. 한 편에 200MB까지 받고, 검토가 끝나고 7일이 지나면 ohps-api가 지운다. 디스크에 남은 공간이 3GB보다 적어지면 파일을 받지 않는다. 값은 `main/api/uploads.py` 맨 위에서 바꾼다. 남은 공간은 `docker compose exec ohps-api df -h /data`로 본다.

`main/db/json/`의 퀘스트와 레벨은 DB가 비어 있을 때 한 번만 들어간다. 그 뒤에는 파일을 고쳐도 반영되지 않으므로 관리자 페이지에서 수정한다.

PC에서 실행할 때는 저장소의 `data/` 폴더를 쓴다(`OHPS_DATA_DIR`로 변경 가능). 웹사이트는 터미널 두 개에서 API와 함께 실행하고 http://127.0.0.1:8000 을 연다.

```sh
python -m uvicorn main.api.app:app --port 8001
python -m uvicorn main.web.app:app --port 8000
```
