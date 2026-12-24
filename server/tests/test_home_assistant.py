"""Unit tests for the Home Assistant REST client and telemetry webhook."""

from __future__ import annotations

import json
from datetime import date, datetime, timezone
from pathlib import Path

import httpx

from app.clients.home_assistant import HomeAssistantClient, parse_warning_state
from app.config import RadiatorSensorPair
from app.models import DeviceTelemetry
from app.telemetry import forward_telemetry_to_ha

FIXTURE_PATH = Path(__file__).resolve().parent / "fixtures" / "ha_dwd_sample.json"


def _load_fixture() -> dict:
    return json.loads(FIXTURE_PATH.read_text(encoding="utf-8"))


def _radiator_pairs() -> tuple[RadiatorSensorPair, ...]:
    return (
        RadiatorSensorPair(temp="sensor.heizkoerper_1_temp", humidity="sensor.heizkoerper_1_hum"),
        RadiatorSensorPair(temp="sensor.heizkoerper_2_temp", humidity="sensor.heizkoerper_2_hum"),
        RadiatorSensorPair(temp="sensor.heizkoerper_3_temp", humidity="sensor.heizkoerper_3_hum"),
    )


async def test_fetch_climate_without_room_sensor_and_unavailable_humidity() -> None:
    fixture = _load_fixture()

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.headers["Authorization"] == "Bearer test-ha-token"
        entity_id = request.url.path.removeprefix("/api/states/")
        return httpx.Response(200, json=fixture["states"][entity_id])

    client = HomeAssistantClient(
        base_url="http://ha.local:8123",
        token="test-ha-token",
        room_temp_entity=None,
        radiator_sensors=_radiator_pairs(),
        weather_entity="weather.dwd_example",
        warnings_entity="sensor.dwd_warnings_current",
        transport=httpx.MockTransport(handler),
    )
    now = datetime(2026, 12, 24, 13, 30, tzinfo=timezone.utc)
    try:
        climate = await client.fetch_climate(now)
    finally:
        await client.aclose()

    assert climate.room_temperature_c is None
    assert len(climate.radiators) == 3
    assert climate.radiators[0].name == "Thermostat Ecke Temperatur"
    assert climate.radiators[0].temperature_c == 23.22
    assert climate.radiators[0].humidity_pct == 39.09
    assert climate.radiators[2].name == "Thermostat am Sofa Temperatur"
    assert climate.radiators[2].humidity_pct is None  # "unavailable" -> None


async def test_fetch_dwd_forecasts_daily_hourly_and_sun_seconds_conversion() -> None:
    fixture = _load_fixture()

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/api/services/weather/get_forecasts"
        assert request.url.params.get("return_response") == "true"
        payload = json.loads(request.content.decode("utf-8"))
        assert payload["entity_id"] == "weather.dwd_example"
        fc_key = "dwd_daily" if payload["type"] == "daily" else "dwd_hourly"
        return httpx.Response(
            200,
            json={"service_response": {"weather.dwd_example": {"forecast": fixture[fc_key]}}},
        )

    client = HomeAssistantClient(
        base_url="http://ha.local:8123",
        token="test-ha-token",
        room_temp_entity=None,
        radiator_sensors=_radiator_pairs(),
        weather_entity="weather.dwd_example",
        warnings_entity="sensor.dwd_warnings_current",
        transport=httpx.MockTransport(handler),
    )
    now = datetime(2026, 12, 24, 13, 30, tzinfo=timezone.utc)
    try:
        today, tomorrow = await client.fetch_weather_forecasts(now)
    finally:
        await client.aclose()

    assert today is not None
    assert today.forecast_date == date(2026, 12, 24)
    assert today.condition_code == "rainy"
    assert today.condition_label_de == "Regen"
    assert today.temp_max_c == 6.9
    assert today.temp_min_c == 5.5
    assert today.precipitation_mm == 5.3
    # Daily precipitation_probability was null, enriched from hourly (80%)
    assert today.precipitation_probability_pct == 80
    # Peak gust enriched from hourly (58.2 > daily 53.7)
    assert today.wind_gust_speed if hasattr(today, "wind_gust_speed") else today.wind_gust_kmh == 58.2
    assert today.sunshine_hours == 0.0

    assert tomorrow is not None
    assert tomorrow.forecast_date == date(2026, 12, 25)
    assert tomorrow.condition_label_de == "Wechselnd bewölkt"
    # 16200 seconds -> 4.5 hours
    assert tomorrow.sunshine_hours == 4.5


async def test_fetch_weather_warnings_highest_severity_and_advance_fallback() -> None:
    fixture = _load_fixture()

    def handler(request: httpx.Request) -> httpx.Response:
        entity_id = request.url.path.removeprefix("/api/states/")
        return httpx.Response(200, json=fixture["states"][entity_id])

    # Active multi-warning selects highest severity (level 2) and preserves count=2
    client = HomeAssistantClient(
        base_url="http://ha.local:8123",
        token="test-ha-token",
        room_temp_entity=None,
        radiator_sensors=_radiator_pairs(),
        weather_entity="weather.dwd_example",
        warnings_entity="sensor.dwd_warnings_current",
        advance_warnings_entity="sensor.dwd_warnings_advance",
        transport=httpx.MockTransport(handler),
    )
    try:
        warn = await client.fetch_weather_warnings()
    finally:
        await client.aclose()

    assert warn is not None
    assert warn.level == 2
    assert "STURMBÖEN" in warn.headline
    assert len(warn.headlines) == 2
    assert "STURMBÖEN" in warn.headlines[0]
    assert "WIND" in warn.headlines[1]
    assert warn.total_active_warnings == 2

    # When current warning_count == 0, falls back to advance warnings
    client_adv = HomeAssistantClient(
        base_url="http://ha.local:8123",
        token="test-ha-token",
        room_temp_entity=None,
        radiator_sensors=_radiator_pairs(),
        weather_entity="weather.dwd_example",
        warnings_entity="sensor.dwd_warnings_empty",
        advance_warnings_entity="sensor.dwd_warnings_advance",
        transport=httpx.MockTransport(handler),
    )
    try:
        adv = await client_adv.fetch_weather_warnings()
    finally:
        await client_adv.aclose()

    assert adv is not None
    assert adv.level == 1
    assert "STARKREGEN" in adv.headline
    assert parse_warning_state(fixture["states"]["sensor.dwd_warnings_empty"]) is None


async def test_forward_telemetry_webhook() -> None:
    captured: dict = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["url"] = str(request.url)
        captured["json"] = json.loads(request.content.decode("utf-8"))
        return httpx.Response(200)

    now = datetime(2026, 12, 24, 13, 30, tzinfo=timezone.utc)
    ok = await forward_telemetry_to_ha(
        ha_base_url="http://ha.local:8123/",
        webhook_id="eink_telemetry_hook_123",
        telemetry=DeviceTelemetry(battery_v=3.95, rssi_dbm=-61, wake_reason="timer"),
        received_at=now,
        transport=httpx.MockTransport(handler),
    )
    assert ok is True
    assert captured["url"] == "http://ha.local:8123/api/webhook/eink_telemetry_hook_123"
    assert captured["json"]["battery_v"] == 3.95
    assert captured["json"]["battery_pct"] == 80
    assert captured["json"]["rssi_dbm"] == -61
    assert captured["json"]["wake_reason"] == "timer"
