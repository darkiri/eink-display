"""Concept A (800x480 Landscape) dashboard renderer including standalone no-data state.

Full typography, bundled fonts, 1-bit weather icons, and edge-case wrapping land
in Milestone 3; this module provides a clean, spec-compliant German layout for
Milestone 2 so the server can serve valid 96,000-byte frames immediately.
"""

from __future__ import annotations

from datetime import datetime
from zoneinfo import ZoneInfo

from app.models import DashboardState, Departure, WeatherDay
from app.renderer.canvas import DualPlaneCanvas, load_font

_WEEKDAYS_DE = ("Mo", "Di", "Mi", "Do", "Fr", "Sa", "So")
_MONTHS_DE = (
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


def _format_decimal(value: float, digits: int = 1) -> str:
    return f"{value:.{digits}f}".replace(".", ",")


def _format_date_de(dt: datetime) -> str:
    return f"{_WEEKDAYS_DE[dt.weekday()]}, {dt.day}. {_MONTHS_DE[dt.month - 1]}"


def _draw_battery_icon(
    canvas: DualPlaneCanvas,
    x: int,
    y: int,
    pct: int | None,
    *,
    is_low: bool,
) -> None:
    color = "red" if is_low else "black"
    canvas.rect(x, y, x + 26, y + 14, outline=color, width=2)
    canvas.rect(x + 27, y + 4, x + 29, y + 10, fill=color)
    if pct is None:
        return
    bars = 0 if pct <= 5 else 1 if pct < 30 else 2 if pct < 55 else 3 if pct < 80 else 4
    for idx in range(bars):
        bx0 = x + 4 + idx * 5
        canvas.rect(bx0, y + 4, bx0 + 3, y + 10, fill=color)


def _draw_status_bar(canvas: DualPlaneCanvas, state: DashboardState, local_now: datetime) -> None:
    font_meta = load_font(16)
    canvas.text((12, 16), _format_date_de(local_now), font=font_meta, color="black")

    stand_text = f"Stand: {local_now:%H:%M}"
    if state.is_offline:
        stand_label = f"! OFFLINE · {stand_text}"
        canvas.text((620, 16), stand_label, font=font_meta, color="red", anchor="ra")
    else:
        canvas.text((620, 16), stand_text, font=font_meta, color="black", anchor="ra")

    pct = state.battery_pct
    if pct is None:
        _draw_battery_icon(canvas, 650, 18, None, is_low=False)
        canvas.text((786, 16), "-- %", font=font_meta, color="black", anchor="ra")
    elif pct < 10:
        _draw_battery_icon(canvas, 636, 18, pct, is_low=True)
        canvas.text((786, 16), f"Akku laden! ({pct} %)", font=font_meta, color="red", anchor="ra")
    elif pct < 20:
        _draw_battery_icon(canvas, 690, 18, pct, is_low=True)
        canvas.text((786, 16), f"{pct} %", font=font_meta, color="red", anchor="ra")
    else:
        _draw_battery_icon(canvas, 690, 18, pct, is_low=False)
        canvas.text((786, 16), f"{pct} %", font=font_meta, color="black", anchor="ra")

    canvas.hline(12, 788, 44, thickness=2, color="black")


def _draw_climate_section(canvas: DualPlaneCanvas, state: DashboardState) -> None:
    font_hdr = load_font(16)
    font_sub = load_font(14)
    font_hero = load_font(64)
    font_rad = load_font(18)

    canvas.text((16, 54), "WOHNZIMMER", font=font_hdr, color="black")
    canvas.text((16, 74), "Raumtemperatur", font=font_sub, color="black")

    climate = state.climate
    if climate is None or climate.room_temperature_c is None:
        canvas.text((220, 118), "--,- °C", font=font_hero, color="black", anchor="mm")
    else:
        temp_str = f"{_format_decimal(climate.room_temperature_c, 1)} °C"
        canvas.text((220, 118), temp_str, font=font_hero, color="black", anchor="mm")

    # Dotted separator with HEIZKÖRPER label
    canvas.dotted_hline(16, 146, 166, color="black")
    canvas.text((220, 166), "HEIZKÖRPER", font=font_sub, color="black", anchor="mm")
    canvas.dotted_hline(294, 424, 166, color="black")

    if climate is None or not climate.radiators:
        canvas.text(
            (220, 208),
            "Keine Daten konfiguriert",
            font=font_hdr,
            color="black",
            anchor="mm",
        )
        return

    col_width = 136
    for idx, rad in enumerate(climate.radiators[:3]):
        cx = 16 + idx * col_width + col_width // 2
        canvas.text((cx, 188), rad.name[:12], font=font_sub, color="black", anchor="mt")
        temp_label = "--,- °C" if rad.temperature_c is None else f"{_format_decimal(rad.temperature_c, 1)} °C"
        canvas.text((cx, 206), temp_label, font=font_rad, color="black", anchor="mt")
        if rad.humidity_pct is None:
            canvas.text((cx, 228), "-- %", font=font_sub, color="black", anchor="mt")
        else:
            hum_color = "red" if rad.is_humidity_alert else "black"
            canvas.text(
                (cx, 228),
                f"{round(rad.humidity_pct)} %",
                font=font_sub,
                color=hum_color,
                anchor="mt",
            )


def _draw_departure_row(
    canvas: DualPlaneCanvas,
    dep: Departure,
    y: int,
    tz: ZoneInfo,
) -> None:
    font_time = load_font(22)
    font_dest = load_font(18)
    font_delay = load_font(18)

    local_sched = dep.scheduled_time.astimezone(tz)
    time_text = f"{local_sched:%H:%M}"
    canvas.text((18, y), time_text, font=font_time, color="black", strikethrough=dep.cancelled)

    if dep.cancelled:
        canvas.text((104, y + 3), "Fällt aus", font=font_delay, color="red")
    elif dep.delay_minutes > 0:
        delay_color = "red" if dep.is_significant_delay else "black"
        canvas.text((108, y + 3), f"+{dep.delay_minutes}", font=font_delay, color=delay_color)

    dest_text = f"nur {dep.destination}" if dep.is_early_termination else dep.destination
    dest_color = "red" if dep.is_early_termination else "black"
    canvas.text((196, y + 3), dest_text[:18], font=font_dest, color=dest_color)

    if dep.platform_changed and dep.platform:
        canvas.text((424, y + 3), f"Gl. {dep.platform}", font=font_delay, color="red", anchor="ra")


def _draw_sbahn_section(canvas: DualPlaneCanvas, state: DashboardState, tz: ZoneInfo) -> None:
    font_badge = load_font(16)
    font_hdr = load_font(18)
    font_body = load_font(16)
    font_disrupt = load_font(14)

    badge_w = canvas.pill(16, 260, "S8", font_badge, fill="black", text_color="white")
    canvas.text((16 + badge_w + 10, 262), "Neugilching → München", font=font_hdr, color="black")

    if state.sbahn_fetched_at is None and not state.departures and not state.sbahn_is_betriebsruhe:
        canvas.text(
            (220, 360),
            "Keine Daten konfiguriert",
            font=font_body,
            color="black",
            anchor="mm",
        )
        return

    if state.is_sbahn_stale(state.rendered_at):
        stale_time = (
            f"{state.sbahn_fetched_at.astimezone(tz):%H:%M}"
            if state.sbahn_fetched_at is not None
            else "--:--"
        )
        canvas.text(
            (220, 360),
            f"S-Bahn-Daten veraltet ({stale_time})",
            font=font_body,
            color="red",
            anchor="mm",
        )
        return

    if state.sbahn_is_betriebsruhe:
        canvas.text((220, 344), "Betriebsruhe", font=load_font(22), color="black", anchor="mm")
        if state.sbahn_next_morning is not None:
            first_t = state.sbahn_next_morning.scheduled_time.astimezone(tz)
            canvas.text(
                (220, 376),
                f"Nächste S8: {first_t:%H:%M} → {state.sbahn_next_morning.destination}",
                font=font_body,
                color="black",
                anchor="mm",
            )
        return

    for idx, dep in enumerate(state.departures[:3]):
        _draw_departure_row(canvas, dep, 304 + idx * 36, tz)

    if state.sbahn_disruption:
        canvas.rect(16, 418, 19, 464, fill="red")
        canvas.text((28, 420), f"STÖRUNG: {state.sbahn_disruption[:48]}", font=font_disrupt, color="black")


def _draw_weather_card(
    canvas: DualPlaneCanvas,
    y_top: int,
    pill_label: str,
    *,
    is_today: bool,
    day: WeatherDay | None,
) -> None:
    font_pill = load_font(14)
    font_cond = load_font(16)
    font_temp = load_font(34)
    font_metric = load_font(16)

    if is_today:
        badge_w = canvas.pill(448, y_top + 6, pill_label, font_pill, fill="black", text_color="white")
    else:
        badge_w = canvas.pill(
            448,
            y_top + 6,
            pill_label,
            font_pill,
            fill="white",
            outline="black",
            text_color="black",
        )

    if day is None:
        canvas.text((448, y_top + 68), "--° / --°", font=font_temp, color="black")
        canvas.text((448, y_top + 124), "Keine Daten konfiguriert", font=font_metric, color="black")
        return

    canvas.text((448 + badge_w + 10, y_top + 9), day.condition_label_de[:18], font=font_cond, color="black")
    temp_str = f"{round(day.temp_max_c)}° / {round(day.temp_min_c)}°"
    canvas.text((448, y_top + 56), temp_str, font=font_temp, color="black")

    rain_pct = f"{day.precipitation_probability_pct} %" if day.precipitation_probability_pct is not None else "-- %"
    rain_line = f"Regen: {rain_pct} · {_format_decimal(day.precipitation_mm, 1)} mm"
    canvas.text((448, y_top + 112), rain_line, font=font_metric, color="black")

    wind = "--" if day.wind_speed_kmh is None else f"{round(day.wind_speed_kmh)}"
    gust = ""
    if day.wind_gust_kmh is not None and (day.wind_speed_kmh is None or day.wind_gust_kmh >= 35):
        gust = f" (Böen {round(day.wind_gust_kmh)})"
    canvas.text((448, y_top + 138), f"Wind: {wind} km/h{gust}", font=font_metric, color="black")

    sun = "--" if day.sunshine_hours is None else _format_decimal(day.sunshine_hours, 1)
    canvas.text((448, y_top + 164), f"Sonne: {sun} Std.", font=font_metric, color="black")


def render_dashboard(
    state: DashboardState,
    *,
    tz_name: str = "Europe/Berlin",
) -> DualPlaneCanvas:
    """Render ``state`` onto an 800x480 dual-plane 1-bit canvas."""
    tz = ZoneInfo(tz_name)
    local_now = state.rendered_at.astimezone(tz)
    canvas = DualPlaneCanvas()

    _draw_status_bar(canvas, state, local_now)
    canvas.vline(436, 46, 468, thickness=2, color="black")

    _draw_climate_section(canvas, state)
    canvas.hline(12, 428, 248, thickness=2, color="black")
    _draw_sbahn_section(canvas, state, tz)

    if state.weather_warning is not None and state.weather_warning.level > 0:
        lvl = state.weather_warning.level
        headline = state.weather_warning.headline[:36]
        if lvl >= 3:
            canvas.rect(444, 52, 788, 86, fill="red")
            canvas.text((454, 60), f"! UNWETTER: {headline}", font=load_font(14), color="white")
        else:
            canvas.rect(444, 52, 788, 86, fill="white", outline="red" if lvl == 2 else "black", width=2)
            canvas.text((454, 60), f"! WARNUNG: {headline}", font=load_font(14), color="red")
        _draw_weather_card(canvas, 92, "HEUTE", is_today=True, day=state.weather_today)
        canvas.hline(444, 788, 276, thickness=1, color="black")
        _draw_weather_card(canvas, 282, "MORGEN", is_today=False, day=state.weather_tomorrow)
    else:
        _draw_weather_card(canvas, 50, "HEUTE", is_today=True, day=state.weather_today)
        canvas.hline(444, 788, 259, thickness=1, color="black")
        _draw_weather_card(canvas, 264, "MORGEN", is_today=False, day=state.weather_tomorrow)

    return canvas
