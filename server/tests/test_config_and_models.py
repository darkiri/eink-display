"""Unit tests for fail-closed configuration and domain models."""

from __future__ import annotations

import json
from datetime import date, datetime, timedelta, timezone

import pytest
from pydantic import ValidationError

from app.config import Settings
from app.models import (
    ClimateData,
    DashboardState,
    Departure,
    DeviceTelemetry,
    RadiatorReading,
    WeatherDay,
    WeatherWarning,
    estimate_lipo_pct,
    sanitize_text,
)


def _ha_env() -> dict[str, object]:
    return {
        "HA_BASE_URL": "http://host.docker.internal:8123/",
        "HA_TOKEN": "ha-long-lived-token-value",
        "HA_ROOM_TEMP_ENTITY": "sensor.wohnzimmer_temperatur",
        "HA_RADIATOR_SENSORS_JSON": json.dumps(
            [
                {
                    "temp": "sensor.heizkoerper_fenster_temperatur",
                    "humidity": "sensor.heizkoerper_fenster_luftfeuchtigkeit",
                },
                {
                    "temp": "sensor.heizkoerper_balkon_temperatur",
                    "humidity": "sensor.heizkoerper_balkon_luftfeuchtigkeit",
                },
                {
                    "temp": "sensor.heizkoerper_sofa_temperatur",
                    "humidity": "sensor.heizkoerper_sofa_luftfeuchtigkeit",
                },
            ]
        ),
        "HA_DWD_WEATHER_ENTITY": "weather.dwd_weather_gilching",
        "HA_DWD_WARNINGS_ENTITY": "sensor.dwd_weather_warnings_landkreis_starnberg",
        "HA_TELEMETRY_WEBHOOK_ID": "",
    }


def _db_env() -> dict[str, object]:
    return {
        "DB_CLIENT_ID": "db-client-id-value",
        "DB_API_KEY": "db-api-key-value",
    }


def _valid_env() -> dict[str, object]:
    return {
        "EINK_API_KEY": "super-secret-eink-key-123456",
        **_ha_env(),
        **_db_env(),
    }


def test_settings_standalone_only_api_key() -> None:
    settings = Settings(_env_file=None, EINK_API_KEY="standalone-secret-key-1234")
    assert settings.host == "127.0.0.1"
    assert settings.port == 8085
    assert settings.tz == "Europe/Berlin"
    assert settings.ha_enabled is False
    assert settings.db_enabled is False
    assert settings.ha_base_url_str is None
    assert "standalone-secret-key-1234" not in repr(settings)


def test_settings_ha_only_and_db_only() -> None:
    ha_only = Settings(_env_file=None, EINK_API_KEY="standalone-secret-key-1234", **_ha_env())
    assert ha_only.ha_enabled is True
    assert ha_only.db_enabled is False

    # HA enabled without optional HA_ROOM_TEMP_ENTITY succeeds
    ha_no_room = _ha_env()
    ha_no_room.pop("HA_ROOM_TEMP_ENTITY")
    ha_no_room["HA_DWD_ADVANCE_WARNINGS_ENTITY"] = "sensor.dwd_vorwarnstufe"
    s_no_room = Settings(_env_file=None, EINK_API_KEY="standalone-secret-key-1234", **ha_no_room)
    assert s_no_room.ha_enabled is True
    assert s_no_room.ha_room_temp_entity is None
    assert s_no_room.ha_dwd_advance_warnings_entity == "sensor.dwd_vorwarnstufe"

    db_only = Settings(_env_file=None, EINK_API_KEY="standalone-secret-key-1234", **_db_env())
    assert db_only.ha_enabled is False
    assert db_only.db_enabled is True


def test_settings_valid_full_and_secret_redaction() -> None:
    settings = Settings(_env_file=None, **_valid_env())
    assert settings.host == "127.0.0.1"
    assert settings.port == 8085
    assert settings.tz == "Europe/Berlin"
    assert settings.ha_enabled is True
    assert settings.db_enabled is True
    assert settings.ha_base_url_str == "http://host.docker.internal:8123"
    assert settings.ha_radiator_sensors is not None
    assert len(settings.ha_radiator_sensors) == 3
    assert settings.ha_telemetry_webhook_id is None
    assert settings.db_eva_number == "8004249"

    rendered_repr = repr(settings)
    rendered_str = str(settings)
    for secret in (
        "super-secret-eink-key-123456",
        "ha-long-lived-token-value",
        "db-client-id-value",
        "db-api-key-value",
    ):
        assert secret not in rendered_repr
        assert secret not in rendered_str


def test_settings_missing_eink_api_key_fails() -> None:
    with pytest.raises(ValidationError):
        Settings(_env_file=None)


def test_settings_partial_ha_group_fails_closed() -> None:
    env = {"EINK_API_KEY": "super-secret-eink-key-123456", "HA_BASE_URL": "http://127.0.0.1:8123"}
    with pytest.raises(ValidationError, match="partially configured"):
        Settings(_env_file=None, **env)

    # Webhook alone without HA group must fail closed
    env_webhook = {
        "EINK_API_KEY": "super-secret-eink-key-123456",
        "HA_TELEMETRY_WEBHOOK_ID": "valid_webhook_1234",
    }
    with pytest.raises(ValidationError, match="HA_TELEMETRY_WEBHOOK_ID"):
        Settings(_env_file=None, **env_webhook)


def test_settings_partial_db_group_fails_closed() -> None:
    with pytest.raises(ValidationError, match="partially configured"):
        Settings(
            _env_file=None,
            EINK_API_KEY="super-secret-eink-key-123456",
            DB_CLIENT_ID="only-client-id",
        )
    with pytest.raises(ValidationError, match="partially configured"):
        Settings(
            _env_file=None,
            EINK_API_KEY="super-secret-eink-key-123456",
            DB_API_KEY="only-api-key",
        )


@pytest.mark.parametrize(
    ("key", "bad_value"),
    [
        ("EINK_API_KEY", ""),
        ("EINK_API_KEY", "   "),
        ("EINK_API_KEY", "too-short"),
        ("HA_TOKEN", ""),
        ("HA_TOKEN", "   "),
        ("DB_CLIENT_ID", ""),
        ("DB_CLIENT_ID", "   "),
        ("DB_API_KEY", ""),
        ("DB_API_KEY", "   "),
        ("DB_OPENBOARDS_URL", "http://apis.deutschebahn.com/open-boards/v1/departures"),
        ("HA_ROOM_TEMP_ENTITY", "INVALID ENTITY"),
        ("HA_DWD_WEATHER_ENTITY", "sensor.wrong_domain"),
        ("HA_DWD_WARNINGS_ENTITY", "weather.wrong_domain"),
        ("HA_TELEMETRY_WEBHOOK_ID", "../secret"),
        ("TZ", "Not/A_Real_Zone"),
        ("HA_RADIATOR_SENSORS_JSON", json.dumps([])),
    ],
)
def test_settings_invalid_values_rejected(key: str, bad_value: str) -> None:
    env = _valid_env()
    env[key] = bad_value
    with pytest.raises(ValidationError):
        Settings(_env_file=None, **env)


def test_sanitize_text() -> None:
    raw = "  Stammstrecke\x00\n\tVerspätungen\x1f  bis 15 Min.  "
    assert sanitize_text(raw, max_length=80) == "Stammstrecke Verspätungen bis 15 Min."
    assert sanitize_text("abcdefghij", max_length=6) == "abcde…"


@pytest.mark.parametrize(
    ("humidity", "expected_alert"),
    [
        (34.9, True),
        (35.0, False),
        (50.0, False),
        (65.0, False),
        (65.1, True),
        (None, False),
    ],
)
def test_radiator_humidity_alert(humidity: float | None, expected_alert: bool) -> None:
    rad = RadiatorReading(name="Fenster", temperature_c=23.1, humidity_pct=humidity)
    assert rad.is_humidity_alert is expected_alert


def test_departure_delay_and_effective_time() -> None:
    sched = datetime(2026, 12, 23, 14, 23, tzinfo=timezone.utc)
    forecast = datetime(2026, 12, 23, 14, 26, tzinfo=timezone.utc)

    minor = Departure(scheduled_time=sched, delay_minutes=2, destination="Flughafen")
    assert minor.is_significant_delay is False
    assert minor.effective_time == sched

    sig = Departure(
        scheduled_time=sched,
        forecast_time=forecast,
        delay_minutes=3,
        destination="Flughafen",
    )
    assert sig.is_significant_delay is True
    assert sig.effective_time == forecast


def test_estimate_lipo_pct() -> None:
    assert estimate_lipo_pct(3.20) == 0
    assert estimate_lipo_pct(3.35) == 0
    assert estimate_lipo_pct(4.15) == 100
    assert estimate_lipo_pct(4.20) == 100

    samples = [estimate_lipo_pct(v) for v in (3.35, 3.50, 3.68, 3.80, 3.95, 4.15)]
    assert samples == sorted(samples)
    assert samples == [0, 10, 30, 55, 80, 100]


def test_device_telemetry_battery_pct() -> None:
    tel = DeviceTelemetry(battery_v=3.95, rssi_dbm=-62, wake_reason="button")
    assert tel.battery_pct == 80


def test_sbahn_staleness_and_semantic_fingerprint() -> None:
    now = datetime(2026, 12, 23, 14, 15, tzinfo=timezone.utc)

    no_sbahn = DashboardState(rendered_at=now)
    assert no_sbahn.is_sbahn_stale(now) is True

    exact_limit = DashboardState(rendered_at=now, sbahn_fetched_at=now - timedelta(minutes=15))
    assert exact_limit.is_sbahn_stale(now) is False

    over_limit = DashboardState(
        rendered_at=now, sbahn_fetched_at=now - timedelta(minutes=15, seconds=1)
    )
    assert over_limit.is_sbahn_stale(now) is True

    dep = Departure(
        scheduled_time=now + timedelta(minutes=8),
        delay_minutes=0,
        destination="Flughafen",
        platform="2",
    )
    weather = WeatherDay(
        forecast_date=date(2026, 12, 23),
        condition_code="partlycloudy",
        condition_label_de="Wechselnd bewölkt",
        temp_max_c=14.1,
        temp_min_c=5.2,
        precipitation_probability_pct=70,
        precipitation_mm=3.4,
        wind_speed_kmh=24.0,
        sunshine_hours=4.5,
    )
    base = DashboardState(
        rendered_at=now,
        climate=ClimateData(
            room_temperature_c=21.41,
            radiators=(RadiatorReading(name="Fenster", temperature_c=23.1, humidity_pct=48.2),),
            fetched_at=now,
        ),
        departures=(dep,),
        sbahn_fetched_at=now,
        weather_today=weather,
        weather_warning=WeatherWarning(level=0, headline="Keine Warnung"),
        battery_pct=84,
    )
    jitter = DashboardState(
        rendered_at=now + timedelta(minutes=5),
        climate=ClimateData(
            room_temperature_c=21.44,
            radiators=(RadiatorReading(name="Fenster", temperature_c=23.2, humidity_pct=48.4),),
            fetched_at=now + timedelta(minutes=5),
        ),
        departures=(dep,),
        sbahn_fetched_at=now + timedelta(minutes=5),
        weather_today=weather,
        weather_warning=WeatherWarning(level=0, headline="Keine Warnung"),
        battery_pct=82,
    )
    assert base.semantic_fingerprint_dict(now) == jitter.semantic_fingerprint_dict(
        now + timedelta(minutes=5)
    )

    changed_temp = base.model_copy(
        update={
            "climate": ClimateData(
                room_temperature_c=21.6,
                radiators=(RadiatorReading(name="Fenster", temperature_c=23.1, humidity_pct=48.2),),
                fetched_at=now,
            )
        }
    )
    assert base.semantic_fingerprint_dict(now) != changed_temp.semantic_fingerprint_dict(now)

    # Becoming stale (>15 min) must change the semantic fingerprint
    assert base.semantic_fingerprint_dict(now) != base.semantic_fingerprint_dict(
        now + timedelta(minutes=16)
    )
