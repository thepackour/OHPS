"""관리자 API. 관리자 역할이 있는 디스코드 유저만 쓰고, 웹사이트의 /admin이 부른다."""
import os
import time
import urllib.parse

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import FileResponse, RedirectResponse

from main.api import catalog, discord, records, session, submissions
from main.api.register import MAX_LENGTH, clean_details, read_form


def require_admin(request: Request):
    """로그인한 관리자. 역할을 빼면 바로 막히도록 요청할 때마다 디스코드에서 확인한다"""
    user = session.read(request, 'user')
    if not user: status = 401
    else:
        try:
            role = os.getenv('ADMIN_ROLE')  # 비어 있으면 아무도 들어올 수 없다
            if role and role in discord.get_roles(user['id']): return user
            status = 403
        except discord.NotMember: status = 403
        except OSError as e:
            print(f'관리자 역할을 확인하지 못함: {e}')
            status = 503
    if request.method == 'GET': raise HTTPException(status)
    # 폼을 보낸 브라우저에는 JSON 대신 관리자 화면에서 이유를 보여준다
    raise HTTPException(303, headers={'Location': '/admin'})


_seen = {}


def require_viewer(request: Request):
    """영상을 재생하면 조각마다 요청이 오므로, 한 번 확인한 관리자는 1분 동안 디스코드에 다시 묻지 않는다"""
    user = session.read(request, 'user')
    if user and time.monotonic() - _seen.get(user['id'], float('-inf')) < 60: return user
    user = require_admin(request)
    _seen[user['id']] = time.monotonic()
    return user


router = APIRouter(prefix='/api/admin')


def back(user_id, result):
    return RedirectResponse(f"/admin/users/{urllib.parse.quote(user_id, safe='')}?result={result}", status_code=303)


def number(text):
    """폼에서 받은 0 이상의 정수. 아니면 None"""
    return int(text) if text and len(text) <= 12 and text.isascii() and text.isdigit() else None


@router.get('')
def home(q: str = '', admin: dict = Depends(require_admin)):
    return {'users': records.search_users(q.strip()), 'log': records.get_log(), 'pending': submissions.count_pending(),
            'maintenance': catalog.is_maintenance()}


@router.get('/users/{user_id}')
def user(user_id: str, admin: dict = Depends(require_admin)):
    found = records.get_user(user_id)
    if not found: raise HTTPException(404)
    return found


@router.post('/users/{user_id}')
def edit_user(user_id: str, form: dict = Depends(read_form), admin: dict = Depends(require_admin)):
    exp, exp_before = number(form.get('exp')), number(form.get('exp_before'))
    details = clean_details(form)
    if exp is None or exp_before is None or any(len(details[key] or '') > size for key, size in MAX_LENGTH.items()):
        return back(user_id, 'wrong')
    return back(user_id, records.edit_user(admin, user_id, exp, exp_before, details))


@router.post('/users/{user_id}/level-clears')
def add_level_clear(user_id: str, form: dict = Depends(read_form), admin: dict = Depends(require_admin)):
    level_id, created_at = number(form.get('level_id')), records.parse_time(form.get('created_at', ''))
    exp = number(form['exp']) if 'exp' in form else None  # 이벤트 퀘스트만 보낸다
    if level_id is None or not created_at or 'exp' in form and exp is None: return back(user_id, 'wrong')
    return back(user_id, records.add_level_clear(admin, user_id, level_id, created_at, exp))


@router.post('/users/{user_id}/quest-clears')
def add_quest_clear(user_id: str, form: dict = Depends(read_form), admin: dict = Depends(require_admin)):
    quest_id, created_at = number(form.get('quest_id')), records.parse_time(form.get('created_at', ''))
    if quest_id is None or not created_at: return back(user_id, 'wrong')
    return back(user_id, records.add_quest_clear(admin, user_id, quest_id, created_at))


@router.post('/users/{user_id}/level-clears/{clear_id}/delete')
def delete_level_clear(user_id: str, clear_id: int, form: dict = Depends(read_form), admin: dict = Depends(require_admin)):
    return back(user_id, records.delete_level_clear(admin, user_id, clear_id))


@router.post('/users/{user_id}/quest-clears/{clear_id}/delete')
def delete_quest_clear(user_id: str, clear_id: int, form: dict = Depends(read_form), admin: dict = Depends(require_admin)):
    return back(user_id, records.delete_quest_clear(admin, user_id, clear_id))


def sync_role(user_id, tier, result):
    """디스코드 티어 역할을 맞춘다. 기록은 이미 저장했으므로, 실패하면 따로 알린다"""
    try: discord.set_tier(user_id, tier)
    except (OSError, discord.NotMember) as e:
        print(f'티어 역할을 바꾸지 못함: {e!r}')
        return back(user_id, 'role-error')
    return back(user_id, result)


@router.post('/users/{user_id}/tier')
def set_tier(user_id: str, form: dict = Depends(read_form), admin: dict = Depends(require_admin)):
    tier = number(form.get('tier'))
    if tier not in (1, 2, 3, 4): return back(user_id, 'wrong')
    result = records.set_tier(admin, user_id, tier)
    return sync_role(user_id, tier, result) if result == 'tier' else back(user_id, result)


@router.post('/users/{user_id}/challenge-clears')
def add_challenge_clear(user_id: str, form: dict = Depends(read_form), admin: dict = Depends(require_admin)):
    created_at = records.parse_time(form.get('created_at', ''))
    if not created_at: return back(user_id, 'wrong')
    result, tier = records.add_challenge_clear(admin, user_id, form.get('level', ''), created_at)
    return sync_role(user_id, tier, result) if tier else back(user_id, result)


@router.post('/users/{user_id}/challenge-clears/{clear_id}/delete')
def delete_challenge_clear(user_id: str, clear_id: int, form: dict = Depends(read_form), admin: dict = Depends(require_admin)):
    result, tier = records.delete_challenge_clear(admin, user_id, clear_id)
    return sync_role(user_id, tier, result) if tier else back(user_id, result)


@router.post('/users/{user_id}/parts')
def add_part(user_id: str, form: dict = Depends(read_form), admin: dict = Depends(require_admin)):
    quest_id, _, part = form.get('part', '').partition(':')
    video, created_at = form.get('video', '').strip(), records.parse_time(form.get('created_at', ''))
    if number(quest_id) is None or not created_at or len(video) > 255 or not video.startswith(('https://', 'http://')):
        return back(user_id, 'wrong')
    return back(user_id, records.add_part(admin, user_id, int(quest_id), part, video, created_at))


def back_to_collab(result):
    return RedirectResponse(f'/admin/collab?result={result}', status_code=303)


@router.get('/collab')
def collab(admin: dict = Depends(require_admin)):
    return records.get_collab()


@router.post('/collab/{progress_id}/delete')
def delete_part(progress_id: int, form: dict = Depends(read_form), admin: dict = Depends(require_admin)):
    return back_to_collab(records.delete_part(admin, progress_id))


@router.post('/collab/reset')
def reset_row(form: dict = Depends(read_form), admin: dict = Depends(require_admin)):
    quest_id = number(form.get('quest_id'))
    return back_to_collab('wrong' if quest_id is None else records.reset_row(admin, quest_id, form.get('row', '')))


def back_to_submissions(result):
    return RedirectResponse(f'/admin/submissions?result={result}', status_code=303)


@router.get('/submissions')
def get_submissions(admin: dict = Depends(require_admin)):
    return submissions.get_all()


@router.get('/submissions/{submission_id}/file')
def get_submission_file(submission_id: int, admin: dict = Depends(require_viewer)):
    found = submissions.get_file(submission_id)
    if not found: raise HTTPException(404)
    # nginx가 영상을 임시 파일로 쌓아 두지 않게 한다
    return FileResponse(found[0], media_type=found[1], headers={
        'X-Accel-Buffering': 'no', 'X-Content-Type-Options': 'nosniff', 'Cache-Control': 'private, no-store'})


@router.post('/submissions/{submission_id}/approve')
def approve(submission_id: int, form: dict = Depends(read_form), admin: dict = Depends(require_admin)):
    exp = number(form['exp']) if 'exp' in form else None  # 이벤트 퀘스트만 보낸다
    if 'exp' in form and exp is None: return back_to_submissions('wrong')
    try: play = submissions.clean_range(form.get('start', '').strip(), form.get('end', '').strip())
    except ValueError: return back_to_submissions('wrong-range')
    result, user_id, tier = submissions.approve(admin, submission_id, exp, play)
    if tier:
        try: discord.set_tier(user_id, tier)
        except (OSError, discord.NotMember) as e:
            print(f'티어 역할을 바꾸지 못함: {e!r}')
            return back(user_id, 'role-error')  # 유저 화면에서 다시 시도할 수 있다
    return back_to_submissions(result)


@router.post('/submissions/{submission_id}/reject')
def reject(submission_id: int, form: dict = Depends(read_form), admin: dict = Depends(require_admin)):
    reason, note = form.get('reason'), form.get('note', '').strip()
    if reason not in submissions.REASONS or reason == 'other' and not note or len(note) > 255: return back_to_submissions('wrong')
    return back_to_submissions(submissions.reject(admin, submission_id, reason, note or None))


@router.post('/maintenance')
def set_maintenance(form: dict = Depends(read_form), admin: dict = Depends(require_admin)):
    if form.get('on') in ('0', '1'): catalog.set_maintenance(admin, form['on'] == '1')
    return RedirectResponse('/admin', status_code=303)


def back_to_quest(quest_id, result):
    return RedirectResponse(f"/admin/quests{f'/{quest_id}' if quest_id else ''}?result={result}", status_code=303)


def clean_text(form, key, required=True, size=255):
    """폼의 글자 칸. 비었거나 너무 길면 ValueError"""
    text = form.get(key, '').replace('\r\n', '\n').strip()
    if required and not text or len(text) > size: raise ValueError(key)
    return text


def clean_number(form, key, low=0, high=30000):
    value = number(form.get(key))
    if value is None or not low <= value <= high: raise ValueError(key)
    return value


def clean_level(form):
    url = clean_text(form, 'url', required=False)
    if url and not url.startswith(('https://', 'http://')): raise ValueError('url')
    return {'artist': clean_text(form, 'artist', required=False), 'song': clean_text(form, 'song'),
            'creator': clean_text(form, 'creator', required=False), 'exp': clean_number(form, 'level_exp'), 'url': url or None}


def clean_quest(form):
    return {'name': clean_text(form, 'name'), 'stars': clean_number(form, 'stars', 1, 5),
            'exp': clean_number(form, 'exp'), 'req': clean_number(form, 'req', 1, 3)}


@router.get('/quests')
def quests(admin: dict = Depends(require_admin)):
    return catalog.get_quests()


@router.get('/quests/{quest_id}')
def quest(quest_id: int, admin: dict = Depends(require_admin)):
    found = catalog.get_quest(quest_id)
    if not found: raise HTTPException(404)
    return found


@router.post('/quests')
def add_quest(form: dict = Depends(read_form), admin: dict = Depends(require_admin)):
    try: quest, level = clean_quest(form), clean_level(form)
    except ValueError: return back_to_quest(None, 'wrong')
    result, quest_id = catalog.add_quest(admin, quest, level)
    return back_to_quest(quest_id, result)


@router.post('/event')
def set_event_open(form: dict = Depends(read_form), admin: dict = Depends(require_admin)):
    return back_to_quest(None, catalog.set_event_open(admin, form['open'] == '1') if form.get('open') in ('0', '1') else 'wrong')


@router.post('/quests/{quest_id}')
def edit_quest(quest_id: int, form: dict = Depends(read_form), admin: dict = Depends(require_admin)):
    found = catalog.get_quest(quest_id)
    if not found: return back_to_quest(None, 'wrong')
    try:
        event = {}
        if found['event']:
            # 봇은 임베드 한 칸에 두 언어를 함께 넣으므로 합쳐서 1024자를 넘지 않게 한다
            event = {key: clean_text(form, key, size=size) for key, size in (
                ('period', 100), ('req_kor', 255), ('req_eng', 255), ('desc_kor', 500), ('desc_eng', 500))}
            if '~' not in event['period']: raise ValueError('period')  # 봇이 끝나는 날을 ~ 뒤에서 읽는다
            exp = clean_text(form, 'exp', size=20)
            changes = {'name': clean_text(form, 'name'), 'stars': clean_number(form, 'stars', 1, 5),
                       'exp': exp if number(exp) is None else number(exp)}
        else:
            # 합작 퀘스트는 조건이 정해져 있다
            changes = clean_quest(form if found['quest']['type'] == 0 else {**form, 'req': '1'})
            if found['quest']['type'] != 0: del changes['req']
    except ValueError: return back_to_quest(quest_id, 'wrong')
    return back_to_quest(quest_id, catalog.edit_quest(admin, quest_id, changes, event))


@router.post('/quests/{quest_id}/delete')
def delete_quest(quest_id: int, form: dict = Depends(read_form), admin: dict = Depends(require_admin)):
    result = catalog.delete_quest(admin, quest_id)
    return back_to_quest(None if result == 'deleted' else quest_id, result)


@router.post('/quests/{quest_id}/levels')
def add_level(quest_id: int, form: dict = Depends(read_form), admin: dict = Depends(require_admin)):
    try: level = clean_level(form)
    except ValueError: return back_to_quest(quest_id, 'wrong')
    return back_to_quest(quest_id, catalog.add_level(admin, quest_id, level))


@router.post('/quests/{quest_id}/levels/{level_id}')
def edit_level(quest_id: int, level_id: int, form: dict = Depends(read_form), admin: dict = Depends(require_admin)):
    try: level = clean_level(form)
    except ValueError: return back_to_quest(quest_id, 'wrong')
    return back_to_quest(quest_id, catalog.edit_level(admin, quest_id, level_id, level))


@router.post('/quests/{quest_id}/levels/{level_id}/delete')
def delete_level(quest_id: int, level_id: int, form: dict = Depends(read_form), admin: dict = Depends(require_admin)):
    return back_to_quest(quest_id, catalog.delete_level(admin, quest_id, level_id))
