import datetime
import hashlib
import os
import urllib.error

from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from main.web import data

WEB_DIR = os.path.dirname(os.path.abspath(__file__))

LINKS = {
    'discord': 'https://discord.com/invite/FNrUB82EYJ',
}

app = FastAPI(title='OHPS', docs_url=None, redoc_url=None, openapi_url=None)
app.mount('/static', StaticFiles(directory=os.path.join(WEB_DIR, 'static')), name='static')
templates = Jinja2Templates(directory=os.path.join(WEB_DIR, 'templates'))

# 파일이 바뀌면 주소도 바뀌게 해서, 브라우저가 저장해 둔 옛 CSS를 쓰지 않게 한다
with open(os.path.join(WEB_DIR, 'static', 'style.css'), 'rb') as f:
    templates.env.globals['css_version'] = hashlib.sha256(f.read()).hexdigest()[:10]


def page(path, template, get_context=lambda request: {}, headers=None):
    """한국어는 path, 영어는 /en + path에 같은 템플릿으로 보여준다."""
    def render(request: Request, lang: str):
        return templates.TemplateResponse(request, template, {
            'lang': lang,
            't': lambda ko, en: ko if lang == 'ko' else en,
            'path': path,
            'base': '' if lang == 'ko' else '/en',
            'links': LINKS,
            'username': data.get_username(request.headers.get('cookie')),
            **get_context(request),
        }, headers=headers)

    def korean(request: Request): return render(request, 'ko')
    def english(request: Request): return render(request, 'en')

    app.get(path, response_class=HTMLResponse)(korean)
    app.get('/en' + path, response_class=HTMLResponse)(english)


def quests_context(request):
    quests = data.get_quests()
    return {'quests': quests, 'track': data.get_track(quests), 'event': data.get_event()}


page('/', 'home.html')
page('/quests', 'quests.html', quests_context)
page('/collab', 'collab.html', lambda request: {'quests': data.get_collab_quests()})
page('/levels', 'levels.html', lambda request: {'table': [(n, data.min_exp(n)) for n in range(1, 31)]})
page('/tiers', 'tiers.html', lambda request: {'challenges': data.get_challenges()})
page('/register', 'register.html', lambda request: {
    'me': data.get_me(request.headers.get('cookie')), 'result': request.query_params.get('result'),
}, {'Cache-Control': 'no-store'})


def submit_context(request):
    quest_id = request.query_params.get('quest', '')
    context = data.get_submit(request.headers.get('cookie'), quest_id)
    # 언어를 바꿔도 고른 퀘스트가 그대로 있게 한다
    return {**context, 'result': request.query_params.get('result'), 'query': f'?quest={quest_id}' if context['quest'] else ''}


page('/submit', 'submit.html', submit_context, {'Cache-Control': 'no-store'})
page('/submit/tier', 'submit_tier.html', lambda request: {
    **data.get_submit_tier(request.headers.get('cookie')), 'result': request.query_params.get('result'),
}, {'Cache-Control': 'no-store'})


def admin_page(path, template, get_context):
    """관리자 화면. 한국어만 있고, 관리자인지는 API가 확인한다"""
    def render(request: Request):
        cookie = request.headers.get('cookie')
        status, context = 200, {}
        try: context = get_context(request, cookie)
        except urllib.error.HTTPError as e:
            with e: status = e.code
            if status == 422: status = 404  # 숫자가 아닌 퀘스트 ID
            if status not in (401, 403, 404): raise
        return templates.TemplateResponse(request, template if status == 200 else 'admin/denied.html', {
            'lang': 'ko', 't': lambda ko, en: ko, 'path': '/admin', 'base': '', 'links': LINKS, 'korean_only': True,
            'username': data.get_username(cookie), 'status': status, 'result': request.query_params.get('result'),
            'now': datetime.datetime.now().strftime('%Y-%m-%dT%H:%M'), **context,
        }, status_code=status, headers={'Cache-Control': 'no-store'})

    app.get(path, response_class=HTMLResponse)(render)


admin_page('/admin', 'admin/home.html', lambda request, cookie:
           data.get_admin_home(request.query_params.get('q', ''), cookie))
admin_page('/admin/submissions', 'admin/submissions.html', lambda request, cookie: data.get_admin_submissions(cookie))
admin_page('/admin/collab', 'admin/collab.html', lambda request, cookie: data.get_admin_collab(cookie))
admin_page('/admin/quests', 'admin/quests.html', lambda request, cookie: data.get_admin_quests(cookie))
admin_page('/admin/quests/{quest_id}', 'admin/quest.html', lambda request, cookie:
           data.get_admin_quest(request.path_params['quest_id'], cookie))
admin_page('/admin/users/{user_id}', 'admin/user.html', lambda request, cookie:
           data.get_admin_user(request.path_params['user_id'], cookie))


@app.get('/health')
def health():
    return {'status': 'ok'}


@app.exception_handler(OSError)  # urllib의 연결 오류와 시간 초과를 모두 포함한다
def api_unavailable(request: Request, exc):
    # API가 꺼져 있거나 API가 DB를 읽지 못할 때
    return HTMLResponse('<!DOCTYPE html><meta charset="utf-8"><title>OHPS</title>'
                        '<body style="background:#000;color:#fff;font:700 32px sans-serif;padding:2rem">OHPS 503',
                        status_code=503)
