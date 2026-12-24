"""Thread-safe RAM cache for pre-rendered frames and semantic ETag tracking."""

from __future__ import annotations

import hashlib
import json
import random
import threading
from datetime import datetime, timedelta
from typing import Any

from pydantic import BaseModel, ConfigDict

from app.models import DashboardState, DeviceTelemetry
from app.renderer.layout import PET_PLACEHOLDER_VARIANTS, render_dashboard, uses_pet_placeholder

STAND_REFRESH_INTERVAL = timedelta(minutes=60)


class CachedFrame(BaseModel):
    """Pre-rendered binary frame and RGB preview cached in memory."""

    model_config = ConfigDict(frozen=True)

    frame_bytes: bytes
    preview_png: bytes
    etag: str
    rendered_at: datetime


class TelemetryRecord(BaseModel):
    """Most recently received ESP32 device telemetry."""

    model_config = ConfigDict(frozen=True)

    telemetry: DeviceTelemetry
    received_at: datetime


def etag_matches(if_none_match: str | None, current_etag: str) -> bool:
    """Return True if ``If-None-Match`` matches ``current_etag`` (strong or weak)."""
    if if_none_match is None:
        return False
    candidate = if_none_match.strip()
    if candidate == "*":
        return True
    if candidate.startswith("W/"):
        candidate = candidate[2:].strip()
    return candidate == current_etag


def _semantic_hash(state: DashboardState, now: datetime) -> str:
    payload = json.dumps(
        state.semantic_fingerprint_dict(now),
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
    ).encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


class FrameCache:
    """Caches the rendered 800x480 dual-plane frame in memory for <15 ms serving."""

    def __init__(
        self,
        *,
        tz_name: str = "Europe/Berlin",
        initial_now: datetime,
        rng: random.Random | None = None,
    ) -> None:
        self._tz_name = tz_name
        self._lock = threading.Lock()
        self._data_state = DashboardState(rendered_at=initial_now)
        self._last_semantic_hash: str | None = None
        self._last_rendered_at: datetime | None = None
        self._cached_frame: CachedFrame | None = None
        self._last_telemetry: TelemetryRecord | None = None
        self._rng = rng if rng is not None else random.Random()
        self._last_pet_variant: int | None = None

    def record_telemetry(self, telemetry: DeviceTelemetry, now: datetime) -> None:
        """Store latest ESP32 telemetry and apply battery updates to state."""
        with self._lock:
            self._last_telemetry = TelemetryRecord(telemetry=telemetry, received_at=now)
            if telemetry.battery_v is not None:
                self._data_state = self._data_state.model_copy(
                    update={
                        "battery_v": telemetry.battery_v,
                        "battery_pct": telemetry.battery_pct,
                    }
                )

    def update_state(self, **updates: Any) -> None:
        """Apply validated domain updates (used by Milestone 4–5 pollers)."""
        with self._lock:
            self._data_state = self._data_state.model_copy(update=updates)

    def _pick_next_pet_variant(self) -> int:
        total = len(PET_PLACEHOLDER_VARIANTS)
        if total <= 1:
            return 0
        if self._last_pet_variant is None:
            return self._rng.randrange(total)
        choices = [i for i in range(total) if i != self._last_pet_variant]
        return self._rng.choice(choices)

    def get_or_render(
        self,
        now: datetime,
        *,
        if_none_match: str | None = None,
        rotate_pet_on_serve: bool = False,
    ) -> CachedFrame:
        """Return cached frame with purely semantic ETag (independent of pet pictures).

        - ETag depends ONLY on normalized climate/S-Bahn/weather/battery/offline state
          and the render timestamp (refreshed on semantic change or >=60 min).
        - If ``if_none_match`` matches the current semantic ETag and no semantic
          change / 60-min refresh occurred, returns the cached frame immediately
          without re-rendering or changing the pet portrait (yielding ``304``).
        - Otherwise, when serving a ``200`` image with ``rotate_pet_on_serve=True``,
          renders a fresh random pet portrait while keeping the semantic ETag intact.
        """
        with self._lock:
            showing_pet = uses_pet_placeholder(self._data_state)
            current_hash = _semantic_hash(self._data_state, now)
            semantic_changed = (
                self._cached_frame is None
                or self._last_semantic_hash != current_hash
                or self._last_rendered_at is None
                or (now - self._last_rendered_at) >= STAND_REFRESH_INTERVAL
            )

            if not semantic_changed and self._cached_frame is not None:
                if etag_matches(if_none_match, self._cached_frame.etag):
                    return self._cached_frame
                if not (rotate_pet_on_serve and showing_pet):
                    return self._cached_frame

                # Serving 200 (e.g. browser refresh or cold boot) while semantics are
                # unchanged: pick a fresh random pet but preserve the semantic ETag
                # and original rendered_at so clients holding that ETag still get 304.
                pet_variant = self._pick_next_pet_variant()
                assert self._last_rendered_at is not None
                render_state = self._data_state.model_copy(update={"rendered_at": self._last_rendered_at})
                canvas = render_dashboard(
                    render_state,
                    tz_name=self._tz_name,
                    pet_variant=pet_variant,
                )
                self._last_pet_variant = pet_variant
                self._cached_frame = CachedFrame(
                    frame_bytes=canvas.to_frame_bytes(),
                    preview_png=canvas.to_preview_png(),
                    etag=self._cached_frame.etag,
                    rendered_at=self._last_rendered_at,
                )
                return self._cached_frame

            # Semantic data changed or >=60 min elapsed -> compute new semantic ETag
            pet_variant = self._pick_next_pet_variant() if showing_pet else 0
            render_state = self._data_state.model_copy(update={"rendered_at": now})
            canvas = render_dashboard(
                render_state,
                tz_name=self._tz_name,
                pet_variant=pet_variant,
            )
            etag_seed = f"{current_hash}|{now.isoformat()}".encode("utf-8")
            etag = f'"{hashlib.sha256(etag_seed).hexdigest()}"'
            self._data_state = render_state
            self._last_semantic_hash = current_hash
            self._last_rendered_at = now
            self._last_pet_variant = pet_variant if showing_pet else None
            self._cached_frame = CachedFrame(
                frame_bytes=canvas.to_frame_bytes(),
                preview_png=canvas.to_preview_png(),
                etag=etag,
                rendered_at=now,
            )
            return self._cached_frame

    def dashboard_payload(self, *, now: datetime) -> tuple[dict[str, Any], CachedFrame]:
        """Return structured JSON data representing everything shown on the image."""
        frame = self.get_or_render(now)
        with self._lock:
            state = self._data_state

        if state.climate is not None:
            climate_data: dict[str, Any] = {
                "room_temperature_c": state.climate.room_temperature_c,
                "radiators": [
                    {
                        "name": rad.name,
                        "temperature_c": rad.temperature_c,
                        "humidity_pct": rad.humidity_pct,
                        "is_humidity_alert": rad.is_humidity_alert,
                    }
                    for rad in state.climate.radiators
                ],
                "fetched_at": state.climate.fetched_at.isoformat(),
            }
        else:
            climate_data = {
                "room_temperature_c": None,
                "radiators": [],
                "fetched_at": None,
            }

        def _serialize_dep(dep: Any) -> dict[str, Any]:
            return {
                "line": dep.line,
                "scheduled_time": dep.scheduled_time.isoformat(),
                "forecast_time": None if dep.forecast_time is None else dep.forecast_time.isoformat(),
                "effective_time": dep.effective_time.isoformat(),
                "delay_minutes": dep.delay_minutes,
                "is_significant_delay": dep.is_significant_delay,
                "destination": dep.destination,
                "planned_destination": dep.planned_destination,
                "is_early_termination": dep.is_early_termination,
                "cancelled": dep.cancelled,
                "platform": dep.platform,
                "platform_changed": dep.platform_changed,
            }

        payload: dict[str, Any] = {
            "rendered_at": frame.rendered_at.isoformat(),
            "is_offline": state.is_offline,
            "battery": {
                "voltage_v": state.battery_v,
                "percent": state.battery_pct,
            },
            "climate": climate_data,
            "sbahn": {
                "line": "S8",
                "station": "Neugilching",
                "direction": "München",
                "departures": [_serialize_dep(dep) for dep in state.departures],
                "disruption": state.sbahn_disruption,
                "is_betriebsruhe": state.sbahn_is_betriebsruhe,
                "next_morning": (
                    None
                    if state.sbahn_next_morning is None
                    else _serialize_dep(state.sbahn_next_morning)
                ),
                "fetched_at": (
                    None if state.sbahn_fetched_at is None else state.sbahn_fetched_at.isoformat()
                ),
                "is_stale": state.is_sbahn_stale(now),
            },
            "weather": {
                "today": (
                    None if state.weather_today is None else state.weather_today.model_dump(mode="json")
                ),
                "tomorrow": (
                    None
                    if state.weather_tomorrow is None
                    else state.weather_tomorrow.model_dump(mode="json")
                ),
                "warning": (
                    None
                    if state.weather_warning is None
                    else state.weather_warning.model_dump(mode="json")
                ),
                "fetched_at": (
                    None if state.weather_fetched_at is None else state.weather_fetched_at.isoformat()
                ),
            },
        }
        return payload, frame

    def debug_snapshot(self, *, now: datetime, sleep_seconds: int, ha_enabled: bool, db_enabled: bool) -> dict[str, Any]:
        """Return a sanitized debug dictionary containing zero secrets."""
        frame = self.get_or_render(now)
        with self._lock:
            telemetry_data = (
                None
                if self._last_telemetry is None
                else {
                    "received_at": self._last_telemetry.received_at.isoformat(),
                    "battery_v": self._last_telemetry.telemetry.battery_v,
                    "battery_pct": self._last_telemetry.telemetry.battery_pct,
                    "rssi_dbm": self._last_telemetry.telemetry.rssi_dbm,
                    "wake_reason": self._last_telemetry.telemetry.wake_reason,
                }
            )
            state_data = self._data_state.model_dump(mode="json")

        return {
            "etag": frame.etag,
            "sleep_seconds": sleep_seconds,
            "rendered_at": frame.rendered_at.isoformat(),
            "backends": {
                "home_assistant": "configured" if ha_enabled else "disabled",
                "db_openboards": "configured" if db_enabled else "disabled",
            },
            "last_telemetry": telemetry_data,
            "state": state_data,
        }
