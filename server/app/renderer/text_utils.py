"""German DIN 5008 formatters, S-Bahn text cleanup, and pixel-exact wrapping."""

from __future__ import annotations

import re
from datetime import date, datetime

from PIL import ImageFont

WEEKDAYS_DE: tuple[str, ...] = ("Mo", "Di", "Mi", "Do", "Fr", "Sa", "So")
MONTHS_DE: tuple[str, ...] = (
    "Jan",
    "Feb",
    "Mär",
    "Apr",
    "Mai",
    "Jun",
    "Jul",
    "Aug",
    "Sep",
    "Okt",
    "Nov",
    "Dez",
)

_BOILERPLATE_PREFIXES = (
    re.compile(r"^sehr\s+geehrte\s+fahrgäste[,:!\s-]*", re.IGNORECASE),
    re.compile(r"^liebe\s+fahrgäste[,:!\s-]*", re.IGNORECASE),
    re.compile(r"^s-bahn\s+münchen[:\s-]*", re.IGNORECASE),
    re.compile(r"^aktuelle\s+betriebslage[:\s-]*", re.IGNORECASE),
    re.compile(r"^störung[:\s-]*", re.IGNORECASE),
)

_ABBREVIATIONS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"\bSchienenersatzverkehr\b", re.IGNORECASE), "SEV"),
    (re.compile(r"\bHauptbahnhof\b", re.IGNORECASE), "Hbf"),
    (re.compile(r"\bOstbahnhof\b", re.IGNORECASE), "Ostbf"),
    (re.compile(r"\bMinuten\b", re.IGNORECASE), "Min."),
    (re.compile(r"\bteilweise\b", re.IGNORECASE), "tlw."),
    (re.compile(r"\bvoraussichtlich\b", re.IGNORECASE), "vorauss."),
    (re.compile(r"\bzwischen\b", re.IGNORECASE), "zw."),
    (re.compile(r"\bRichtung\b", re.IGNORECASE), "Ri."),
)

_DEST_REWRITES: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"^(?:München\s+)?Flughafen(?:\s+München)?(?:\s+Terminal)?$", re.IGNORECASE), "Flughafen"),
    (re.compile(r"^Flughafen\s+München.*$", re.IGNORECASE), "Flughafen"),
    (re.compile(r"^München\s+Ost(?:bahnhof)?$", re.IGNORECASE), "Ostbahnhof"),
    (re.compile(r"^München\s+Hbf(?:\s*\(.*\))?$", re.IGNORECASE), "München Hbf"),
    (re.compile(r"^München[-\s]+Pasing$", re.IGNORECASE), "Pasing"),
    (re.compile(r"^München[-\s]+Leuchtenbergring$", re.IGNORECASE), "Leuchtenbergring"),
    (re.compile(r"^München[-\s]+Johanneskirchen$", re.IGNORECASE), "Johanneskirchen"),
    (re.compile(r"^Germering[-\s]+Unterpfaffenhofen$", re.IGNORECASE), "Germering-U."),
)

_SHORT_TERMINUS: dict[str, str] = {
    "Ostbahnhof": "Ostbf",
    "München Hbf": "Hbf",
    "Leuchtenbergring": "Leuchtenb.",
    "Johanneskirchen": "Johannesk.",
}


def format_decimal_de(value: float, digits: int = 1) -> str:
    """Format a float using German DIN 5008 decimal comma."""
    return f"{value:.{digits}f}".replace(".", ",")


def format_temp_de(value: float | None, digits: int = 1) -> str:
    """Format temperature in DIN 5008 style (e.g., ``21,4 °C``)."""
    if value is None:
        return "--,- °C" if digits > 0 else "-- °C"
    return f"{format_decimal_de(value, digits)} °C"


def format_date_de(dt: datetime) -> str:
    """Format a German short date (e.g., ``Di, 23. Dez``)."""
    return f"{WEEKDAYS_DE[dt.weekday()]}, {dt.day}. {MONTHS_DE[dt.month - 1]}"


def weekday_short_de(d: date) -> str:
    """Return 2-letter German weekday abbreviation (``Mo``..``So``)."""
    return WEEKDAYS_DE[d.weekday()]


def format_rain_de(prob_pct: int | None, mm: float) -> str:
    """Format DWD precipitation probability and volume."""
    if prob_pct == 0 and mm < 0.05:
        return "0 %"
    if prob_pct is None:
        return f"{format_decimal_de(mm, 1)} mm"
    pct_str = f"{prob_pct} %"
    if mm < 0.05:
        return pct_str
    return f"{pct_str} · {format_decimal_de(mm, 1)} mm"


def format_wind_de(speed_kmh: float | None, gust_kmh: float | None) -> str:
    """Format sustained wind speed and optional significant gusts."""
    if speed_kmh is None:
        return "-- km/h"
    base = f"{round(speed_kmh)} km/h"
    if gust_kmh is not None and (gust_kmh >= 35.0 or gust_kmh >= speed_kmh + 15.0):
        return f"{base} (Böen {round(gust_kmh)})"
    return base


def format_sun_de(hours: float | None) -> str:
    """Format sunshine duration in German DIN 5008 style."""
    if hours is None:
        return "-- Std."
    return f"{format_decimal_de(hours, 1)} Std."


_RADIATOR_LEADING_STRIP = (
    re.compile(r"^wohnzimmer[\s:-]+", re.IGNORECASE),
    re.compile(r"^(?:smart\s+radiator\s+thermostat|heizkörperthermostat|heizkörper|thermostat)[\s:-]+", re.IGNORECASE),
)
_RADIATOR_TRAILING_STRIP = re.compile(
    r"[\s:-]+(?:temperatur|temperature|luftfeuchtigkeit|feuchtigkeit|humidity)$",
    re.IGNORECASE,
)


def shorten_radiator_label_de(name: str) -> str:
    """Strip redundant room/device/metric words from HA friendly_names for narrow columns.

    Preserves a readable qualifier (e.g. ``Thermostat X``) if stripping all device
    words would leave fewer than 3 characters.
    """
    cleaned = " ".join(name.split()).strip()
    if not cleaned:
        return cleaned

    cleaned = _RADIATOR_TRAILING_STRIP.sub("", cleaned).strip()
    without_room = _RADIATOR_LEADING_STRIP[0].sub("", cleaned).strip()
    if without_room:
        cleaned = without_room

    without_device = _RADIATOR_LEADING_STRIP[1].sub("", cleaned).strip()
    if len(without_device) >= 3:
        cleaned = without_device
    elif without_device:
        # Keep short device prefix like "Thermostat X" instead of a bare "X"
        cleaned = re.sub(r"^smart\s+radiator\s+", "", cleaned, flags=re.IGNORECASE).strip()

    return cleaned


def normalize_destination_de(destination: str, *, short_for_early_end: bool = False) -> str:
    """Shorten verbose Munich S-Bahn station names for single-line e-ink display."""
    cleaned = destination.strip()
    for pattern, replacement in _DEST_REWRITES:
        if pattern.match(cleaned):
            cleaned = replacement
            break
    if short_for_early_end:
        cleaned = _SHORT_TERMINUS.get(cleaned, cleaned)
        return f"nur {cleaned}"
    return cleaned


_DWD_HEADLINE_PREFIX = re.compile(
    r"^(?:amtliche\s+(?:unwetter)?warnung|vorabinformation(?:\s+unwetter)?)(?:\s+vor)?\s+",
    re.IGNORECASE,
)


def clean_dwd_warning_headline(headline: str) -> str:
    """Strip redundant DWD headline prefixes (e.g. 'Amtliche WARNUNG vor ') for compact banners."""
    cleaned = " ".join(headline.split()).strip()
    if not cleaned:
        return cleaned
    stripped = _DWD_HEADLINE_PREFIX.sub("", cleaned).strip()
    return stripped or cleaned


def clean_disruption_text(text: str) -> str:
    """Strip commuter boilerplate prefixes and apply natural German abbreviations."""
    cleaned = " ".join(text.split())
    changed = True
    while changed:
        changed = False
        for prefix in _BOILERPLATE_PREFIXES:
            updated = prefix.sub("", cleaned).strip()
            if updated != cleaned:
                cleaned = updated
                changed = True

    for pattern, replacement in _ABBREVIATIONS:
        cleaned = pattern.sub(replacement, cleaned)

    cleaned = re.sub(r"\.\.(?!\.)", ".", cleaned)
    return " ".join(cleaned.split())


def text_width(text: str, font: ImageFont.FreeTypeFont) -> int:
    """Return exact rendered pixel width of ``text`` in ``font``."""
    if not text:
        return 0
    bbox = font.getbbox(text)
    return int(bbox[2] - bbox[0])


def truncate_to_width(text: str, font: ImageFont.FreeTypeFont, max_width: int) -> str:
    """Truncate ``text`` cleanly with ``…`` so it never exceeds ``max_width`` px."""
    if text_width(text, font) <= max_width:
        return text
    ellipsis = "…"
    if text_width(ellipsis, font) > max_width:
        return ""
    lo, hi = 0, len(text)
    while lo < hi:
        mid = (lo + hi + 1) // 2
        candidate = text[:mid].rstrip() + ellipsis
        if text_width(candidate, font) <= max_width:
            lo = mid
        else:
            hi = mid - 1
    return text[:lo].rstrip() + ellipsis


def wrap_text_to_width(
    text: str,
    font: ImageFont.FreeTypeFont,
    max_width: int,
    max_lines: int,
) -> list[str]:
    """Wrap ``text`` into at most ``max_lines`` lines fitting within ``max_width`` px."""
    if max_lines <= 0 or not text.strip():
        return []

    words = text.split()
    lines: list[str] = []
    current = ""
    idx = 0

    while idx < len(words):
        word = words[idx]
        candidate = word if not current else f"{current} {word}"
        if text_width(candidate, font) <= max_width:
            current = candidate
            idx += 1
            continue

        if current:
            lines.append(current)
            current = ""
            if len(lines) == max_lines:
                remaining = " ".join(words[idx:])
                lines[-1] = truncate_to_width(f"{lines[-1]} {remaining}", font, max_width)
                return lines
        else:
            # Single word exceeds max_width: hard-truncate it onto this line.
            lines.append(truncate_to_width(word, font, max_width))
            idx += 1
            if len(lines) == max_lines:
                return lines

    if current and len(lines) < max_lines:
        lines.append(current)

    return lines
