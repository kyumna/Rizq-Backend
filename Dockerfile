FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONPATH=/app \
    PIP_NO_CACHE_DIR=1 \
    REDIS_URL=redis://localhost:6379/0

WORKDIR /app

# supervisor runs api + worker + redis in one container (keeps hosting free)
RUN apt-get update \
 && apt-get install -y --no-install-recommends supervisor redis-server \
 && rm -rf /var/lib/apt/lists/*

COPY requirements.txt requirements-docker.txt ./
RUN pip install -r requirements-docker.txt

COPY alembic.ini gunicorn.conf.py supervisord.conf ./
COPY scripts ./scripts
COPY _celery ./_celery
COPY app ./app

RUN chmod +x scripts/start.sh \
 && useradd -u 1000 -m appuser \
 && chown -R appuser:appuser /app
USER appuser

EXPOSE 10000
ENV PORT=10000

CMD ["/bin/sh", "-c", "/app/scripts/start.sh && exec supervisord -c /app/supervisord.conf"]
