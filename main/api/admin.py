"""관리자 API. 관리자 역할이 있는 디스코드 유저만 쓰고, 웹사이트의 /admin이 부른다."""
import os
import urllib.parse

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import RedirectResponse

from main.api import discord, records, session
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


router = APIRouter(prefix='/api/admin')


def back(user_id, result):
    return RedirectResponse(f"/admin/users/{urllib.parse.quote(user_id, safe='')}?result={result}", status_code=303)


def number(text):
    """폼에서 받은 0 이상의 정수. 아니면 None"""
    return int(text) if text and len(text) <= 12 and text.isascii() and text.isdigit() else None


@router.get('')
def home(q: str = '', admin: dict = Depends(require_admin)):
    return {'users': records.search_users(q.strip()), 'log': records.get_log()}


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
    if level_id is None or not created_at: return back(user_id, 'wrong')
    return back(user_id, records.add_level_clear(admin, user_id, level_id, created_at))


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
