import os
import sqlite3

from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from main.web import data

WEB_DIR = os.path.dirname(os.path.abspath(__file__))

LINKS = {
    'discord': 'https://discord.com/invite/FNrUB82EYJ',
    'quest_form': 'https://forms.gle/xKaB8prHGxnjTVFf6',
    'tier_form': 'https://forms.gle/B1twVnyvKMU24z5c9',
}

app = FastAPI(title='OHPS', docs_url=None, redoc_url=None, openapi_url=None)
app.mount('/static', StaticFiles(directory=os.path.join(WEB_DIR, 'static')), name='static')
templates = Jinja2Templates(directory=os.path.join(WEB_DIR, 'templates'))


def page(path, template, get_context=dict):
    """한국어는 path, 영어는 /en + path에 같은 템플릿으로 보여준다."""
    def render(request: Request, lang: str):
        return templates.TemplateResponse(request, template, {
            'lang': lang,
            't': lambda ko, en: ko if lang == 'ko' else en,
            'path': path,
            'base': '' if lang == 'ko' else '/en',
            'links': LINKS,
            **get_context(),
        })

    def korean(request: Request): return render(request, 'ko')
    def english(request: Request): return render(request, 'en')

    app.get(path, response_class=HTMLResponse)(korean)
    app.get('/en' + path, response_class=HTMLResponse)(english)


page('/', 'home.html')
page('/quests', 'quests.html', lambda: {'quests': data.get_quests(), 'event': data.get_event()})
page('/collab', 'collab.html', lambda: {'quests': data.get_collab_quests()})
page('/levels', 'levels.html', lambda: {'table': [(n, data.min_exp(n)) for n in range(1, 31)]})
page('/tiers', 'tiers.html', lambda: {'challenges': data.get_challenges()})


@app.get('/health')
def health():
    return {'status': 'ok'}


@app.exception_handler(sqlite3.OperationalError)
def database_unavailable(request: Request, exc):
    # 봇이 DB를 만들기 전이거나 DB를 잠시 읽지 못할 때
    return HTMLResponse('<!DOCTYPE html><meta charset="utf-8"><title>OHPS</title>'
                        '<body style="background:#0b0b0b;color:#eee;font-family:sans-serif;padding:2rem">'
                        '지금은 정보를 불러올 수 없어요. 잠시 후 다시 시도해 주세요.<br>'
                        'The data is unavailable right now. Please try again later.', status_code=503)
