"""Async DB OpenBoards API v1 client for Munich S-Bahn S8 at Neugilching.

Sole S-Bahn data source (no fallback APIs per DESIGN.md §4.2). Enforces
verified HTTPS (TLS 1.2+), eastbound direction filtering without hardcoded
destination whitelists or Gleis-2-only rules, early-termination & platform-change
detection, and passenger disruption deduplication.
"""

from __future__ import annotations

import re
import ssl
from datetime import datetime, timedelta, timezone
from typing import Any
from zoneinfo import ZoneInfo

import httpx
from pydantic import BaseModel, ConfigDict

from app.models import Departure, sanitize_text

REGULAR_EASTBOUND_PLATFORM = "2"

# Known eastbound S8 stops after Neugilching (EVA 8004249) toward Munich / Airport
_EASTBOUND_STOP_TOKENS: tuple[str, ...] = (
    "gilching-argelsried",
    "germering-unterpfaffenhofen",
    "germering",
    "harthaus",
    "freiham",
    "neuaubing",
    "westkreuz",
    "pasing",
    "laim",
    "hirschgarten",
    "donnersbergerbrücke",
    "donnersbergerbruecke",
    "hackerbrücke",
    "hackerbruecke",
    "münchen hbf",
    "muenchen hbf",
    "hauptbahnhof",
    "karlsplatz",
    "stachus",
    "marienplatz",
    "isartor",
    "rosenheimer platz",
    "ostbahnhof",
    "münchen ost",
    "muenchen ost",
    "leuchtenbergring",
    "daglfing",
    "englschalking",
    "johanneskirchen",
    "unterföhring",
    "unterfoehring",
    "ismaning",
    "hallbergmoos",
    "flughafen",
)

# Westbound S8 stops after Neugilching toward Herrsching (always excluded)
_WESTBOUND_STOP_TOKENS: tuple[str, ...] = (
    "weßling",
    "wessling",
    "steinebach",
    "seefeld-hechendorf",
    "herrsching",
)

_S8_LINE_RE = re.compile(r"^s\s*8$", re.IGNORECASE)


class SBahnBoardSnapshot(BaseModel):
    """Normalized eastbound S8 snapshot parsed from DB OpenBoards API v1."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    departures: tuple[Departure, ...] = ()
    disruption: str | None = None
    is_betriebsruhe: bool = False
    next_morning: Departure | None = None
    fetched_at: datetime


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


def _extract_name(obj: Any) -> str | None:
    if isinstance(obj, str):
        cleaned = obj.strip()
        return cleaned or None
    if isinstance(obj, dict):
        for key in ("name", "displayName", "label", "shortName"):
            val = obj.get(key)
            if isinstance(val, str) and val.strip():
                return val.strip()
        stop_place = obj.get("stopPlace")
        if isinstance(stop_place, dict):
            return _extract_name(stop_place)
    return None


def _extract_platform(raw: Any) -> str | None:
    if isinstance(raw, (int, float)):
        return str(int(raw))
    if isinstance(raw, str):
        cleaned = raw.strip()
        return cleaned or None
    if isinstance(raw, dict):
        for key in ("name", "platform", "track", "label"):
            val = raw.get(key)
            if isinstance(val, (str, int)):
                cleaned = str(val).strip()
                if cleaned:
                    return cleaned
    return None


def _normalize_line(item: dict[str, Any]) -> str | None:
    transport = item.get("transport")
    if not isinstance(transport, dict):
        journey = item.get("journey")
        transport = journey.get("transport") if isinstance(journey, dict) else {}
    if not isinstance(transport, dict):
        transport = {}

    raw_line = (
        transport.get("line")
        or transport.get("label")
        or transport.get("name")
        or item.get("line")
    )
    category = str(transport.get("category") or item.get("category") or "").strip().upper()

    if isinstance(raw_line, str) and raw_line.strip():
        candidate = " ".join(raw_line.split())
        if _S8_LINE_RE.match(candidate):
            return "S8"
        if candidate == "8" and category in {"S", "S-BAHN", "CITY_TRAIN"}:
            return "S8"
        return candidate
    if isinstance(raw_line, int) and raw_line == 8 and category in {"S", "S-BAHN", "CITY_TRAIN"}:
        return "S8"
    return None


def _is_stop_canceled(stop: Any) -> bool:
    if not isinstance(stop, dict):
        return False
    if bool(stop.get("canceled") or stop.get("cancelled") or stop.get("isCanceled")):
        return True
    status = str(stop.get("status") or "").strip().upper()
    return status in {"CANCELED", "CANCELLED"}


def _extract_via_stops(item: dict[str, Any]) -> list[tuple[str, bool]]:
    """Return ordered list of ``(stop_name, is_canceled)`` from ``viaStops``."""
    raw_via = item.get("viaStops")
    if not isinstance(raw_via, list):
        transport = item.get("transport")
        raw_via = transport.get("viaStops") if isinstance(transport, dict) else None
    if not isinstance(raw_via, list):
        return []

    stops: list[tuple[str, bool]] = []
    for entry in raw_via:
        name = _extract_name(entry)
        if name:
            stops.append((name, _is_stop_canceled(entry)))
    return stops


def _matches_any_token(text: str, tokens: tuple[str, ...]) -> bool:
    lowered = text.casefold()
    return any(tok in lowered for tok in tokens)


def _is_eastbound_s8(
    via_stops: list[tuple[str, bool]],
    destination: str | None,
    planned_destination: str | None,
) -> bool:
    """Classify direction via intermediate stops & destination (never platform-only)."""
    candidates: list[str] = [name for name, _ in via_stops]
    if destination:
        candidates.append(destination)
    if planned_destination:
        candidates.append(planned_destination)

    # First check explicit westbound tokens (reject Herrsching-bound trains)
    if any(_matches_any_token(name, _WESTBOUND_STOP_TOKENS) for name in candidates):
        return False

    # Confirm at least one eastbound stop or destination token is present
    return any(_matches_any_token(name, _EASTBOUND_STOP_TOKENS) for name in candidates)


def _extract_message_texts(container: Any) -> list[str]:
    """Extract German passenger disruption/delay strings from OpenBoards fields."""
    if not isinstance(container, dict):
        return []

    texts: list[str] = []
    for field in ("disruptions", "disruptionCommunication", "messages", "remarks", "himMessages"):
        entries = container.get(field)
        if isinstance(entries, dict):
            entries = [entries]
        if not isinstance(entries, list):
            continue
        for entry in entries:
            if isinstance(entry, str):
                cleaned = sanitize_text(entry, max_length=240)
                if cleaned:
                    texts.append(cleaned)
                continue
            if not isinstance(entry, dict):
                continue
            # Prefer German text when a language field is present
            lang = str(entry.get("language") or entry.get("lang") or "").strip().lower()
            if lang and lang not in {"de", "deu", "de-de"}:
                continue
            for text_key in ("text", "message", "summary", "headline", "description"):
                val = entry.get(text_key)
                if isinstance(val, str) and val.strip():
                    cleaned = sanitize_text(val, max_length=240)
                    if cleaned:
                        texts.append(cleaned)
                    break
                if isinstance(val, dict):
                    de_val = val.get("deu") or val.get("de") or next(iter(val.values()), None)
                    if isinstance(de_val, str) and de_val.strip():
                        cleaned = sanitize_text(de_val, max_length=240)
                        if cleaned:
                            texts.append(cleaned)
                        break
    return texts


def _dedupe_messages(messages: list[str]) -> str | None:
    seen: set[str] = set()
    unique: list[str] = []
    for msg in messages:
        key = msg.casefold()
        if key and key not in seen:
            seen.add(key)
            unique.append(msg)
    if not unique:
        return None
    return sanitize_text(" · ".join(unique[:2]), max_length=300)


def parse_openboards_response(
    payload: dict[str, Any],
    *,
    now: datetime,
    tz: ZoneInfo,
    max_departures: int = 3,
) -> SBahnBoardSnapshot:
    """Parse a DB OpenBoards API v1 ``/departures`` JSON payload for Neugilching S8."""
    raw_items = payload.get("departures")
    if not isinstance(raw_items, list):
        raw_items = payload.get("entries")
    if not isinstance(raw_items, list):
        raw_items = []

    disruption_messages: list[str] = _extract_message_texts(payload)
    matched: list[Departure] = []
    cutoff = now - timedelta(seconds=30)

    for item in raw_items:
        if not isinstance(item, dict):
            continue

        line = _normalize_line(item)
        if line != "S8":
            continue

        sched_dt = _parse_iso_dt(item.get("timeSchedule") or item.get("scheduledTime"))
        if sched_dt is None:
            continue
        forecast_dt = _parse_iso_dt(item.get("timeForecast") or item.get("forecastTime"))

        cancelled = bool(
            item.get("canceled")
            or item.get("cancelled")
            or item.get("isCanceled")
            or str(item.get("status") or "").strip().upper() in {"CANCELED", "CANCELLED"}
            or str(item.get("journeyStatus") or "").strip().upper() in {"CANCELED", "CANCELLED"}
        )

        effective_dt = forecast_dt or sched_dt
        if effective_dt < cutoff:
            continue

        transport = item.get("transport") if isinstance(item.get("transport"), dict) else {}
        via_stops = _extract_via_stops(item)

        actual_dest = (
            _extract_name(transport.get("destination"))
            or _extract_name(item.get("destination"))
            or _extract_name(transport.get("direction"))
            or _extract_name(item.get("direction"))
        )
        planned_dest = (
            _extract_name(transport.get("destinationSchedule"))
            or _extract_name(item.get("destinationSchedule"))
            or _extract_name(item.get("plannedDestination"))
        )

        if not actual_dest and via_stops:
            active_stops = [name for name, is_canc in via_stops if not is_canc]
            actual_dest = active_stops[-1] if active_stops else via_stops[-1][0]

        if not _is_eastbound_s8(via_stops, actual_dest, planned_dest):
            continue

        # Early-termination detection via skipped trailing viaStops or altered destination
        is_early_termination = False
        if via_stops and not cancelled:
            # Find last non-cancelled via-stop; if trailing stops after it are cancelled,
            # the train terminates early at that last active stop.
            last_active_idx = -1
            for idx, (_, is_canc) in enumerate(via_stops):
                if not is_canc:
                    last_active_idx = idx
            has_cancelled_tail = 0 <= last_active_idx < (len(via_stops) - 1)
            if has_cancelled_tail:
                is_early_termination = True
                if planned_dest is None:
                    planned_dest = actual_dest or via_stops[-1][0]
                actual_dest = via_stops[last_active_idx][0]

        if (
            planned_dest
            and actual_dest
            and planned_dest.casefold() != actual_dest.casefold()
        ):
            is_early_termination = True

        if not actual_dest:
            actual_dest = "München"

        platform_sched = _extract_platform(
            item.get("platformSchedule") or item.get("scheduledPlatform")
        )
        platform_actual = (
            _extract_platform(item.get("platform") or item.get("platformForecast"))
            or platform_sched
        )
        platform_changed = False
        if platform_actual is not None:
            if platform_sched is not None and platform_actual != platform_sched:
                platform_changed = True
            elif platform_actual != REGULAR_EASTBOUND_PLATFORM:
                platform_changed = True

        delay_minutes = 0
        if forecast_dt is not None:
            delta_min = round((forecast_dt - sched_dt).total_seconds() / 60.0)
            delay_minutes = max(0, int(delta_min))

        matched.append(
            Departure(
                line="S8",
                scheduled_time=sched_dt,
                forecast_time=forecast_dt,
                delay_minutes=delay_minutes,
                destination=actual_dest,
                planned_destination=planned_dest,
                is_early_termination=is_early_termination,
                cancelled=cancelled,
                platform=platform_actual,
                platform_changed=platform_changed,
            )
        )
        disruption_messages.extend(_extract_message_texts(item))

    matched.sort(key=lambda dep: dep.scheduled_time)
    disruption = _dedupe_messages(disruption_messages)

    # Nighttime Betriebsruhe detection (00:30–05:00 local when no S8 departs within 2 h)
    local_now = now.astimezone(tz)
    in_night_gap = (local_now.hour == 0 and local_now.minute >= 30) or (1 <= local_now.hour < 5)
    near_term = [dep for dep in matched if (dep.effective_time - now) <= timedelta(hours=2)]

    if in_night_gap and not near_term:
        return SBahnBoardSnapshot(
            departures=(),
            disruption=disruption,
            is_betriebsruhe=True,
            next_morning=matched[0] if matched else None,
            fetched_at=now,
        )

    return SBahnBoardSnapshot(
        departures=tuple(matched[:max_departures]),
        disruption=disruption,
        is_betriebsruhe=False,
        next_morning=None,
        fetched_at=now,
    )


def _create_tls12_context() -> ssl.SSLContext:
    ctx = ssl.create_default_context()
    ctx.minimum_version = ssl.TLSVersion.TLSv1_2
    return ctx


class DBOpenBoardsClient:
    """Async verified-HTTPS client for Deutsche Bahn OpenBoards API v1."""

    def __init__(
        self,
        *,
        url: str,
        client_id: str,
        api_key: str,
        eva_number: str = "8004249",
        tz_name: str = "Europe/Berlin",
        transport: httpx.AsyncBaseTransport | None = None,
        timeout_seconds: float = 10.0,
    ) -> None:
        if not url.startswith("https://"):
            raise ValueError("DB OpenBoards URL must use https://")
        self._url = url
        self._eva_number = eva_number
        self._tz = ZoneInfo(tz_name)
        self._client = httpx.AsyncClient(
            headers={
                "DB-Client-Id": client_id,
                "DB-Api-Key": api_key,
                "Accept": "application/json",
                "Content-Type": "application/json",
            },
            verify=_create_tls12_context(),
            timeout=timeout_seconds,
            transport=transport,
        )

    async def aclose(self) -> None:
        await self._client.aclose()

    def build_request_body(self, now: datetime) -> dict[str, Any]:
        """Build the OpenBoards API v1 POST ``/departures`` request body."""
        start_utc = now.astimezone(timezone.utc)
        end_utc = start_utc + timedelta(hours=4)
        return {
            "stopPlaceOrStation": {"evaNumbers": [self._eva_number]},
            "timeWindow": {
                "timeStart": start_utc.strftime("%Y-%m-%dT%H:%M:%SZ"),
                "timeEnd": end_utc.strftime("%Y-%m-%dT%H:%M:%SZ"),
            },
            "transportTypes": ["CITY_TRAIN"],
            "noCancellations": False,
            "maxViaStops": 10,
            "sortBy": "TIME_SCHEDULE",
            "languages": ["deu"],
        }

    async def fetch_departures(self, now: datetime) -> SBahnBoardSnapshot:
        """Fetch and filter upcoming eastbound S8 departures from DB OpenBoards v1."""
        resp = await self._client.post(self._url, json=self.build_request_body(now))
        resp.raise_for_status()
        payload = resp.json()
        if not isinstance(payload, dict):
            raise ValueError("Unexpected DB OpenBoards JSON payload")
        return parse_openboards_response(payload, now=now, tz=self._tz)
