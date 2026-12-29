import sqlite3

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from main.api import admin, data, register, submissions

app = FastAPI(title='OHPS API', docs_url=None, redoc_url=None, openapi_url=None)
app.include_router(register.router)
app.include_router(submissions.router)
app.include_router(admin.router)

app.get('/api/quests')(data.get_quests)
app.get('/api/collab')(data.get_collab_quests)
app.get('/api/event')(data.get_event)
app.get('/api/challenges')(data.get_challenges)


@app.get('/api/health')
def health():
    return {'status': 'ok'}


@app.exception_handler(sqlite3.OperationalError)
def database_unavailable(request: Request, exc):
    # 봇이 DB를 만들기 전이거나 DB를 잠시 읽지 못할 때
    return JSONResponse({'detail': 'database unavailable'}, status_code=503)
