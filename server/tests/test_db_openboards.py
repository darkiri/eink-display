"""Unit tests for the DB OpenBoards API v1 S-Bahn client and parser."""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

import httpx
import pytest

from app.clients.db_openboards import DBOpenBoardsClient, parse_openboards_response
from app.models import DashboardState

BERLIN = ZoneInfo("Europe/Berlin")
FIXTURE_PATH = Path(__file__).resolve().parent / "fixtures" / "db_openboards_sample.json"


def _load_fixture() -> dict:
    return json.loads(FIXTURE_PATH.read_text(encoding="utf-8"))


def test_db_openboards_client_rejects_non_https_url() -> None:
    with pytest.raises(ValueError, match="https://"):
        DBOpenBoardsClient(
            url="http://apis.deutschebahn.com/db-api-marketplace/apis/open-boards/v1/departures",
            client_id="test-client-id",
            api_key="test-api-key",
        )


async def test_fetch_departures_headers_body_filtering_and_edge_cases() -> None:
    fixture = _load_fixture()
    captured: dict = {}

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.method == "POST"
        assert request.url.scheme == "https"
        assert request.headers["DB-Client-Id"] == "my-db-client-id"
        assert request.headers["DB-Api-Key"] == "my-db-api-key"
        assert request.headers["Accept"] == "application/json"
        captured["body"] = json.loads(request.content.decode("utf-8"))
        return httpx.Response(200, json=fixture)

    client = DBOpenBoardsClient(
        url="https://apis.deutschebahn.com/db-api-marketplace/apis/open-boards/v1/departures",
        client_id="my-db-client-id",
        api_key="my-db-api-key",
        eva_number="8004249",
        tz_name="Europe/Berlin",
        transport=httpx.MockTransport(handler),
    )

    now = datetime(2026, 12, 25, 13, 15, tzinfo=BERLIN)
    try:
        board = await client.fetch_departures(now)
    finally:
        await client.aclose()

    # Request payload matches OpenBoards API v1 spec
    body = captured["body"]
    assert body["stopPlaceOrStation"] == {"evaNumbers": ["8004249"]}
    assert body["transportTypes"] == ["CITY_TRAIN"]
    assert body["noCancellations"] is False
    assert body["sortBy"] == "TIME_SCHEDULE"
    assert body["languages"] == ["deu"]
    assert body["timeWindow"]["timeStart"] == "2026-12-25T12:15:00Z"
    assert body["timeWindow"]["timeEnd"] == "2026-12-25T16:15:00Z"

    # Filtered strictly to next 3 upcoming eastbound S8 trains:
    # - Herrsching train excluded (even though platform == "2")
    # - Already-departed 13:05 train excluded
    # - RE 72 excluded
    # - 14:23 train trimmed because max_departures == 3
    assert board.is_betriebsruhe is False
    assert board.next_morning is None
    assert board.fetched_at == now
    assert len(board.departures) == 3

    # Train 1: 13:23 +5 min, rerouted to Gleis 1, early termination at München-Pasing
    dep0 = board.departures[0]
    assert dep0.line == "S8"
    assert dep0.delay_minutes == 5
    assert dep0.is_significant_delay is True
    assert dep0.platform == "1"
    assert dep0.platform_changed is True
    assert dep0.is_early_termination is True
    assert dep0.destination == "München-Pasing"
    assert dep0.planned_destination == "Flughafen München"
    assert dep0.cancelled is False

    # Train 2: 13:43 on time, Gleis 2 -> Flughafen München
    dep1 = board.departures[1]
    assert dep1.delay_minutes == 0
    assert dep1.platform == "2"
    assert dep1.platform_changed is False
    assert dep1.is_early_termination is False
    assert dep1.destination == "Flughafen München"

    # Train 3: 14:03 cancelled
    dep2 = board.departures[2]
    assert dep2.cancelled is True
    assert dep2.destination == "München Ost"

    # Deduplicated German disruption text (westbound & English messages excluded)
    assert board.disruption is not None
    assert "Signalstörung" in board.disruption
    assert "Fahrzeugstörung" in board.disruption
    assert "Westbound" not in board.disruption
    assert "Signal failure" not in board.disruption
    assert board.disruption.count("Signalstörung") == 1


def test_parse_openboards_nighttime_betriebsruhe_and_next_morning() -> None:
    now = datetime(2026, 12, 25, 2, 10, tzinfo=BERLIN)
    payload = {
        "departures": [
            {
                "transport": {
                    "category": "S",
                    "line": "S8",
                    "destination": {"name": "Flughafen München"},
                },
                "timeSchedule": "2026-12-25T04:43:00+01:00",
                "platformSchedule": "2",
                "platform": "2",
                "canceled": False,
                "viaStops": [
                    {"name": "Gilching-Argelsried", "canceled": False},
                    {"name": "Flughafen München", "canceled": False},
                ],
            }
        ]
    }
    board = parse_openboards_response(payload, now=now, tz=BERLIN)
    assert board.is_betriebsruhe is True
    assert board.departures == ()
    assert board.next_morning is not None
    assert board.next_morning.scheduled_time == datetime(2026, 12, 25, 4, 43, tzinfo=BERLIN)
    assert board.next_morning.destination == "Flughafen München"


def test_parse_openboards_explicit_planned_destination_early_termination_and_stale_guardrail() -> None:
    now = datetime(2026, 12, 25, 8, 0, tzinfo=BERLIN)
    payload = {
        "departures": [
            {
                "transport": {
                    "category": "S",
                    "line": "S8",
                    "destination": {"name": "Germering-Unterpfaffenhofen"},
                    "destinationSchedule": {"name": "Flughafen München"},
                },
                "timeSchedule": "2026-12-25T08:03:00+01:00",
                "platform": "1",
                "canceled": False,
                "viaStops": [
                    {"name": "Gilching-Argelsried", "canceled": False},
                    {"name": "Germering-Unterpfaffenhofen", "canceled": False},
                ],
            }
        ]
    }
    board = parse_openboards_response(payload, now=now, tz=BERLIN)
    assert len(board.departures) == 1
    dep = board.departures[0]
    assert dep.is_early_termination is True
    assert dep.destination == "Germering-Unterpfaffenhofen"
    assert dep.planned_destination == "Flughafen München"
    # Deviation from regular Gleis 2 flagged even without platformSchedule field
    assert dep.platform == "1"
    assert dep.platform_changed is True

    # Stale guardrail: after >15 min without a fresh poll, DashboardState flags stale
    state = DashboardState(
        rendered_at=now,
        departures=board.departures,
        sbahn_fetched_at=board.fetched_at,
    )
    assert state.is_sbahn_stale(now + timedelta(minutes=14)) is False
    assert state.is_sbahn_stale(now + timedelta(minutes=16)) is True
