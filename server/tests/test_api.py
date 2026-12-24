"""API, wire-contract, dual-plane canvas, and security tests for Milestone 2."""

from __future__ import annotations

import base64
import io
from datetime import datetime, timedelta, timezone

import httpx
import pytest
from PIL import Image

from app.config import Settings
from app.main import create_app
from app.models import DashboardState
from app.renderer.canvas import (
    DISPLAY_HEIGHT,
    DISPLAY_WIDTH,
    FRAME_BYTES,
    PLANE_BYTES,
    RGB_BLACK,
    RGB_RED,
    RGB_WHITE,
    DualPlaneCanvas,
)
from app.renderer.layout import render_dashboard

TEST_API_KEY = "test-api-key-0123456789abcdef"


class _MutableClock:
    def __init__(self, initial: datetime) -> None:
        self.now = initial

    def __call__(self) -> datetime:
        return self.now

    def advance(self, **kwargs: int) -> None:
        self.now += timedelta(**kwargs)


def _make_settings(*, rate_limit: int = 60) -> Settings:
    return Settings(
        _env_file=None,
        EINK_API_KEY=TEST_API_KEY,
        RATE_LIMIT_PER_MINUTE=rate_limit,
    )


def _assert_security_headers(resp: httpx.Response) -> None:
    assert resp.headers.get("X-Content-Type-Options") == "nosniff"
    assert resp.headers.get("X-Frame-Options") == "DENY"
    assert "default-src 'none'" in resp.headers.get("Content-Security-Policy", "")
    assert resp.headers.get("Permissions-Policy") == "camera=(), microphone=(), geolocation=()"
    assert resp.headers.get("Referrer-Policy") == "no-referrer"
    assert resp.headers.get("Cache-Control") == "no-store"


def test_dual_plane_canvas_polarity_and_masking() -> None:
    canvas = DualPlaneCanvas()
    # Set pixel (0, 0) black and pixel (1, 0) red; also overlap (2, 0) with black then red.
    canvas.draw_black.point((0, 0), fill=0)
    canvas.draw_black.point((2, 0), fill=0)
    canvas.draw_red.point((1, 0), fill=0)
    canvas.draw_red.point((2, 0), fill=0)

    raw = canvas.to_frame_bytes()
    assert len(raw) == FRAME_BYTES
    black_plane = raw[:PLANE_BYTES]
    red_plane = raw[PLANE_BYTES:]

    # MSB-first active-low:
    # black_plane[0]: bit7 (x=0)=0, bit6 (x=1)=1, bit5 (x=2)=1 (masked by red!), rest 1 => 0b01111111 = 0x7F
    # red_plane[0]:   bit7 (x=0)=1, bit6 (x=1)=0, bit5 (x=2)=0, rest 1 => 0b10011111 = 0x9F
    assert black_plane[0] == 0x7F
    assert red_plane[0] == 0x9F
    # Unpainted white byte at end of each plane
    assert black_plane[-1] == 0xFF
    assert red_plane[-1] == 0xFF

    preview = canvas.to_preview_image()
    assert preview.size == (DISPLAY_WIDTH, DISPLAY_HEIGHT)
    assert preview.getpixel((0, 0)) == RGB_BLACK
    assert preview.getpixel((1, 0)) == RGB_RED
    assert preview.getpixel((2, 0)) == RGB_RED
    assert preview.getpixel((3, 0)) == RGB_WHITE


def test_standalone_no_data_render_palette_and_red_budget() -> None:
    now = datetime(2026, 12, 24, 11, 30, tzinfo=timezone.utc)
    state = DashboardState(rendered_at=now)
    canvas = render_dashboard(state)
    assert len(canvas.to_frame_bytes()) == FRAME_BYTES
    assert canvas.red_ink_ratio() <= 0.05

    preview = canvas.to_preview_image()
    colors = {color for _, color in preview.getcolors(maxcolors=1024)}
    assert colors.issubset({RGB_WHITE, RGB_BLACK, RGB_RED})


async def test_health_unauthenticated_and_security_headers() -> None:
    clock = _MutableClock(datetime(2026, 12, 24, 11, 30, tzinfo=timezone.utc))
    app = create_app(_make_settings(), clock=clock)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app),
        base_url="http://testserver",
    ) as client:
        resp = await client.get("/health")
    assert resp.status_code == 200
    assert resp.json() == {"status": "ok"}
    _assert_security_headers(resp)


@pytest.mark.parametrize(
    "path",
    ["/api/v1/frame", "/api/v1/dashboard", "/preview.png", "/api/v1/debug/state"],
)
async def test_protected_endpoints_reject_missing_or_wrong_key(path: str) -> None:
    clock = _MutableClock(datetime(2026, 12, 24, 11, 30, tzinfo=timezone.utc))
    app = create_app(_make_settings(), clock=clock)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app),
        base_url="http://testserver",
    ) as client:
        missing = await client.get(path)
        assert missing.status_code == 401
        _assert_security_headers(missing)

        wrong = await client.get(path, headers={"X-API-Key": "wrong-key-value"})
        assert wrong.status_code == 401
        _assert_security_headers(wrong)


@pytest.mark.parametrize("method", ["POST", "PUT", "DELETE", "PATCH"])
async def test_non_get_methods_rejected_405(method: str) -> None:
    clock = _MutableClock(datetime(2026, 12, 24, 11, 30, tzinfo=timezone.utc))
    app = create_app(_make_settings(), clock=clock)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app),
        base_url="http://testserver",
    ) as client:
        resp = await client.request(method, "/api/v1/frame", headers={"X-API-Key": TEST_API_KEY})
    assert resp.status_code == 405
    assert resp.headers.get("Allow") == "GET"
    _assert_security_headers(resp)


async def test_frame_200_304_etag_and_60min_refresh() -> None:
    clock = _MutableClock(datetime(2026, 12, 24, 11, 30, tzinfo=timezone.utc))
    app = create_app(_make_settings(), clock=clock)
    auth = {"X-API-Key": TEST_API_KEY}

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app),
        base_url="http://testserver",
    ) as client:
        # Initial request -> 200 OK with exact 96,000 B frame
        r1 = await client.get("/api/v1/frame", headers=auth)
        assert r1.status_code == 200
        assert r1.headers["content-type"] == "application/octet-stream"
        assert len(r1.content) == FRAME_BYTES
        etag1 = r1.headers["ETag"]
        assert etag1.startswith('"') and etag1.endswith('"')
        assert int(r1.headers["X-Sleep-Seconds"]) >= 180
        _assert_security_headers(r1)

        # 5 minutes later with matching strong ETag -> 304 Not Modified
        clock.advance(minutes=5)
        r2 = await client.get("/api/v1/frame", headers={**auth, "If-None-Match": etag1})
        assert r2.status_code == 304
        assert r2.content == b""
        assert r2.headers["ETag"] == etag1
        _assert_security_headers(r2)

        # Matching weak ETag also yields 304
        r3 = await client.get("/api/v1/frame", headers={**auth, "If-None-Match": f"W/{etag1}"})
        assert r3.status_code == 304

        # Preview PNG returns exact 3-color 800x480 image
        rp = await client.get("/preview.png", headers=auth)
        assert rp.status_code == 200
        assert rp.headers["content-type"] == "image/png"
        assert rp.headers["ETag"] == etag1
        img = Image.open(io.BytesIO(rp.content))
        assert img.size == (DISPLAY_WIDTH, DISPLAY_HEIGHT)
        assert img.mode == "RGB"
        colors = {color for _, color in img.getcolors(maxcolors=1024)}
        assert colors.issubset({RGB_WHITE, RGB_BLACK, RGB_RED})

        # 61 minutes after initial render -> forces Stand: HH:MM redraw & new ETag
        clock.advance(minutes=56)
        r4 = await client.get("/api/v1/frame", headers={**auth, "If-None-Match": etag1})
        assert r4.status_code == 200
        assert len(r4.content) == FRAME_BYTES
        assert r4.headers["ETag"] != etag1


async def test_pet_placeholder_randomizes_without_influencing_etag() -> None:
    clock = _MutableClock(datetime(2026, 12, 24, 11, 30, tzinfo=timezone.utc))
    app = create_app(_make_settings(), clock=clock)
    auth = {"X-API-Key": TEST_API_KEY}

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app),
        base_url="http://testserver",
    ) as client:
        # Unconditional requests (e.g. browser refresh / cold boot) serve randomized
        # pet images without immediate repeats while keeping the EXACT same semantic ETag.
        frames: list[bytes] = []
        etags: set[str] = set()
        for _ in range(12):
            resp = await client.get("/api/v1/frame", headers=auth)
            assert resp.status_code == 200
            assert len(resp.content) == FRAME_BYTES
            frames.append(resp.content)
            etags.add(resp.headers["ETag"])

        assert len(etags) == 1
        semantic_etag = next(iter(etags))
        for prev, curr in zip(frames, frames[1:]):
            assert prev != curr
        assert len(set(frames)) >= 4

        # /preview.png refreshes serve different PNGs while keeping the same semantic ETag
        p1 = await client.get("/preview.png", headers=auth)
        p2 = await client.get("/preview.png", headers=auth)
        assert p1.status_code == 200 and p2.status_code == 200
        assert p1.headers["ETag"] == semantic_etag
        assert p2.headers["ETag"] == semantic_etag
        assert p1.content != p2.content

        # ESP32 sending If-None-Match with semantic_etag gets 304 Not Modified even after
        # preview refreshes, because sensor/S-Bahn/weather data has not changed.
        clock.advance(minutes=10)
        esp_check = await client.get(
            "/api/v1/frame",
            headers={**auth, "If-None-Match": semantic_etag},
        )
        assert esp_check.status_code == 304
        assert esp_check.content == b""
        assert esp_check.headers["ETag"] == semantic_etag


async def test_telemetry_updates_and_header_validation() -> None:
    clock = _MutableClock(datetime(2026, 12, 24, 11, 30, tzinfo=timezone.utc))
    app = create_app(_make_settings(), clock=clock)
    auth = {"X-API-Key": TEST_API_KEY}

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app),
        base_url="http://testserver",
    ) as client:
        r1 = await client.get("/api/v1/frame", headers=auth)
        etag_no_batt = r1.headers["ETag"]

        r2 = await client.get(
            "/api/v1/frame",
            headers={
                **auth,
                "If-None-Match": etag_no_batt,
                "X-Battery-V": "3.95",
                "X-RSSI": "-64",
                "X-Wake-Reason": "button",
            },
        )
        assert r2.status_code == 200
        assert r2.headers["ETag"] != etag_no_batt

        dbg = await client.get("/api/v1/debug/state", headers=auth)
        assert dbg.status_code == 200
        body = dbg.json()
        assert TEST_API_KEY not in dbg.text
        assert body["backends"] == {
            "home_assistant": "disabled",
            "db_openboards": "disabled",
        }
        assert body["last_telemetry"]["battery_v"] == 3.95
        assert body["last_telemetry"]["battery_pct"] == 80
        assert body["last_telemetry"]["rssi_dbm"] == -64
        assert body["last_telemetry"]["wake_reason"] == "button"

        # Invalid headers must be rejected with 422
        for bad_headers in (
            {"X-Battery-V": "9.9"},
            {"X-Battery-V": "not-a-number"},
            {"X-RSSI": "15"},
            {"X-Wake-Reason": "invalid_reason"},
            {"If-None-Match": "bad-etag"},
            {"If-None-Match": '"' + ("a" * 200) + '"'},
        ):
            bad = await client.get("/api/v1/frame", headers={**auth, **bad_headers})
            assert bad.status_code == 422, f"Expected 422 for {bad_headers}"


async def test_basic_auth_on_browser_endpoints() -> None:
    clock = _MutableClock(datetime(2026, 12, 24, 11, 30, tzinfo=timezone.utc))
    app = create_app(_make_settings(), clock=clock)

    def _basic(raw: str) -> dict[str, str]:
        token = base64.b64encode(raw.encode("utf-8")).decode("ascii")
        return {"Authorization": f"Basic {token}"}

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app),
        base_url="http://testserver",
    ) as client:
        for path in ("/api/v1/dashboard", "/preview.png", "/api/v1/debug/state"):
            unauth = await client.get(path)
            assert unauth.status_code == 401
            assert 'Basic realm="eink-server"' in unauth.headers.get("WWW-Authenticate", "")

            ok_user = await client.get(path, headers=_basic(f"eink:{TEST_API_KEY}"))
            assert ok_user.status_code == 200

            ok_empty_user = await client.get(path, headers=_basic(f":{TEST_API_KEY}"))
            assert ok_empty_user.status_code == 200

            for bad_header in (
                _basic("eink:wrong-password"),
                _basic("no-colon-separator"),
                {"Authorization": "Basic !!!not-base64!!!"},
                {"Authorization": f"Bearer {TEST_API_KEY}"},
            ):
                bad = await client.get(path, headers=bad_header)
                assert bad.status_code == 401
                assert 'Basic realm="eink-server"' in bad.headers.get("WWW-Authenticate", "")

        # /api/v1/frame stays strictly X-API-Key only
        frame_basic = await client.get("/api/v1/frame", headers=_basic(f"eink:{TEST_API_KEY}"))
        assert frame_basic.status_code == 401


async def test_dashboard_json_endpoint_structure_and_etag() -> None:
    clock = _MutableClock(datetime(2026, 12, 24, 11, 30, tzinfo=timezone.utc))
    app = create_app(_make_settings(), clock=clock)
    auth = {"X-API-Key": TEST_API_KEY}

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app),
        base_url="http://testserver",
    ) as client:
        r1 = await client.get("/api/v1/dashboard", headers=auth)
        assert r1.status_code == 200
        assert r1.headers["content-type"].startswith("application/json")
        etag = r1.headers["ETag"]
        assert int(r1.headers["X-Sleep-Seconds"]) >= 180
        _assert_security_headers(r1)

        body = r1.json()
        assert TEST_API_KEY not in r1.text
        assert set(body.keys()) == {
            "rendered_at",
            "is_offline",
            "battery",
            "climate",
            "sbahn",
            "weather",
        }
        assert body["is_offline"] is False
        assert body["battery"] == {"voltage_v": None, "percent": None}
        assert body["climate"] == {
            "room_temperature_c": None,
            "radiators": [],
            "fetched_at": None,
        }
        assert body["sbahn"]["line"] == "S8"
        assert body["sbahn"]["station"] == "Neugilching"
        assert body["sbahn"]["direction"] == "München"
        assert body["sbahn"]["departures"] == []
        assert body["sbahn"]["is_stale"] is True
        assert body["weather"] == {
            "today": None,
            "tomorrow": None,
            "warning": None,
            "fetched_at": None,
        }

        # Matching ETag yields 304 Not Modified
        r2 = await client.get("/api/v1/dashboard", headers={**auth, "If-None-Match": etag})
        assert r2.status_code == 304
        assert r2.content == b""


async def test_rate_limiter_enforced_429() -> None:
    clock = _MutableClock(datetime(2026, 12, 24, 11, 30, tzinfo=timezone.utc))
    app = create_app(_make_settings(rate_limit=5), clock=clock)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app),
        base_url="http://testserver",
    ) as client:
        for _ in range(5):
            ok = await client.get("/health")
            assert ok.status_code == 200
        blocked = await client.get("/health")
        assert blocked.status_code == 429
        assert blocked.headers.get("Retry-After") == "60"
        _assert_security_headers(blocked)
