"""DST-safe refresh schedule engine for Europe/Berlin."""

from __future__ import annotations

import math
from datetime import datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

DEFAULT_TZ = "Europe/Berlin"
MIN_SLEEP_SECONDS = 180
COMMUTE_INTERVAL_SECONDS = 300
DAYTIME_INTERVAL_SECONDS = 1800
NIGHT_WAKE_TIME = time(6, 0, 5)

_COMMUTE_START = time(6, 0)
_COMMUTE_END = time(8, 30)
_NIGHT_START = time(23, 0)
_SBAHN_POLL_START = time(5, 55)


def _to_local(now: datetime | None, tz_name: str) -> tuple[datetime, ZoneInfo]:
    tz = ZoneInfo(tz_name)
    if now is None:
        return datetime.now(tz), tz
    if now.tzinfo is None or now.utcoffset() is None:
        raise ValueError("now must be timezone-aware")
    return now.astimezone(tz), tz


def _elapsed_utc_seconds(start: datetime, end: datetime) -> int:
    diff = (end.astimezone(timezone.utc) - start.astimezone(timezone.utc)).total_seconds()
    return math.ceil(diff)


def _next_grid_mark(local_now: datetime, interval_minutes: int, tz: ZoneInfo) -> datetime:
    """Return the next wall-clock boundary strictly after ``local_now``."""
    base_hour = datetime.combine(local_now.date(), time(local_now.hour, 0), tzinfo=tz)
    next_slot_minute = (local_now.minute // interval_minutes + 1) * interval_minutes
    return base_hour + timedelta(minutes=next_slot_minute)


def compute_sleep_seconds(now: datetime | None = None, tz_name: str = DEFAULT_TZ) -> int:
    """Compute the ESP32 deep-sleep duration in seconds.

    Schedule (local time in ``tz_name``, DST-safe):
    - Mon–Fri ``06:00–08:30``: every 5 minutes (clamped to ``08:30``).
    - Daytime (Mon–Fri ``08:30–23:00``, Sat–Sun ``06:00–23:00``): every 30 minutes
      (clamped to ``23:00``).
    - Night ``23:00–06:00`` daily: single sleep targeting ``06:00:05`` next morning.

    Always enforces ``MIN_SLEEP_SECONDS`` (180 s) to protect the 3-color EPD.
    """
    local_now, tz = _to_local(now, tz_name)
    local_time = local_now.time()

    # Night deep sleep (23:00–06:00 every day)
    if local_time >= _NIGHT_START or local_time < _COMMUTE_START:
        target_date = local_now.date() + timedelta(days=1) if local_now.hour >= 23 else local_now.date()
        target = datetime.combine(target_date, NIGHT_WAKE_TIME, tzinfo=tz)
        return max(MIN_SLEEP_SECONDS, _elapsed_utc_seconds(local_now, target))

    # Weekday morning commute (Mon–Fri 06:00–08:30)
    if local_now.weekday() < 5 and _COMMUTE_START <= local_time < _COMMUTE_END:
        interval_minutes = COMMUTE_INTERVAL_SECONDS // 60
        window_end = datetime.combine(local_now.date(), _COMMUTE_END, tzinfo=tz)
    else:
        # Daytime (Mon–Fri 08:30–23:00, Sat–Sun 06:00–23:00)
        interval_minutes = DAYTIME_INTERVAL_SECONDS // 60
        window_end = datetime.combine(local_now.date(), _NIGHT_START, tzinfo=tz)

    grid_target = _next_grid_mark(local_now, interval_minutes, tz)
    target = min(grid_target, window_end)
    delta = _elapsed_utc_seconds(local_now, target)

    if delta < MIN_SLEEP_SECONDS and target < window_end:
        target = min(grid_target + timedelta(minutes=interval_minutes), window_end)
        delta = _elapsed_utc_seconds(local_now, target)

    return max(MIN_SLEEP_SECONDS, delta)


def is_sbahn_polling_active(now: datetime | None = None, tz_name: str = DEFAULT_TZ) -> bool:
    """Return True when the backend should poll DB OpenBoards (05:55–23:00 local)."""
    local_now, _ = _to_local(now, tz_name)
    local_time = local_now.time()
    return _SBAHN_POLL_START <= local_time < _NIGHT_START
