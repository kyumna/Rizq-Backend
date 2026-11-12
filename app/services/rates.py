"""Gold / silver / FX rates. Free key-less feeds, cached in Redis, with safe fallbacks
so the app keeps working if a feed is down."""
import logging
from datetime import datetime, timezone

import httpx

from app.core.config import settings
from app.core.redis import cache_get_json, cache_set_json

logger = logging.getLogger(__name__)

OUNCE_GRAMS = 31.1034768
CACHE_KEY = "rizq:rates:v1"
CACHE_TTL = 60 * 60 * 36  # a day-and-a-half; the daily task refreshes it

# Rough per-USD rates used only if the FX feed is unreachable and nothing is cached.
FALLBACK_FX = {"USD": 1.0, "PKR": 280.0, "INR": 84.0, "AED": 3.6725, "SAR": 3.75,
               "GBP": 0.78, "EUR": 0.92, "BDT": 120.0, "MYR": 4.4, "CAD": 1.38}


def fallback_rates() -> dict:
    return {
        "gold_usd_per_gram": settings.FALLBACK_GOLD_USD_PER_GRAM,
        "silver_usd_per_gram": settings.FALLBACK_SILVER_USD_PER_GRAM,
        "fx": FALLBACK_FX,
        "fetched_at": None,
        "source": "fallback",
    }


async def _fetch_json(client: httpx.AsyncClient, url: str) -> dict:
    r = await client.get(url)
    r.raise_for_status()
    return r.json()


async def fetch_live_rates() -> dict:
    """Hit the public feeds. Raises on total failure; partial failure keeps fallbacks."""
    rates = fallback_rates()
    got_any = False
    async with httpx.AsyncClient(timeout=10.0, follow_redirects=True) as client:
        try:
            gold = await _fetch_json(client, settings.GOLD_PRICE_API_URL)
            rates["gold_usd_per_gram"] = float(gold["price"]) / OUNCE_GRAMS
            got_any = True
        except Exception as exc:
            logger.warning("gold price fetch failed: %s", exc)
        try:
            silver = await _fetch_json(client, settings.SILVER_PRICE_API_URL)
            rates["silver_usd_per_gram"] = float(silver["price"]) / OUNCE_GRAMS
            got_any = True
        except Exception as exc:
            logger.warning("silver price fetch failed: %s", exc)
        try:
            fx = await _fetch_json(client, settings.FX_API_URL)
            table = fx.get("rates") or fx.get("conversion_rates")
            if table:
                rates["fx"] = {k: float(v) for k, v in table.items()}
                got_any = True
        except Exception as exc:
            logger.warning("fx fetch failed: %s", exc)
    if not got_any:
        raise RuntimeError("all rate feeds failed")
    rates["fetched_at"] = datetime.now(timezone.utc).isoformat()
    rates["source"] = "live"
    return rates


async def refresh_rates() -> dict:
    rates = await fetch_live_rates()
    await cache_set_json(CACHE_KEY, rates, CACHE_TTL)
    return rates


async def get_rates() -> dict:
    """Cached rates, or fallbacks. Never raises and never blocks on the network."""
    cached = await cache_get_json(CACHE_KEY)
    return cached if cached else fallback_rates()


def to_currency(usd_amount: float, currency: str, rates: dict) -> float:
    fx = rates.get("fx") or FALLBACK_FX
    return usd_amount * float(fx.get(currency.upper(), FALLBACK_FX.get(currency.upper(), 1.0)))


def nisab_value(nisab_standard: str, currency: str, rates: dict) -> float:
    if nisab_standard == "silver":
        usd = settings.SILVER_NISAB_GRAMS * float(rates["silver_usd_per_gram"])
    else:
        usd = settings.GOLD_NISAB_GRAMS * float(rates["gold_usd_per_gram"])
    return round(to_currency(usd, currency, rates), 2)
