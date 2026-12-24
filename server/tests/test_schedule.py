"""Unit tests for the Europe/Berlin DST-safe schedule engine."""

from __future__ import annotations

from datetime import datetime, timezone
from zoneinfo import ZoneInfo

import pytest

from app.schedule import MIN_SLEEP_SECONDS, compute_sleep_seconds, is_sbahn_polling_active

BERLIN = ZoneInfo("Europe/Berlin")


@pytest.mark.parametrize(
    ("local_dt", "expected_seconds"),
    [
        # Weekday morning commute (Mon–Fri 06:00–08:30, 5-minute cadence)
        (datetime(2026, 12, 21, 6, 0, 0, tzinfo=BERLIN), 300),  # Mon -> 06:05
        (datetime(2026, 12, 21, 6, 0, 5, tzinfo=BERLIN), 295),  # Mon -> 06:05
        (datetime(2026, 12, 23, 7, 12, 0, tzinfo=BERLIN), 180),  # Wed -> 07:15
        (datetime(2026, 12, 25, 8, 25, 0, tzinfo=BERLIN), 300),  # Fri -> 08:30
        (datetime(2026, 12, 25, 8, 28, 30, tzinfo=BERLIN), MIN_SLEEP_SECONDS),  # Fri clamp min
        (datetime(2026, 12, 22, 6, 4, 40, tzinfo=BERLIN), 320),  # Tue early wake -> skips 06:05 -> 06:10
        # Weekday 08:30 transition & daytime (30-minute cadence)
        (datetime(2026, 12, 21, 8, 30, 0, tzinfo=BERLIN), 1800),  # Mon -> 09:00
        (datetime(2026, 12, 21, 14, 10, 0, tzinfo=BERLIN), 1200),  # Mon -> 14:30
        (datetime(2026, 12, 21, 9, 29, 30, tzinfo=BERLIN), 1830),  # Mon early wake -> skips 09:30 -> 10:00
        # Weekends (no 5-minute commute window)
        (datetime(2026, 12, 26, 6, 0, 0, tzinfo=BERLIN), 1800),  # Sat -> 06:30
        (datetime(2026, 12, 27, 7, 5, 0, tzinfo=BERLIN), 1500),  # Sun -> 07:30
        # Evening 23:00 boundary clamping
        (datetime(2026, 12, 22, 22, 55, 0, tzinfo=BERLIN), 300),  # Tue -> 23:00
        (datetime(2026, 12, 27, 22, 40, 0, tzinfo=BERLIN), 1200),  # Sun -> 23:00
        (datetime(2026, 12, 24, 22, 58, 30, tzinfo=BERLIN), MIN_SLEEP_SECONDS),  # Thu clamp min
        # Night deep sleep (23:00–06:00 -> 06:00:05)
        (datetime(2026, 12, 23, 23, 0, 0, tzinfo=BERLIN), 25205),  # Wed 23:00 -> Thu 06:00:05
        (datetime(2026, 12, 24, 2, 30, 0, tzinfo=BERLIN), 12605),  # Thu 02:30 -> Thu 06:00:05
        (datetime(2026, 12, 25, 5, 59, 0, tzinfo=BERLIN), MIN_SLEEP_SECONDS),  # Fri 05:59 clamp min
    ],
)
def test_compute_sleep_seconds(local_dt: datetime, expected_seconds: int) -> None:
    assert compute_sleep_seconds(local_dt) == expected_seconds


def test_dst_spring_forward_transition() -> None:
    # 2026-03-28 23:00 CET (+01:00) -> 2026-03-29 06:00:05 CEST (+02:00) = 6h 0m 5s
    now = datetime(2026, 3, 28, 23, 0, 0, tzinfo=BERLIN)
    assert compute_sleep_seconds(now) == 21605


def test_dst_fall_back_transition() -> None:
    # 2026-10-24 23:00 CEST (+02:00) -> 2026-10-25 06:00:05 CET (+01:00) = 8h 0m 5s
    now = datetime(2026, 10, 24, 23, 0, 0, tzinfo=BERLIN)
    assert compute_sleep_seconds(now) == 28805


def test_utc_input_uses_berlin_local_rules() -> None:
    # 2026-12-21 05:00 UTC == Mon 06:00 CET (weekday commute start -> 300 s)
    utc_now = datetime(2026, 12, 21, 5, 0, 0, tzinfo=timezone.utc)
    assert compute_sleep_seconds(utc_now) == 300


def test_naive_datetime_rejected() -> None:
    with pytest.raises(ValueError, match="timezone-aware"):
        compute_sleep_seconds(datetime(2026, 12, 21, 7, 0, 0))
    with pytest.raises(ValueError, match="timezone-aware"):
        is_sbahn_polling_active(datetime(2026, 12, 21, 7, 0, 0))


@pytest.mark.parametrize(
    ("local_dt", "expected"),
    [
        (datetime(2026, 12, 23, 5, 54, 59, tzinfo=BERLIN), False),
        (datetime(2026, 12, 23, 5, 55, 0, tzinfo=BERLIN), True),
        (datetime(2026, 12, 23, 12, 0, 0, tzinfo=BERLIN), True),
        (datetime(2026, 12, 23, 22, 59, 59, tzinfo=BERLIN), True),
        (datetime(2026, 12, 23, 23, 0, 0, tzinfo=BERLIN), False),
        (datetime(2026, 12, 24, 2, 0, 0, tzinfo=BERLIN), False),
    ],
)
def test_is_sbahn_polling_active(local_dt: datetime, expected: bool) -> None:
    assert is_sbahn_polling_active(local_dt) is expected
