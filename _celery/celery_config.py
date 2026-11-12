from celery import Celery
from celery.schedules import crontab
from celery.signals import worker_ready

from app.core.config import settings

# Redis is both the broker (task queue) and the result store.
celery = Celery("rizq", broker=settings.REDIS_URL, backend=settings.REDIS_URL)

celery.conf.update(
    task_serializer="json",
    result_serializer="json",
    accept_content=["json"],
    timezone="UTC",
    enable_utc=True,
    broker_connection_retry_on_startup=True,
    result_expires=3600,
    task_ignore_result=True,
    worker_prefetch_multiplier=1,
)

# --- Beat schedule (all times UTC) ---
celery.conf.beat_schedule = {
    # Gold / silver / FX prices for nisab, once a day.
    "fetch_nisab_rates": {"task": "_celery.tasks.fetch_nisab_rates", "schedule": crontab(minute=5, hour=5)},
    # Advance every hawl, create due zakat records, send alerts.
    "check_zakat_due": {"task": "_celery.tasks.check_zakat_due", "schedule": crontab(minute=30, hour=2)},
    # 2nd of the month: covers every timezone having finished the previous month.
    "generate_monthly_reports": {
        "task": "_celery.tasks.generate_monthly_reports",
        "schedule": crontab(minute=0, hour=1, day_of_month=2),
    },
    # Every minute: send daily push reminders whose local time matches.
    "daily_expense_reminder": {"task": "_celery.tasks.daily_expense_reminder", "schedule": crontab()},
    # Hourly: remove expired demo accounts.
    "purge_demo_users": {"task": "_celery.tasks.purge_demo_users", "schedule": crontab(minute=17)},
}


@worker_ready.connect
def _warm_rates(**_):
    """Fetch prices as soon as the worker boots so nisab is live after a deploy."""
    from . import tasks

    tasks.fetch_nisab_rates.delay()


from . import tasks  # noqa: E402, F401 - registers tasks
