import json
import os

from dotenv import load_dotenv

load_dotenv()

ROOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# 실행 중에 바뀌는 파일은 모두 이 폴더에 저장 (배포해도 지워지지 않아야 함)
DATA_DIR = os.getenv("OHPS_DATA_DIR") or os.path.join(ROOT_DIR, "data")
DB_PATH = os.path.join(DATA_DIR, "ohps.db")
TASK_QUEUE_PATH = os.path.join(DATA_DIR, "task_queue.json")
EVENT_QUEST_INFO_PATH = os.path.join(DATA_DIR, "event_quest_info.json")

# 웹사이트 주소. 디스코드 개발자 포털에 등록한 주소와 같아야 로그인할 수 있다
SITE_URL = "https://ohps.sublumen.xyz"

os.makedirs(DATA_DIR, exist_ok=True)


def require_env(*names):
    missing = [name for name in names if not os.getenv(name)]
    if missing:
        raise SystemExit(f"환경 변수가 설정되지 않았습니다: {', '.join(missing)} (.env.example 참고)")


def write_json(path, data):
    # 다른 프로세스가 쓰다 만 파일을 읽지 않도록 임시 파일에 쓴 뒤 교체
    tmp_path = f"{path}.{os.getpid()}.tmp"
    with open(tmp_path, 'w', encoding='utf-8') as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    os.replace(tmp_path, path)


def read_task_queue():
    try:
        with open(TASK_QUEUE_PATH, 'r', encoding='utf-8') as f:
            return json.load(f)
    except FileNotFoundError:
        return []


def write_task_queue(tasks):
    write_json(TASK_QUEUE_PATH, tasks)
