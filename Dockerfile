# 3.14부터는 QuestDataConstructor의 SQL 파라미터 전달 방식이 오류가 되므로 3.13을 유지
FROM python:3.13-slim

LABEL org.opencontainers.image.source=https://github.com/thepackour/OHPS-helper

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    TZ=Asia/Seoul \
    OHPS_DATA_DIR=/data

WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY main ./main

RUN useradd --no-create-home bot && mkdir /data && chown bot:bot /data
USER bot
VOLUME /data

# Ctrl+C와 같은 신호로 봇을 정상 종료
STOPSIGNAL SIGINT
CMD ["python", "-m", "main.OHPS_helper_ctx"]
