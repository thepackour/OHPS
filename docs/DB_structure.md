# users
### id : VARCHAR(255)
- PK
- 디스코드 사용자 ID (개발자 도구)로 지정
### last_level_clear : INT
- nullable
### last_quest_clear : INT
- nullable
### username : VARCHAR(255)
### exp : BIGINT
- 기본값 0
### tier : TINYINT
- 기본값 4
- enum 등으로 1~4까지 티어 이름 부여
### main_hand : VARCHAR(255)
- 아마 왼손 or 오른손
- nullable
### number_of_keys : VARCHAR(255)
- 아마 숫자
- nullable
### multi_input_direction : VARCHAR(255)
- 아마 왼쪽 or 오른쪽 계단
- nullable
### details : VARCHAR(4096)
- nullable
### created_at : TIMESTAMP
### deleted_at : TIMESTAMP


# quests
### id : SMALLINT
- PK
### name : VARCHAR(255)
### stars : TINYINT
### type : TINYINT
- 0 : 일반 퀘스트
- 1 : 합동 퀘스트
- 2 : 이벤트 퀘스트
### req : TINYINT
- 0 : 합동 or 이벤트 퀘스트인 경우
- 1 : 한손 클리어
- 2 : 한손 완플
- 3 : 한손 3키 클리어
- 더 추가될 예정
### exp : SMALLINT
- 올클리어 보상


# levels
### id : MEDIUMINT
- PK
### quest_id : SMALLINT
- FK _(ref. quests)_
### artist : VARCHAR(255)
### song : VARCHAR(255)
### creator : VARCHAR(255)
### exp : SMALLINT
### url : VARCHAR(255)
- nullable
- 영상 또는 다운로드 링크 (공식 레벨은 없음)


# level_clears
### id : INT
- PK
### user_id : VARCHAR(255)
- FK _(ref. users)_
### level_id : MEDIUMINT
- FK _(ref. levels)
### created_at : TIMESTAMP
### exp : INT
- 클리어할 때 받은 경험치. 예전 기록과 터미널 관리자 도구로 넣은 기록은 비어 있다
- nullable


# quest_clears
### id : INT
- PK
### user_id : VARCHAR(255)
- FK _(ref. users)_
### quest_id : SMALLINT
- FK _(ref. quests)_
### created_at : TIMESTAMP
### exp : INT
- 클리어할 때 받은 경험치. 예전 기록과 터미널 관리자 도구로 넣은 기록은 비어 있다
- nullable


# collab_quest_progress
### id : SMALLINT
- PK
### level_clear_id : INT
- FK
### part : VARCHAR(255)
- 1-A-5 : 1번째 맵 A형 5번째 파트
- 4-B-9 : 4번째 맵 B형 9번째 파트
### video : VARCHAR(255)
### created_at : TIMESTAMP


# challenge_submission
### id : SMALLINT
- PK
### user_id : VARCHAR(255)
### level : VARCHAR(255)
- 1-1 : 알파 티어 1번째 레벨
- 3-4 : 감마 티어 4번째 레벨
### created_at : TIMESTAMP


# admin_log
웹 관리자 페이지에서 바꾼 내용. 터미널 관리자 도구로 바꾼 것은 남지 않는다.
### id : INT
- PK
### admin_id : VARCHAR(255)
- 바꾼 관리자의 디스코드 ID
### admin_name : VARCHAR(255)
### user_id : VARCHAR(255)
- 바뀐 유저의 디스코드 ID. 퀘스트, 이벤트, 점검을 바꾼 기록은 빈 문자열
### detail : TEXT
### created_at : TIMESTAMP