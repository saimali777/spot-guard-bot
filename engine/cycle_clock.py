from datetime import datetime, timezone
from zoneinfo import ZoneInfo


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def compute_cycle_key(ts: datetime, tz_name: str = "UTC") -> str:
    aware = ts.astimezone(timezone.utc) if ts.tzinfo is None else ts
    local_dt = aware.astimezone(ZoneInfo(tz_name))
    return local_dt.strftime("%Y-%m")


def data_age_ms(server_ts: datetime, tick_ts: datetime) -> int:
    delta = server_ts - tick_ts
    return max(0, int(delta.total_seconds() * 1000))
