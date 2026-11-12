import os

# Render/Heroku-style platforms inject PORT; fall back to 80 for plain Docker.
bind = f"0.0.0.0:{os.environ.get('PORT', '80')}"
# Keep memory low on free tiers: one async worker handles plenty of I/O-bound traffic.
workers = int(os.environ.get("WEB_CONCURRENCY", "1"))
worker_class = "uvicorn.workers.UvicornWorker"
worker_connections = 1000
max_requests = 10000
max_requests_jitter = 1000
preload_app = False

timeout = 120
graceful_timeout = 30
keepalive = 5

worker_tmp_dir = "/dev/shm"
forwarded_allow_ips = "*"
