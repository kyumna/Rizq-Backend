# Rizq API (backend)

FastAPI service behind the Rizq app: accounts, income and expenses, monthly savings, zakat (nisab, hawl, 2.5%), PDF reports and web push notifications.

Async FastAPI + SQLModel/SQLAlchemy 2 (asyncpg) on Postgres, Celery + Redis for scheduled jobs in Docker (or GitHub Actions + a Postgres table when hosted on Vercel), reportlab for PDFs, pywebpush for notifications.

## What it does

- **Auth**: register, login, logout (token revocation), profile, delete account, rate-limited one-click **demo account** with six months of sample data
- **Expenses and incomes**: full CRUD with month, year and category filters and pagination
- **Savings**: running total (starting balance + income - expenses), monthly summaries, six-month history
- **Zakat**: nisab from live gold or silver prices converted to the user's currency, zakat year (hawl, 354 days) that restarts if wealth drops below nisab, one record per completed year, mark as paid
- **Reports**: monthly PDF with totals, category breakdown, every entry and the zakat position
- **Notifications**: daily "log your spending" reminder at each user's local time, monthly report ready, zakat starting, due and coming up
- Every response uses the envelope `{ "success": bool, "message": str, "data": ... }`

## Endpoints (all under `/api/v1`)

| Area | Endpoints |
|---|---|
| Auth | `POST /auth/register`, `/auth/login`, `/auth/demo`, `/auth/logout`; `GET/PATCH/DELETE /auth/me` |
| Entries | `GET/POST /expenses`, `GET/PATCH/DELETE /expenses/{id}`; same for `/incomes` |
| Summaries | `GET /summaries`, `GET /summaries/{year}/{month}`, `POST /summaries/generate`, `GET /reports/{year}/{month}/pdf` |
| Zakat | `GET /zakat/status`, `/zakat/due`, `/zakat/records`; `POST /zakat/evaluate`, `/zakat/records/{id}/pay` |
| Notifications | `GET /notifications/vapid-key`; `POST/DELETE /notifications/subscribe`; `POST /notifications/test` |
| Dashboard | `GET /dashboard` (everything the home screen needs in one call, cached in Redis when it is configured) |
| Health | `GET /health`, `GET /health/deep` (at the root, not under `/api/v1`) |

Interactive docs at `/docs` when `ENVIRONMENT` is not `production`.

## Run it locally

Needs Python 3.12+ and Docker (for Postgres and Redis).

```bash
docker compose up -d                 # starts Postgres and Redis (docker-compose.yml)

python -m venv .venv
.venv\Scripts\activate               # macOS/Linux: source .venv/bin/activate
pip install -r requirements-dev.txt   # includes the Docker/Celery extras

copy .env.example .env               # macOS/Linux: cp .env.example .env
alembic upgrade head                 # creates the tables
uvicorn app.main:app --reload        # API on http://localhost:8000
```

Optional, for reminders and scheduled jobs (Windows needs `--pool=solo`):

```bash
celery -A _celery.celery_config worker -B --loglevel=info --pool=solo
```

For push notifications locally, run `python scripts/generate_vapid.py` and paste the two keys into `.env`.

## Tests

```bash
docker compose up -d
pytest                               # creates the rizq_test database on first run
```

The suite (40 tests) uses a real Postgres database called `rizq_test` and Redis database 15 (set `TEST_REDIS_URL=` to empty to run it in serverless mode with no Redis), and covers auth, CRUD and ownership, savings maths, zakat rules, PDF output, push (mocked), reminders and the scheduled jobs.

## Configuration

Copy `.env.example` to `.env`. The important ones:

| Variable | Purpose |
|---|---|
| `DATABASE_URL` | full Postgres URL (Supabase or Neon style). If empty, the `POSTGRES_*` variables are used |
| `SECRET_KEY` | signs login tokens. **Required** when `ENVIRONMENT` is not `local` |
| `BACKEND_CORS_ORIGINS` | comma-separated list of website origins allowed to call the API |
| `REDIS_URL` | Redis for cache and Celery (the Docker image sets its own). **Leave empty on Vercel**: shared state then lives in the `kv_store` table |
| `CRON_SECRET` | Enables `POST /api/v1/internal/jobs/{name}` for the GitHub Actions scheduler (Vercel). Leave empty in Docker |
| `SERVERLESS` | Set automatically on Vercel (no connection pool in the app) |
| `VAPID_PRIVATE_KEY`, `VAPID_PUBLIC_KEY`, `VAPID_CLAIMS_EMAIL` | web push |
| `DEMO_ENABLED`, `DEMO_TTL_HOURS` | the one-click demo account |

## Scheduled jobs (Celery beat in Docker, or GitHub Actions on Vercel; all times UTC)

| Job | When | What |
|---|---|---|
| `fetch_nisab_rates` | daily 05:05 and at worker start | gold, silver and FX prices |
| `check_zakat_due` | daily 02:30 | advances every zakat year, creates due records, sends alerts |
| `generate_monthly_reports` | 2nd of month 01:00 | snapshots last month and notifies |
| `daily_expense_reminder` | every minute | pushes to users whose local reminder time just arrived |
| `purge_demo_users` | hourly | removes expired demo accounts |

## Deploying

Two ways to host it, same code:

- **Vercel (free, no card):** `api/index.py` + `vercel.json`, using the lean `requirements.txt`. No Redis or worker: a Postgres table replaces Redis and `.github/workflows/jobs.yml` calls the job endpoints on a timer. Run `alembic upgrade head` yourself after schema changes.
- **Docker (Render, Azure):** the `Dockerfile` runs the API, the Celery worker/scheduler and Redis in one container (`requirements-docker.txt`), and `render.yaml` is a ready-made Blueprint.

Step-by-step instructions (Supabase, Vercel, GitHub Actions, Netlify) are in `DEPLOY.md` in the frontend repo.

## Layout

```
app/api/v1/         routes (auth, transactions, summaries, zakat, notifications, dashboard) and auth dependencies
app/services/       business logic: zakat, savings, rates, reports (PDF), notifications, demo data, jobs
app/models/         SQLModel tables (user, expense, income, monthly_summary, zakat_record)
app/schemas/        request and response schemas
app/core/           config, database, security, Redis, logging (with secret redaction)
_celery/            Celery app, schedule and task wrappers
tests/              pytest suite
```
