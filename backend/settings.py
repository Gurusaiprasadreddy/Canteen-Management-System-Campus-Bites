"""Environment-driven settings and small shared helpers."""
import logging
import os
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

logger = logging.getLogger(__name__)

# "Today" and "peak hour" must follow campus time, not the server's UTC clock.
APP_TIMEZONE = os.environ.get("APP_TIMEZONE", "Asia/Kolkata")
LOCAL_TZ = ZoneInfo(APP_TIMEZONE)


def env_value(name: str) -> str:
    """Return an env var, treating the README placeholders as "not configured"."""
    value = os.environ.get(name, "").strip()
    return "" if value.lower().startswith("your") else value


def env_flag(name: str) -> bool:
    return os.environ.get(name, "").strip().lower() in ("1", "true", "yes", "on")


def cors_origins() -> list:
    """Origins allowed to call the API from a browser (comma separated CORS_ORIGINS)."""
    raw = [o.strip().rstrip("/") for o in os.environ.get("CORS_ORIGINS", "").split(",")]
    origins = [o for o in raw if o and o != "*"]
    if "*" in raw:
        logger.warning("CORS_ORIGINS='*' is ignored: list your frontend URL(s) instead.")
    return origins or ["http://localhost:3000", "http://127.0.0.1:3000"]


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def local_day_start(days_ago: int = 0) -> datetime:
    """Midnight in campus time, `days_ago` days back."""
    today = datetime.now(LOCAL_TZ).replace(hour=0, minute=0, second=0, microsecond=0)
    return today - timedelta(days=days_ago)


def to_utc_iso(value: datetime) -> str:
    """Dates are stored as UTC ISO strings, so query bounds must use the same format."""
    return value.astimezone(timezone.utc).isoformat()


def parse_stored_date(value) -> datetime:
    """Parse a stored date; older records have no offset and are UTC."""
    if isinstance(value, str):
        value = datetime.fromisoformat(value.replace("Z", "+00:00"))
    return value if value.tzinfo else value.replace(tzinfo=timezone.utc)
