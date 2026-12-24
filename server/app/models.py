"""Domain models and sanitization helpers for the e-ink dashboard."""

from __future__ import annotations

import re
from datetime import date, datetime, timedelta
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

SBAHN_STALE_MAX_AGE = timedelta(minutes=15)
LOW_BATTERY_CUTOFF_V = 3.35

_CONTROL_CHARS_RE = re.compile(r"[\x00-\x1f\x7f-\x9f]+")
_WHITESPACE_RE = re.compile(r"\s+")

# Piecewise linear 1S LiPo voltage-to-percentage curve (voltage_v, percent).
_LIPO_CURVE: tuple[tuple[float, int], ...] = (
    (3.35, 0),
    (3.50, 10),
    (3.68, 30),
    (3.80, 55),
    (3.95, 80),
    (4.15, 100),
)


def sanitize_text(value: str, max_length: int = 240) -> str:
    """Strip control characters, collapse whitespace, and truncate cleanly."""
    if max_length < 1:
        raise ValueError("max_length must be >= 1")
    cleaned = _CONTROL_CHARS_RE.sub(" ", value)
    cleaned = _WHITESPACE_RE.sub(" ", cleaned).strip()
    if len(cleaned) <= max_length:
        return cleaned
    if max_length == 1:
        return "…"
    return cleaned[: max_length - 1].rstrip() + "…"


def estimate_lipo_pct(voltage_v: float) -> int:
    """Estimate remaining percentage for a single-cell LiPo battery."""
    if voltage_v <= _LIPO_CURVE[0][0]:
        return 0
    if voltage_v >= _LIPO_CURVE[-1][0]:
        return 100

    for (v_low, p_low), (v_high, p_high) in zip(_LIPO_CURVE, _LIPO_CURVE[1:]):
        if v_low <= voltage_v <= v_high:
            ratio = (voltage_v - v_low) / (v_high - v_low)
            pct = round(p_low + ratio * (p_high - p_low))
            return max(0, min(100, int(pct)))
    return 100


def _ensure_aware(value: datetime) -> datetime:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("datetime must be timezone-aware")
    return value


def _ensure_aware_optional(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    return _ensure_aware(value)


def _round_half(value: float | None) -> float | None:
    if value is None:
        return None
    return round(value * 2.0) / 2.0


def _round_tenth(value: float | None) -> float | None:
    if value is None:
        return None
    return round(value, 1)


def _round_int(value: float | None) -> int | None:
    if value is None:
        return None
    return round(value)


class RadiatorReading(BaseModel):
    """Reading from one radiator-adjacent thermostat."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    name: str
    temperature_c: float | None = None
    humidity_pct: float | None = Field(default=None, ge=0.0, le=100.0)

    @field_validator("name")
    @classmethod
    def _sanitize_name(cls, value: str) -> str:
        cleaned = sanitize_text(value, max_length=80)
        if not cleaned:
            raise ValueError("Radiator name must not be empty")
        return cleaned

    @property
    def is_humidity_alert(self) -> bool:
        """Return True when humidity falls outside the 35–65 % comfort band."""
        return self.humidity_pct is not None and (
            self.humidity_pct < 35.0 or self.humidity_pct > 65.0
        )


class ClimateData(BaseModel):
    """Aggregated living-room climate readings from Home Assistant."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    room_temperature_c: float | None = None
    radiators: tuple[RadiatorReading, ...] = Field(default=(), max_length=3)
    fetched_at: datetime

    @field_validator("fetched_at")
    @classmethod
    def _check_aware(cls, value: datetime) -> datetime:
        return _ensure_aware(value)


class Departure(BaseModel):
    """Single eastbound S-Bahn departure at Neugilching."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    line: str = "S8"
    scheduled_time: datetime
    forecast_time: datetime | None = None
    delay_minutes: int = 0
    destination: str
    planned_destination: str | None = None
    is_early_termination: bool = False
    cancelled: bool = False
    platform: str | None = None
    platform_changed: bool = False

    @field_validator("line")
    @classmethod
    def _sanitize_line(cls, value: str) -> str:
        return sanitize_text(value, max_length=12)

    @field_validator("destination")
    @classmethod
    def _sanitize_destination(cls, value: str) -> str:
        return sanitize_text(value, max_length=64)

    @field_validator("planned_destination")
    @classmethod
    def _sanitize_planned_destination(cls, value: str | None) -> str | None:
        return None if value is None else sanitize_text(value, max_length=64)

    @field_validator("platform")
    @classmethod
    def _sanitize_platform(cls, value: str | None) -> str | None:
        return None if value is None else sanitize_text(value, max_length=12)

    @field_validator("scheduled_time")
    @classmethod
    def _check_scheduled_aware(cls, value: datetime) -> datetime:
        return _ensure_aware(value)

    @field_validator("forecast_time")
    @classmethod
    def _check_forecast_aware(cls, value: datetime | None) -> datetime | None:
        return _ensure_aware_optional(value)

    @property
    def effective_time(self) -> datetime:
        """Return live forecast time when present, otherwise scheduled time."""
        return self.forecast_time or self.scheduled_time

    @property
    def is_significant_delay(self) -> bool:
        """Return True for delays rendered in Red (>= +3 minutes)."""
        return self.delay_minutes >= 3


class WeatherDay(BaseModel):
    """DWD weather forecast summary for a single day (Heute or Morgen)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    forecast_date: date
    condition_code: str
    condition_label_de: str
    temp_max_c: float
    temp_min_c: float
    precipitation_probability_pct: int | None = Field(default=None, ge=0, le=100)
    precipitation_mm: float = Field(default=0.0, ge=0.0)
    wind_speed_kmh: float | None = Field(default=None, ge=0.0)
    wind_gust_kmh: float | None = Field(default=None, ge=0.0)
    sunshine_hours: float | None = Field(default=None, ge=0.0, le=24.0)

    @field_validator("condition_code", "condition_label_de")
    @classmethod
    def _sanitize_condition(cls, value: str) -> str:
        return sanitize_text(value, max_length=32)


class WeatherWarning(BaseModel):
    """Highest-severity active DWD Amtliche Warnung."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    level: int = Field(ge=0, le=4)
    headline: str
    headlines: tuple[str, ...] = ()
    description: str | None = None
    start: datetime | None = None
    end: datetime | None = None
    total_active_warnings: int = Field(default=1, ge=1)

    @field_validator("headline")
    @classmethod
    def _sanitize_headline(cls, value: str) -> str:
        return sanitize_text(value, max_length=120)

    @field_validator("headlines")
    @classmethod
    def _sanitize_headlines(cls, values: tuple[str, ...]) -> tuple[str, ...]:
        cleaned = [sanitize_text(v, max_length=120) for v in values]
        return tuple(v for v in cleaned if v)

    @field_validator("description")
    @classmethod
    def _sanitize_description(cls, value: str | None) -> str | None:
        return None if value is None else sanitize_text(value, max_length=240)

    @field_validator("start", "end")
    @classmethod
    def _check_warning_times(cls, value: datetime | None) -> datetime | None:
        return _ensure_aware_optional(value)


class DeviceTelemetry(BaseModel):
    """Validated telemetry reported by the ESP32 thin client headers."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    battery_v: float | None = Field(default=None, ge=2.5, le=4.5)
    rssi_dbm: int | None = Field(default=None, ge=-120, le=0)
    wake_reason: Literal["timer", "button", "boot", "unknown"] | None = None

    @property
    def battery_pct(self) -> int | None:
        """Return estimated LiPo charge percentage from measured voltage."""
        if self.battery_v is None:
            return None
        return estimate_lipo_pct(self.battery_v)


class DashboardState(BaseModel):
    """Complete snapshot rendered onto the 800x480 dual-plane display."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    rendered_at: datetime
    climate: ClimateData | None = None
    departures: tuple[Departure, ...] = ()
    sbahn_disruption: str | None = None
    sbahn_is_betriebsruhe: bool = False
    sbahn_next_morning: Departure | None = None
    sbahn_fetched_at: datetime | None = None
    weather_today: WeatherDay | None = None
    weather_tomorrow: WeatherDay | None = None
    weather_warning: WeatherWarning | None = None
    weather_fetched_at: datetime | None = None
    battery_v: float | None = Field(default=None, ge=2.5, le=4.5)
    battery_pct: int | None = Field(default=None, ge=0, le=100)
    is_offline: bool = False

    @field_validator("rendered_at")
    @classmethod
    def _check_rendered_aware(cls, value: datetime) -> datetime:
        return _ensure_aware(value)

    @field_validator("sbahn_fetched_at", "weather_fetched_at")
    @classmethod
    def _check_optional_fetched_aware(cls, value: datetime | None) -> datetime | None:
        return _ensure_aware_optional(value)

    @field_validator("sbahn_disruption")
    @classmethod
    def _sanitize_disruption(cls, value: str | None) -> str | None:
        return None if value is None else sanitize_text(value, max_length=300)

    def is_sbahn_stale(self, now: datetime) -> bool:
        """Return True when S-Bahn data is missing or older than 15 minutes."""
        _ensure_aware(now)
        if self.sbahn_fetched_at is None:
            return True
        return (now - self.sbahn_fetched_at) > SBAHN_STALE_MAX_AGE

    def semantic_fingerprint_dict(self, now: datetime) -> dict[str, Any]:
        """Return a normalized dict for semantic ETag hashing.

        Deliberately excludes ``rendered_at`` and raw fetch timestamps so
        unchanged states yield ``304 Not Modified`` responses.
        """
        _ensure_aware(now)

        climate_fp: dict[str, Any] | None = None
        if self.climate is not None:
            climate_fp = {
                "room_temp_c": _round_tenth(self.climate.room_temperature_c),
                "radiators": [
                    {
                        "name": rad.name,
                        "temp_c": _round_half(rad.temperature_c),
                        "humidity_pct": _round_int(rad.humidity_pct),
                    }
                    for rad in self.climate.radiators
                ],
            }

        sbahn_stale = self.is_sbahn_stale(now)
        if sbahn_stale:
            sbahn_fp: dict[str, Any] = {"stale": True}
        else:
            sbahn_fp = {
                "stale": False,
                "betriebsruhe": self.sbahn_is_betriebsruhe,
                "disruption": self.sbahn_disruption,
                "departures": [_departure_fp(dep) for dep in self.departures],
                "next_morning": (
                    None
                    if self.sbahn_next_morning is None
                    else _departure_fp(self.sbahn_next_morning)
                ),
            }

        warning_fp: dict[str, Any] | None = None
        if self.weather_warning is not None and self.weather_warning.level > 0:
            warning_fp = {
                "level": self.weather_warning.level,
                "headline": self.weather_warning.headline,
                "headlines": list(self.weather_warning.headlines),
                "start": (
                    None
                    if self.weather_warning.start is None
                    else self.weather_warning.start.isoformat()
                ),
                "end": (
                    None
                    if self.weather_warning.end is None
                    else self.weather_warning.end.isoformat()
                ),
                "count": self.weather_warning.total_active_warnings,
            }

        battery_bucket: int | None = None
        if self.battery_pct is not None:
            battery_bucket = (self.battery_pct // 5) * 5

        return {
            "climate": climate_fp,
            "sbahn": sbahn_fp,
            "weather_today": _weather_fp(self.weather_today),
            "weather_tomorrow": _weather_fp(self.weather_tomorrow),
            "weather_warning": warning_fp,
            "battery_bucket": battery_bucket,
            "is_offline": self.is_offline,
        }


def _departure_fp(dep: Departure) -> dict[str, Any]:
    return {
        "line": dep.line,
        "scheduled": dep.scheduled_time.isoformat(),
        "delay": dep.delay_minutes,
        "destination": dep.destination,
        "early_term": dep.is_early_termination,
        "cancelled": dep.cancelled,
        "platform": dep.platform,
        "platform_changed": dep.platform_changed,
    }


def _weather_fp(day: WeatherDay | None) -> dict[str, Any] | None:
    if day is None:
        return None
    return {
        "date": day.forecast_date.isoformat(),
        "code": day.condition_code,
        "label": day.condition_label_de,
        "max_c": _round_int(day.temp_max_c),
        "min_c": _round_int(day.temp_min_c),
        "rain_pct": day.precipitation_probability_pct,
        "rain_mm": _round_tenth(day.precipitation_mm),
        "wind_kmh": _round_int(day.wind_speed_kmh),
        "gust_kmh": _round_int(day.wind_gust_kmh),
        "sun_h": _round_tenth(day.sunshine_hours),
    }
