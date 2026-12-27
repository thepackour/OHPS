# 서버 배포

`main`에 병합하면 [Deploy 워크플로우](../.github/workflows/deploy.yml)가 이미지를 빌드해 `ghcr.io/thepackour/ohps-helper`에 올리고, SSH로 서버에 접속해 새 이미지로 봇을 다시 실행한다.

봇은 sublumen 서버의 하위 서비스로, `~/sublumen/ohps-helper/` 폴더만 쓴다. 디스코드에 먼저 접속하기만 하고 밖에서 들어오는 요청은 없으므로 서브도메인, 인증서, nginx 설정, `web` 네트워크가 필요 없다.

서버에 필요한 것: SSH 접속(GitHub에서 접근 가능해야 함), Docker, Docker Compose v2.

## 처음 한 번만 할 일

### 1. 서버에 `.env` 만들기
배포에 쓸 계정으로 접속해서 `~/sublumen/ohps-helper/.env`를 만들고 [.env.example](../.env.example)의 항목을 채운다.

```sh
mkdir -p ~/sublumen/ohps-helper && nano ~/sublumen/ohps-helper/.env
chmod 600 ~/sublumen/ohps-helper/.env
```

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

## 운영

모두 서버의 `~/sublumen/ohps-helper`에서 실행한다.

| 할 일 | 명령어 |
|---|---|
| 관리자 도구 | `docker compose exec ohps-helper-bot python -m main.admin` |
| 로그 보기 | `docker compose logs -f --tail 100 ohps-helper-bot` |
| `.env` 수정 후 적용 | `docker compose up -d` |
| 백업 | `docker compose exec ohps-helper-bot python -c "import sqlite3; sqlite3.connect('/data/ohps.db').backup(sqlite3.connect('/data/backup.db'))"` 후 `docker compose cp ohps-helper-bot:/data/backup.db .` |

## 데이터

DB, 알림 대기열(`task_queue.json`), 이벤트 퀘스트 정보(`event_quest_info.json`)는 `ohps-helper-data` 볼륨(`/data`)에 있고 재시작하거나 새로 배포해도 남는다. `docker compose down -v`는 이 볼륨까지 지우므로 쓰지 않는다.

`main/db/json/`의 퀘스트와 레벨은 DB가 비어 있을 때 한 번만 들어간다. 그 뒤에는 파일을 고쳐도 반영되지 않으므로 관리자 도구로 수정한다.

이벤트를 열거나 닫을 때는 볼륨의 파일을 고친다.

```sh
docker compose cp ohps-helper-bot:/data/event_quest_info.json .
nano event_quest_info.json   # "open": true
docker compose cp event_quest_info.json ohps-helper-bot:/data/event_quest_info.json
```

PC에서 실행할 때는 저장소의 `data/` 폴더를 쓴다(`OHPS_DATA_DIR`로 변경 가능).
