import sqlite3
import threading
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from main.api import admin, data, register, submissions, uploads


@asynccontextmanager
async def lifespan(app):
    threading.Thread(target=uploads.clean_every_hour, daemon=True).start()
    yield


app = FastAPI(title='OHPS API', lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
app.include_router(register.router)
app.include_router(submissions.router)
app.include_router(uploads.router)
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
