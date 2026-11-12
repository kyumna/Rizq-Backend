from datetime import date, datetime
from zoneinfo import ZoneInfo


def user_today(user) -> date:
    try:
        return datetime.now(ZoneInfo(user.timezone)).date()
    except Exception:
        return datetime.utcnow().date()
