import copy
import json
import os
import sqlite3 as sql

from main.config import DB_PATH, EVENT_QUEST_INFO_PATH, write_json

SEED_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'json')


query_list = ('''
CREATE TABLE IF NOT EXISTS quests (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name VARCHAR(255) NOT NULL,
    stars TINYINT NOT NULL,
    type TINYINT DEFAULT 0,
    req TINYINT NOT NULL,
    exp SMALLINT NOT NULL
);''',
'''
CREATE TABLE IF NOT EXISTS levels (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    quest_id BIGINT NOT NULL,
    artist VARCHAR(255),
    song VARCHAR(255) NOT NULL,
    creator VARCHAR(255),
    exp SMALLINT NOT NULL,
    url VARCHAR(255)
);''',
'''
CREATE TABLE IF NOT EXISTS users (
    id VARCHAR(255) PRIMARY KEY,
    last_level_clear INT,
    last_quest_clear INT,
    username VARCHAR(255) NOT NULL,
    exp BIGINT DEFAULT 0,
    tier TINYINT DEFAULT 4,
    main_hand VARCHAR(255),
    number_of_keys VARCHAR(255),
    multi_input_direction VARCHAR(255),
    details VARCHAR(1023),
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    deleted_at TIMESTAMP
);''',
'''
CREATE TABLE IF NOT EXISTS level_clears (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id VARCHAR(255),
    level_id INT,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY(user_id) REFERENCES users(id),
    FOREIGN KEY(level_id) REFERENCES levels(id)
);''',
'''
CREATE TABLE IF NOT EXISTS quest_clears (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id VARCHAR(255),
    quest_id INT,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY(user_id) REFERENCES users(id),
    FOREIGN KEY(quest_id) REFERENCES quests(id)
);''',
'''
CREATE TABLE IF NOT EXISTS collab_quest_progress (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    level_clear_id INT,
    part VARCHAR(255) NOT NULL,
    video VARCHAR(255) NOT NULL,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY(level_clear_id) REFERENCES level_clears(id)
);''',
'''
CREATE TABLE IF NOT EXISTS challenge_submission (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id VARCHAR(255) NOT NULL,
    level VARCHAR(255) NOT NULL,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);''',
'''
CREATE TABLE IF NOT EXISTS admin_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    admin_id VARCHAR(255) NOT NULL,
    admin_name VARCHAR(255) NOT NULL,
    user_id VARCHAR(255) NOT NULL,
    detail TEXT NOT NULL,
    created_at TIMESTAMP NOT NULL
);''',
'''
CREATE TABLE IF NOT EXISTS video_submissions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id VARCHAR(255) NOT NULL,
    level_id INT,
    part VARCHAR(255),
    challenge VARCHAR(255),
    video VARCHAR(255) NOT NULL,
    created_at TIMESTAMP NOT NULL,
    status VARCHAR(255) NOT NULL DEFAULT 'pending',
    reason VARCHAR(255),
    note VARCHAR(255),
    admin_id VARCHAR(255),
    admin_name VARCHAR(255),
    reviewed_at TIMESTAMP
);''',
'''
CREATE TABLE IF NOT EXISTS level_references (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    level_id INT,
    challenge VARCHAR(255),
    submission_id INT NOT NULL,
    start REAL NOT NULL,
    end REAL NOT NULL,
    state VARCHAR(255) NOT NULL DEFAULT 'waiting',
    admin_id VARCHAR(255) NOT NULL,
    admin_name VARCHAR(255) NOT NULL,
    created_at TIMESTAMP NOT NULL
);''',
'''
CREATE TABLE IF NOT EXISTS video_checks (
    submission_id INTEGER PRIMARY KEY,
    reference_id INT NOT NULL,
    result TEXT NOT NULL,
    created_at TIMESTAMP NOT NULL
);''',
'''
CREATE TABLE IF NOT EXISTS hand_checks (
    submission_id INTEGER PRIMARY KEY,
    seen REAL,
    created_at TIMESTAMP NOT NULL
);''',
'''
CREATE TABLE IF NOT EXISTS sync_checks (
    submission_id INTEGER PRIMARY KEY,
    result TEXT NOT NULL,
    created_at TIMESTAMP NOT NULL
);''')


def _load_seed(filename):
    with open(os.path.join(SEED_DIR, filename), 'r', encoding='utf-8') as f:
        return json.load(f)


def _add_quests_data(cur):
    for quest in _load_seed('quests.json'):
        cur.execute('''
        INSERT INTO quests (name, stars, type, req, exp) 
        VALUES (:name, :stars, :type, :req, :exp)
        ''', quest)


def _add_levels_data(cur):
    for level in _load_seed('levels.json'):
        cur.execute('''
        INSERT INTO levels (quest_id, artist, song, creator, exp, url) 
        VALUES (:quest_id, :artist, :song, :creator, :exp, :url)
        ''', level)


def _add_event_quest_data(cur):
    data = _load_seed('event_quest_info.json')
    data['quest']['type'] = 2
    data['quest']['req'] = 0
    cur.execute('''
    INSERT INTO quests (name, stars, type, req, exp) 
    VALUES (:name, :stars, :type, :req, :exp)
    ''', data['quest'])
    data['quest']['quest_id'] = cur.lastrowid

    for level in data['levels'].values():
        entry = copy.deepcopy(level)
        entry['quest_id'] = data['quest']['quest_id']
        cur.execute('''
        INSERT INTO levels (quest_id, artist, song, creator, exp) 
        VALUES (:quest_id, :artist, :song, :creator, :exp)
        ''', entry)
        level['level_id'] = [cur.lastrowid]
    write_json(EVENT_QUEST_INFO_PATH, data)


def _add_level_urls(cur):
    """url 열이 없던 DB에 한 번만 실행된다. 관리자 도구로 고친 값은 덮어쓰지 않는다."""
    cur.execute('PRAGMA table_info(levels)')
    if 'url' in [column[1] for column in cur.fetchall()]:
        return
    cur.execute('ALTER TABLE levels ADD COLUMN url VARCHAR(255)')
    cur.execute("""
    UPDATE levels SET song = 'Mad Piano Party II'
    WHERE song = 'Mad Piano Party' AND creator = 'Nichipe'
    """)
    cur.execute("UPDATE quests SET exp = 320 WHERE name = 'Burning Piano' AND exp = 350")
    for level in _load_seed('levels.json'):
        cur.execute("""
        UPDATE levels SET url = :url
        WHERE quest_id = :quest_id AND artist = :artist AND song = :song AND creator = :creator
        """, level)
    print("init_db: added level urls")


def _add_clear_exp(cur):
    """클리어할 때 받은 경험치. 나중에 레벨의 경험치를 고쳐도, 클리어를 지울 때 받은 만큼만 되돌린다"""
    for table in ('level_clears', 'quest_clears'):
        cur.execute(f'PRAGMA table_info({table})')
        if 'exp' not in [column[1] for column in cur.fetchall()]:
            cur.execute(f'ALTER TABLE {table} ADD COLUMN exp INT')


def _add_video_boxes(cur):
    """유저가 영상 화면에 표시한 키뷰어와 손캠의 위치. 열이 생기기 전에 낸 영상에는 없다"""
    cur.execute('PRAGMA table_info(video_submissions)')
    columns = [column[1] for column in cur.fetchall()]
    for box in ('keyviewer', 'handcam'):
        if box not in columns: cur.execute(f'ALTER TABLE video_submissions ADD COLUMN {box} VARCHAR(255)')


def _add_video_file(cur):
    """영상을 파일로 냈을 때의 파일 이름. 그때 video는 빈 문자열이다"""
    cur.execute('PRAGMA table_info(video_submissions)')
    if 'file' not in [column[1] for column in cur.fetchall()]:
        cur.execute('ALTER TABLE video_submissions ADD COLUMN file VARCHAR(255)')


def init_db():
    """테이블이 없으면 만들고, 퀘스트가 하나도 없을 때만 기본 데이터를 넣는다. 기존 기록은 지우지 않는다."""
    con = sql.connect(DB_PATH)
    try:
        with con: # 도중에 실패하면 전부 롤백
            cur = con.cursor()
            cur.execute('BEGIN IMMEDIATE')
            for query in query_list:
                cur.execute(query)
            _add_level_urls(cur)
            _add_clear_exp(cur)
            _add_video_boxes(cur)
            _add_video_file(cur)
            cur.execute('SELECT EXISTS (SELECT 1 FROM quests)')
            if not cur.fetchone()[0]:
                _add_quests_data(cur)
                _add_levels_data(cur)
                _add_event_quest_data(cur)
                print("init_db: added default data")
    finally:
        con.close()
    print(f"init_db: completed ({DB_PATH})")
