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


# video_submissions
웹사이트에서 제출한 영상. 검토한 뒤에도 지우지 않는다. level_id와 challenge 중 하나만 있다.
### id : INT
- PK
### user_id : VARCHAR(255)
### level_id : INT
- 퀘스트 레벨. 티어 승급 영상이면 비어 있다
### part : VARCHAR(255)
- 합작 파트 (collab_quest_progress의 part와 같은 형식)
- nullable
### challenge : VARCHAR(255)
- 챌린지 레벨 (challenge_submission의 level과 같은 형식)
- nullable
### video : VARCHAR(255)
- `https://www.youtube.com/watch?v=영상ID` 형식. 시작 시각이 있으면 `&t=초`가 붙는다
- 파일로 낸 영상이면 빈 문자열
### file : VARCHAR(255)
- 파일로 낸 영상의 이름. 실제 파일은 `/data/videos/`에 있다. 앞의 32자는 내용의 해시라서, 같은 파일을 또 내면 같다
- 검토가 끝나고 7일이 지나면 파일만 지우고 이름은 남긴다. 합작 파트는 진행도를 리셋하거나 파트를 지울 때까지 남긴다
- nullable
### created_at : TIMESTAMP
- 제출한 시각. 승인하면 클리어의 created_at이 된다
### status : VARCHAR(255)
- pending(검토 중), approved(승인), rejected(거절)
### reason : VARCHAR(255)
- 거절한 이유. main/api/submissions.py의 REASONS 중 하나
### note : VARCHAR(255)
- 관리자가 덧붙인 설명
### admin_id, admin_name, reviewed_at
- 검토한 관리자와 시각
### keyviewer, handcam : VARCHAR(255)
- 유저가 영상 화면에 표시한 키뷰어와 손캠의 위치. `왼쪽,위,너비,높이`를 화면 크기의 %로 적는다 (예: `0.5,70.1,30,29.9`)
- 장면을 불러오지 못했거나, 표시하는 기능이 생기기 전에 낸 영상에는 비어 있다
- nullable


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

# level_references
맵(퀘스트 레벨이나 챌린지 레벨)의 기준 영상. 관리자가 파일로 낸 영상을 승인하면서 고른다. level_id와 challenge 중 하나만 있다.
같은 맵에 여러 개면 state가 ready인 것 중 id가 가장 큰 것을 쓴다. 비교할 장면은 `/data/references/id.npy`에 있어서 원본 영상을 지워도 된다
### id : INT
- PK
### level_id : INT
### challenge : VARCHAR(255)
### submission_id : INT
- 기준으로 고른 제출 (video_submissions의 id)
### start, end : REAL
- 영상에서 플레이가 시작하고 끝나는 시각(초)
### state : VARCHAR(255)
- `waiting`(만드는 중), `ready`(사용 가능), `failed`(영상을 읽지 못함)
### admin_id, admin_name : VARCHAR(255)
- 고른 관리자
### created_at : TIMESTAMP

# video_checks
검토 중인 제출을 기준 영상과 비교한 결과. 기준이 바뀌면 다시 비교해 덮어쓴다
### submission_id : INT
- PK
### reference_id : INT
- 비교한 기준 (level_references의 id)
### result : TEXT
- JSON. `cover`(일치하는 비율, 0~1), `gaps`(다른 구간, 제출 영상의 초), `ended`(마지막까지 이어졌는지), `offset`(기준의 시작과 만나는 시각). 영상을 읽지 못했으면 `error`
### created_at : TIMESTAMP

# hand_checks
검토 중인 제출의 손캠에 손이 보이는지 확인한 결과. 파일로 냈고 손캠 위치를 표시한 제출만 있다
### submission_id : INT
- PK
### seen : REAL
- 손이 보인 장면의 비율 (0~1). 영상을 읽지 못했으면 비어 있다
### created_at : TIMESTAMP

# sync_checks
검토 중인 제출의 키뷰어와 손캠이 같이 움직이는지, 싱크가 일정한지 확인한 결과. 파일로 냈고 두 위치를 모두 표시한 제출만 있다
### submission_id : INT
- PK
### result : TEXT
- JSON. `match`(손캠의 움직임으로 키뷰어를 맞힌 정도, 0~1), `moved`(싱크가 다른 구간, 초). 영상을 읽지 못했거나 45초보다 짧으면 `error`
### created_at : TIMESTAMP
