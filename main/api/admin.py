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
