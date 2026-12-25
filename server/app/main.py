"""FastAPI application implementing the frozen ESP32 <-> Pi wire contract."""

from __future__ import annotations

import asyncio
import base64
import binascii
import hmac
import logging
import re
import threading
import time
from collections import OrderedDict, deque
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from typing import Literal

from fastapi import Depends, FastAPI, Header, HTTPException, Request, Response
from fastapi.responses import JSONResponse
from pydantic import ValidationError

from app.cache import FrameCache, etag_matches
from app.clients.db_openboards import DBOpenBoardsClient
from app.clients.home_assistant import HomeAssistantClient
from app.config import Settings
from app.models import DeviceTelemetry
from app.schedule import compute_sleep_seconds, is_sbahn_polling_active
from app.telemetry import forward_telemetry_to_ha

logger = logging.getLogger("eink_server")

_SECURITY_HEADERS: dict[str, str] = {
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Content-Security-Policy": "default-src 'none'; img-src 'self'; frame-ancestors 'none'",
    "Permissions-Policy": "camera=(), microphone=(), geolocation=()",
    "Referrer-Policy": "no-referrer",
    "Cache-Control": "no-store",
}

_IF_NONE_MATCH_RE = re.compile(r'^(?:\*|(?:W/)?"[0-9a-fA-F]{16,64}")$')
_MAX_TRACKED_IPS = 1024
_RATE_WINDOW_SECONDS = 60.0


class _SlidingWindowRateLimiter:
    """Bounded in-memory per-IP sliding-window rate limiter."""

    def __init__(self, *, limit_per_minute: int, clock_mono: Callable[[], float] = time.monotonic) -> None:
        self._limit = limit_per_minute
        self._clock = clock_mono
        self._lock = threading.Lock()
        self._buckets: OrderedDict[str, deque[float]] = OrderedDict()

    def allow(self, client_ip: str) -> bool:
        now = self._clock()
        cutoff = now - _RATE_WINDOW_SECONDS
        with self._lock:
            bucket = self._buckets.get(client_ip)
            if bucket is None:
                if len(self._buckets) >= _MAX_TRACKED_IPS:
                    self._buckets.popitem(last=False)
                bucket = deque()
                self._buckets[client_ip] = bucket
            else:
                self._buckets.move_to_end(client_ip)

            while bucket and bucket[0] <= cutoff:
                bucket.popleft()

            if len(bucket) >= self._limit:
                return False

            bucket.append(now)
            return True


def _apply_security_headers(response: Response) -> Response:
    for name, value in _SECURITY_HEADERS.items():
        response.headers.setdefault(name, value)
    return response


def _validate_if_none_match(raw: str | None) -> str | None:
    if raw is None:
        return None
    cleaned = raw.strip()
    if not cleaned:
        return None
    if len(cleaned) > 128 or not _IF_NONE_MATCH_RE.match(cleaned):
        raise HTTPException(status_code=422, detail="Invalid If-None-Match header")
    return cleaned


def _parse_telemetry_headers(
    battery_v_raw: str | None,
    rssi_raw: str | None,
    wake_reason_raw: str | None,
) -> DeviceTelemetry | None:
    if battery_v_raw is None and rssi_raw is None and wake_reason_raw is None:
        return None

    battery_v: float | None = None
    rssi_dbm: int | None = None
    wake_reason: Literal["timer", "button", "boot", "unknown"] | None = None

    if battery_v_raw is not None and battery_v_raw.strip():
        try:
            battery_v = float(battery_v_raw.strip())
        except ValueError as exc:
            raise HTTPException(status_code=422, detail="Invalid X-Battery-V header") from exc

    if rssi_raw is not None and rssi_raw.strip():
        try:
            rssi_dbm = int(rssi_raw.strip())
        except ValueError as exc:
            raise HTTPException(status_code=422, detail="Invalid X-RSSI header") from exc

    if wake_reason_raw is not None and wake_reason_raw.strip():
        wake_reason = wake_reason_raw.strip().lower()  # type: ignore[assignment]

    try:
        return DeviceTelemetry(
            battery_v=battery_v,
            rssi_dbm=rssi_dbm,
            wake_reason=wake_reason,
        )
    except ValidationError as exc:
        raise HTTPException(status_code=422, detail="Telemetry header value out of range") from exc


_HA_SENSORS_POLL_SECONDS = 120.0
_HA_FORECAST_POLL_SECONDS = 900.0
_DB_SBAHN_POLL_SECONDS = 60.0


def create_app(
    settings: Settings | None = None,
    clock: Callable[[], datetime] | None = None,
    *,
    start_pollers: bool = True,
) -> FastAPI:
    """Create and configure the FastAPI application instance."""
    cfg = settings if settings is not None else Settings()
    now_fn = clock if clock is not None else (lambda: datetime.now(timezone.utc))

    logging.basicConfig(
        level=getattr(logging, cfg.log_level, logging.INFO),
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    logger.info(
        "Starting eink-server (home_assistant=%s, db_openboards=%s, tz=%s)",
        "enabled" if cfg.ha_enabled else "disabled",
        "enabled" if cfg.db_enabled else "disabled",
        cfg.tz,
    )

    api_key_bytes = cfg.eink_api_key.get_secret_value().encode("utf-8")
    rate_limiter = _SlidingWindowRateLimiter(limit_per_minute=cfg.rate_limit_per_minute)
    frame_cache = FrameCache(tz_name=cfg.tz, initial_now=now_fn())
    background_tasks: set[asyncio.Task[object]] = set()

    @asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
        ha_client: HomeAssistantClient | None = None
        db_client: DBOpenBoardsClient | None = None
        poller_tasks: list[asyncio.Task[None]] = []

        if start_pollers and cfg.ha_enabled:
            assert cfg.ha_base_url_str is not None
            assert cfg.ha_token is not None
            assert cfg.ha_radiator_sensors is not None
            assert cfg.ha_dwd_weather_entity is not None
            assert cfg.ha_dwd_warnings_entity is not None
            ha_client = HomeAssistantClient(
                base_url=cfg.ha_base_url_str,
                token=cfg.ha_token.get_secret_value(),
                room_temp_entity=cfg.ha_room_temp_entity,
                radiator_sensors=cfg.ha_radiator_sensors,
                weather_entity=cfg.ha_dwd_weather_entity,
                warnings_entity=cfg.ha_dwd_warnings_entity,
                advance_warnings_entity=cfg.ha_dwd_advance_warnings_entity,
                tz_name=cfg.tz,
            )

            async def _poll_ha_sensors_and_warnings() -> None:
                while True:
                    try:
                        now = now_fn()
                        climate = await ha_client.fetch_climate(now)
                        warning = await ha_client.fetch_weather_warnings()
                        frame_cache.update_state(climate=climate, weather_warning=warning)
                    except asyncio.CancelledError:
                        raise
                    except Exception as exc:  # noqa: BLE001
                        logger.warning("HA climate/warning poll failed: %s", type(exc).__name__)
                    await asyncio.sleep(_HA_SENSORS_POLL_SECONDS)

            async def _poll_ha_forecasts() -> None:
                while True:
                    try:
                        now = now_fn()
                        today, tomorrow = await ha_client.fetch_weather_forecasts(now)
                        frame_cache.update_state(
                            weather_today=today,
                            weather_tomorrow=tomorrow,
                            weather_fetched_at=now,
                        )
                    except asyncio.CancelledError:
                        raise
                    except Exception as exc:  # noqa: BLE001
                        logger.warning("HA DWD forecast poll failed: %s", type(exc).__name__)
                    await asyncio.sleep(_HA_FORECAST_POLL_SECONDS)

            poller_tasks.append(asyncio.create_task(_poll_ha_sensors_and_warnings()))
            poller_tasks.append(asyncio.create_task(_poll_ha_forecasts()))

        if start_pollers and cfg.db_enabled:
            assert cfg.db_client_id is not None
            assert cfg.db_api_key is not None
            db_client = DBOpenBoardsClient(
                url=str(cfg.db_openboards_url),
                client_id=cfg.db_client_id.get_secret_value(),
                api_key=cfg.db_api_key.get_secret_value(),
                eva_number=cfg.db_eva_number,
                tz_name=cfg.tz,
            )

            async def _poll_db_sbahn() -> None:
                while True:
                    now = now_fn()
                    if is_sbahn_polling_active(now, tz_name=cfg.tz):
                        try:
                            board = await db_client.fetch_departures(now)
                            frame_cache.update_state(
                                departures=board.departures,
                                sbahn_disruption=board.disruption,
                                sbahn_is_betriebsruhe=board.is_betriebsruhe,
                                sbahn_next_morning=board.next_morning,
                                sbahn_fetched_at=board.fetched_at,
                            )
                        except asyncio.CancelledError:
                            raise
                        except Exception as exc:  # noqa: BLE001
                            # Never log DB credentials; keep old sbahn_fetched_at so >15 min
                            # stale guardrail triggers automatically if outage persists.
                            logger.warning("DB OpenBoards S8 poll failed: %s", type(exc).__name__)
                    await asyncio.sleep(_DB_SBAHN_POLL_SECONDS)

            poller_tasks.append(asyncio.create_task(_poll_db_sbahn()))

        try:
            yield
        finally:
            for task in poller_tasks:
                task.cancel()
            if poller_tasks:
                await asyncio.gather(*poller_tasks, return_exceptions=True)
            if ha_client is not None:
                await ha_client.aclose()
            if db_client is not None:
                await db_client.aclose()

    app = FastAPI(
        title="eink-server",
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
        lifespan=lifespan,
    )
    app.state.settings = cfg
    app.state.frame_cache = frame_cache

    @app.middleware("http")
    async def security_and_rate_limit_middleware(request: Request, call_next: Callable):
        if request.method != "GET":
            response = JSONResponse(
                status_code=405,
                content={"detail": "Method not allowed"},
                headers={"Allow": "GET"},
            )
            return _apply_security_headers(response)

        client_ip = request.client.host if request.client is not None else "unknown"
        if not rate_limiter.allow(client_ip):
            response = JSONResponse(
                status_code=429,
                content={"detail": "Rate limit exceeded"},
                headers={"Retry-After": "60"},
            )
            return _apply_security_headers(response)

        response = await call_next(request)
        return _apply_security_headers(response)

    def _verify_basic_auth(authorization: str | None) -> bool:
        if authorization is None or len(authorization) > 512:
            return False
        scheme, sep, encoded = authorization.strip().partition(" ")
        if not sep or scheme.lower() != "basic":
            return False
        try:
            decoded = base64.b64decode(encoded.strip(), validate=True).decode("utf-8")
        except (binascii.Error, UnicodeDecodeError, ValueError):
            return False
        _, colon, password = decoded.partition(":")
        if not colon:
            return False
        return hmac.compare_digest(password.encode("utf-8"), api_key_bytes)

    def require_api_key(x_api_key: str | None = Header(default=None, alias="X-API-Key")) -> None:
        if x_api_key is None or not hmac.compare_digest(x_api_key.encode("utf-8"), api_key_bytes):
            raise HTTPException(status_code=401, detail="Unauthorized")

    def require_api_key_or_basic(
        x_api_key: str | None = Header(default=None, alias="X-API-Key"),
        authorization: str | None = Header(default=None, alias="Authorization"),
    ) -> None:
        if x_api_key is not None and hmac.compare_digest(x_api_key.encode("utf-8"), api_key_bytes):
            return
        if _verify_basic_auth(authorization):
            return
        raise HTTPException(
            status_code=401,
            detail="Unauthorized",
            headers={"WWW-Authenticate": 'Basic realm="eink-server", charset="UTF-8"'},
        )

    @app.get("/health")
    async def health() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/api/v1/frame", dependencies=[Depends(require_api_key)])
    async def get_frame(
        if_none_match: str | None = Header(default=None, alias="If-None-Match"),
        x_battery_v: str | None = Header(default=None, alias="X-Battery-V"),
        x_rssi: str | None = Header(default=None, alias="X-RSSI"),
        x_wake_reason: str | None = Header(default=None, alias="X-Wake-Reason"),
    ) -> Response:
        validated_inm = _validate_if_none_match(if_none_match)
        telemetry = _parse_telemetry_headers(x_battery_v, x_rssi, x_wake_reason)
        now = now_fn()

        if telemetry is not None:
            frame_cache.record_telemetry(telemetry, now)
            if start_pollers and cfg.ha_enabled and cfg.ha_base_url_str and cfg.ha_telemetry_webhook_id:
                task = asyncio.create_task(
                    forward_telemetry_to_ha(
                        ha_base_url=cfg.ha_base_url_str,
                        webhook_id=cfg.ha_telemetry_webhook_id,
                        telemetry=telemetry,
                        received_at=now,
                    )
                )
                background_tasks.add(task)
                task.add_done_callback(background_tasks.discard)

        cached = frame_cache.get_or_render(
            now,
            if_none_match=validated_inm,
            rotate_pet_on_serve=True,
        )
        sleep_seconds = compute_sleep_seconds(now, tz_name=cfg.tz)
        common_headers = {
            "ETag": cached.etag,
            "X-Sleep-Seconds": str(sleep_seconds),
        }

        if etag_matches(validated_inm, cached.etag):
            return Response(status_code=304, headers=common_headers)

        return Response(
            content=cached.frame_bytes,
            status_code=200,
            media_type="application/octet-stream",
            headers=common_headers,
        )

    @app.get("/api/v1/dashboard", dependencies=[Depends(require_api_key_or_basic)])
    async def get_dashboard(
        if_none_match: str | None = Header(default=None, alias="If-None-Match"),
    ) -> Response:
        validated_inm = _validate_if_none_match(if_none_match)
        now = now_fn()
        payload, cached = frame_cache.dashboard_payload(now=now)
        sleep_seconds = compute_sleep_seconds(now, tz_name=cfg.tz)
        common_headers = {
            "ETag": cached.etag,
            "X-Sleep-Seconds": str(sleep_seconds),
        }

        if etag_matches(validated_inm, cached.etag):
            return Response(status_code=304, headers=common_headers)

        return JSONResponse(content=payload, status_code=200, headers=common_headers)

    @app.get("/preview.png", dependencies=[Depends(require_api_key_or_basic)])
    async def get_preview(
        if_none_match: str | None = Header(default=None, alias="If-None-Match"),
    ) -> Response:
        validated_inm = _validate_if_none_match(if_none_match)
        now = now_fn()
        cached = frame_cache.get_or_render(
            now,
            if_none_match=validated_inm,
            rotate_pet_on_serve=True,
        )
        sleep_seconds = compute_sleep_seconds(now, tz_name=cfg.tz)
        common_headers = {
            "ETag": cached.etag,
            "X-Sleep-Seconds": str(sleep_seconds),
        }

        if etag_matches(validated_inm, cached.etag):
            return Response(status_code=304, headers=common_headers)

        return Response(
            content=cached.preview_png,
            status_code=200,
            media_type="image/png",
            headers=common_headers,
        )

    @app.get("/api/v1/debug/state", dependencies=[Depends(require_api_key_or_basic)])
    async def get_debug_state() -> dict[str, object]:
        now = now_fn()
        sleep_seconds = compute_sleep_seconds(now, tz_name=cfg.tz)
        return frame_cache.debug_snapshot(
            now=now,
            sleep_seconds=sleep_seconds,
            ha_enabled=cfg.ha_enabled,
            db_enabled=cfg.db_enabled,
        )

    return app
