"""Async Home Assistant REST API client for living-room climate and DWD weather."""

from __future__ import annotations

from datetime import date, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

import httpx

from app.config import RadiatorSensorPair
from app.models import ClimateData, RadiatorReading, WeatherDay, WeatherWarning

CONDITION_LABELS_DE: dict[str, str] = {
    "sunny": "Sonnig",
    "clear-night": "Klar",
    "partlycloudy": "Wechselnd bewölkt",
    "cloudy": "Bewölkt",
    "fog": "Nebel",
    "rainy": "Regen",
    "pouring": "Starkregen",
    "snowy": "Schneefall",
    "snowy-rainy": "Schneeregen",
    "hail": "Hagel",
    "lightning": "Gewitter",
    "lightning-rainy": "Gewitter",
    "windy": "Windig",
    "windy-variant": "Stürmisch",
    "exceptional": "Unwetter",
    "unknown": "Unbekannt",
}


def _parse_float(raw: Any) -> float | None:
    if raw is None:
        return None
    if isinstance(raw, (int, float)):
        return float(raw)
    if isinstance(raw, str):
        cleaned = raw.strip().lower()
        if not cleaned or cleaned in ("unknown", "unavailable", "none", "null"):
            return None
        try:
            return float(cleaned)
        except ValueError:
            return None
    return None


def _parse_int(raw: Any) -> int | None:
    val = _parse_float(raw)
    return None if val is None else round(val)


def _parse_iso_dt(raw: Any) -> datetime | None:
    if not isinstance(raw, str) or not raw.strip():
        return None
    text = raw.strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(text)
    except ValueError:
        return None
    if dt.tzinfo is None or dt.utcoffset() is None:
        return None
    return dt


def _sun_seconds_to_hours(raw: Any) -> float | None:
    """Convert DWD ``sun_duration`` (seconds) to clamped hours (0..24)."""
    seconds = _parse_float(raw)
    if seconds is None or seconds < 0:
        return None
    return min(24.0, round(seconds / 3600.0, 2))


def parse_warning_state(state_payload: dict[str, Any]) -> WeatherWarning | None:
    """Parse a Home Assistant ``dwd_weather_warnings`` entity state payload."""
    attrs = state_payload.get("attributes") or {}
    count = _parse_int(attrs.get("warning_count")) or 0
    if count <= 0:
        return None

    entries: list[tuple[int, int, str]] = []
    for idx in range(1, count + 1):
        lvl = _parse_int(attrs.get(f"warning_{idx}_level"))
        if lvl is None:
            lvl = _parse_int(state_payload.get("state")) or 0
        if lvl <= 0:
            continue
        raw_headline = (
            attrs.get(f"warning_{idx}_headline")
            or attrs.get(f"warning_{idx}_name")
            or "Wetterwarnung"
        )
        entries.append((lvl, idx, str(raw_headline)))

    if not entries:
        return None

    # Sort highest severity first, preserving HA index order on ties
    entries.sort(key=lambda item: (-item[0], item[1]))
    best_level, best_idx, primary_headline = entries[0]

    ordered_headlines: list[str] = []
    seen: set[str] = set()
    for _, _, h in entries:
        key = h.strip().casefold()
        if key and key not in seen:
            seen.add(key)
            ordered_headlines.append(h)

    description = attrs.get(f"warning_{best_idx}_description")
    start = _parse_iso_dt(attrs.get(f"warning_{best_idx}_start"))
    end = _parse_iso_dt(attrs.get(f"warning_{best_idx}_end"))

    return WeatherWarning(
        level=min(4, max(0, best_level)),
        headline=primary_headline,
        headlines=tuple(ordered_headlines),
        description=None if description is None else str(description),
        start=start,
        end=end,
        total_active_warnings=count,
    )


def aggregate_dwd_day(
    target_date: date,
    daily_entries: list[dict[str, Any]],
    hourly_entries: list[dict[str, Any]],
    tz: ZoneInfo,
) -> WeatherDay | None:
    """Combine DWD daily and hourly forecast arrays for ``target_date``."""
    daily_match: dict[str, Any] | None = None
    for entry in daily_entries:
        dt = _parse_iso_dt(entry.get("datetime"))
        if dt is not None and dt.astimezone(tz).date() == target_date:
            daily_match = entry
            break

    hourly_for_day: list[dict[str, Any]] = []
    for entry in hourly_entries:
        dt = _parse_iso_dt(entry.get("datetime"))
        if dt is not None and dt.astimezone(tz).date() == target_date:
            hourly_for_day.append(entry)

    if daily_match is None and not hourly_for_day:
        return None

    raw_cond = (
        (daily_match or {}).get("condition")
        or (hourly_for_day[0].get("condition") if hourly_for_day else None)
        or "unknown"
    )
    cond_code = str(raw_cond).strip().lower()
    cond_label = CONDITION_LABELS_DE.get(cond_code, "Bewölkt")

    hourly_temps = [t for e in hourly_for_day if (t := _parse_float(e.get("temperature"))) is not None]
    temp_max = _parse_float((daily_match or {}).get("temperature"))
    temp_min = _parse_float((daily_match or {}).get("templow"))
    if temp_max is None and hourly_temps:
        temp_max = max(hourly_temps)
    if temp_min is None and hourly_temps:
        temp_min = min(hourly_temps)
    if temp_max is None or temp_min is None:
        return None
    if temp_min > temp_max:
        temp_min, temp_max = temp_max, temp_min

    # Precipitation (mm) & probability (%)
    precip_mm = _parse_float((daily_match or {}).get("precipitation"))
    if precip_mm is None and hourly_for_day:
        hourly_precip = [p for e in hourly_for_day if (p := _parse_float(e.get("precipitation"))) is not None]
        precip_mm = round(sum(hourly_precip), 1) if hourly_precip else 0.0
    precip_mm = max(0.0, precip_mm or 0.0)

    precip_prob = _parse_int((daily_match or {}).get("precipitation_probability"))
    if precip_prob is None and hourly_for_day:
        probs = [p for e in hourly_for_day if (p := _parse_int(e.get("precipitation_probability"))) is not None]
        if probs:
            precip_prob = max(probs)
    if precip_prob is not None:
        precip_prob = max(0, min(100, precip_prob))

    # Wind speed & peak gusts (km/h)
    wind_speed = _parse_float((daily_match or {}).get("wind_speed"))
    if wind_speed is None and hourly_for_day:
        winds = [w for e in hourly_for_day if (w := _parse_float(e.get("wind_speed"))) is not None]
        wind_speed = max(winds) if winds else None
    if wind_speed is not None:
        wind_speed = max(0.0, wind_speed)

    gust_candidates: list[float] = []
    daily_gust = _parse_float((daily_match or {}).get("wind_gust_speed"))
    if daily_gust is not None:
        gust_candidates.append(daily_gust)
    for e in hourly_for_day:
        g = _parse_float(e.get("wind_gust_speed"))
        if g is not None:
            gust_candidates.append(g)
    wind_gust = max(0.0, max(gust_candidates)) if gust_candidates else None

    # Sunshine hours (DWD reports sun_duration in seconds)
    sun_hours = _sun_seconds_to_hours((daily_match or {}).get("sun_duration"))
    if sun_hours is None and hourly_for_day:
        hourly_sun = [s for e in hourly_for_day if (s := _parse_float(e.get("sun_duration"))) is not None]
        if hourly_sun:
            sun_hours = min(24.0, round(sum(hourly_sun) / 3600.0, 2))

    return WeatherDay(
        forecast_date=target_date,
        condition_code=cond_code,
        condition_label_de=cond_label,
        temp_max_c=temp_max,
        temp_min_c=temp_min,
        precipitation_probability_pct=precip_prob,
        precipitation_mm=precip_mm,
        wind_speed_kmh=wind_speed,
        wind_gust_kmh=wind_gust,
        sunshine_hours=sun_hours,
    )


class HomeAssistantClient:
    """Async REST client for Home Assistant sensors, DWD forecasts, and warnings."""

    def __init__(
        self,
        *,
        base_url: str,
        token: str,
        room_temp_entity: str | None,
        radiator_sensors: tuple[RadiatorSensorPair, ...],
        weather_entity: str,
        warnings_entity: str,
        advance_warnings_entity: str | None = None,
        tz_name: str = "Europe/Berlin",
        transport: httpx.AsyncBaseTransport | None = None,
        timeout_seconds: float = 10.0,
    ) -> None:
        self._base_url = base_url.rstrip("/")
        self._room_temp_entity = room_temp_entity
        self._radiator_sensors = radiator_sensors
        self._weather_entity = weather_entity
        self._warnings_entity = warnings_entity
        self._advance_warnings_entity = advance_warnings_entity
        self._tz = ZoneInfo(tz_name)
        self._client = httpx.AsyncClient(
            base_url=self._base_url,
            headers={
                "Authorization": f"Bearer {token}",
                "Accept": "application/json",
                "Content-Type": "application/json",
            },
            timeout=timeout_seconds,
            transport=transport,
        )

    async def aclose(self) -> None:
        await self._client.aclose()

    async def _get_state(self, entity_id: str) -> dict[str, Any]:
        resp = await self._client.get(f"/api/states/{entity_id}")
        resp.raise_for_status()
        data = resp.json()
        if not isinstance(data, dict):
            raise ValueError(f"Unexpected HA state payload for {entity_id}")
        return data

    async def fetch_climate(self, now: datetime) -> ClimateData:
        """Fetch optional main room temperature and 3 radiator temp/humidity pairs."""
        room_temp: float | None = None
        if self._room_temp_entity is not None:
            room_state = await self._get_state(self._room_temp_entity)
            room_temp = _parse_float(room_state.get("state"))

        radiators: list[RadiatorReading] = []
        for pair in self._radiator_sensors:
            temp_state = await self._get_state(pair.temp)
            hum_state = await self._get_state(pair.humidity)
            friendly = (
                (temp_state.get("attributes") or {}).get("friendly_name")
                or (hum_state.get("attributes") or {}).get("friendly_name")
                or pair.temp.split(".", 1)[-1].replace("_", " ")
            )
            hum_val = _parse_float(hum_state.get("state"))
            if hum_val is not None:
                hum_val = max(0.0, min(100.0, hum_val))
            radiators.append(
                RadiatorReading(
                    name=str(friendly),
                    temperature_c=_parse_float(temp_state.get("state")),
                    humidity_pct=hum_val,
                )
            )

        return ClimateData(
            room_temperature_c=room_temp,
            radiators=tuple(radiators),
            fetched_at=now,
        )

    async def fetch_weather_warnings(self) -> WeatherWarning | None:
        """Fetch active DWD warning (falling back to advance warning if configured)."""
        current_state = await self._get_state(self._warnings_entity)
        warning = parse_warning_state(current_state)
        if warning is not None:
            return warning

        if self._advance_warnings_entity is not None:
            advance_state = await self._get_state(self._advance_warnings_entity)
            return parse_warning_state(advance_state)

        return None

    async def _fetch_forecast_list(self, forecast_type: str) -> list[dict[str, Any]]:
        resp = await self._client.post(
            "/api/services/weather/get_forecasts?return_response=true",
            json={"entity_id": self._weather_entity, "type": forecast_type},
        )
        resp.raise_for_status()
        body = resp.json()
        service_resp = body.get("service_response") if isinstance(body, dict) else None
        if not isinstance(service_resp, dict):
            return []
        entity_resp = service_resp.get(self._weather_entity)
        if not isinstance(entity_resp, dict):
            return []
        forecast = entity_resp.get("forecast")
        return forecast if isinstance(forecast, list) else []

    async def fetch_weather_forecasts(
        self,
        now: datetime,
    ) -> tuple[WeatherDay | None, WeatherDay | None]:
        """Fetch DWD daily & hourly forecasts and aggregate Heute and Morgen."""
        daily = await self._fetch_forecast_list("daily")
        hourly = await self._fetch_forecast_list("hourly")
        today_date = now.astimezone(self._tz).date()
        tomorrow_date = today_date + timedelta(days=1)
        today = aggregate_dwd_day(today_date, daily, hourly, self._tz)
        tomorrow = aggregate_dwd_day(tomorrow_date, daily, hourly, self._tz)
        return today, tomorrow
