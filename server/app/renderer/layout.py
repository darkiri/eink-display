"""Full Concept A (800x480 Landscape) 3-color German e-ink dashboard renderer."""

from __future__ import annotations

from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from app.models import ClimateData, DashboardState, Departure, WeatherDay, WeatherWarning
from app.renderer.canvas import DualPlaneCanvas, load_font
from app.renderer.icons import load_icon
from app.renderer.text_utils import (
    clean_disruption_text,
    clean_dwd_warning_headline,
    format_date_de,
    format_rain_de,
    format_sun_de,
    format_temp_de,
    format_wind_de,
    normalize_destination_de,
    shorten_radiator_label_de,
    text_width,
    truncate_to_width,
    weekday_short_de,
    wrap_text_to_width,
)

# Layout constants (DESIGN.md §5.1)
MARGIN = 12
RIGHT_EDGE = 788
LEFT_COL_X0 = 12
LEFT_COL_X1 = 428
LEFT_COL_CX = (LEFT_COL_X0 + LEFT_COL_X1) // 2  # 220
DIVIDER_X = 436
RIGHT_COL_X0 = 444
RIGHT_COL_X1 = 788


def _draw_battery_icon(
    canvas: DualPlaneCanvas,
    x: int,
    y: int,
    pct: int | None,
    *,
    is_low: bool,
) -> None:
    color = "red" if is_low else "black"
    canvas.rect(x, y, x + 26, y + 13, outline=color, width=2)
    canvas.rect(x + 27, y + 4, x + 29, y + 9, fill=color)
    if pct is None:
        return
    bars = 0 if pct <= 5 else 1 if pct < 30 else 2 if pct < 55 else 3 if pct < 80 else 4
    for idx in range(bars):
        bx0 = x + 4 + idx * 5
        canvas.rect(bx0, y + 4, bx0 + 3, y + 9, fill=color)


def _draw_status_bar(canvas: DualPlaneCanvas, state: DashboardState, local_now: datetime) -> None:
    font_date = load_font(17, "bold")
    font_meta = load_font(15, "medium")
    font_alert = load_font(15, "bold")

    canvas.text((MARGIN, 16), format_date_de(local_now), font=font_date, color="black")

    # Right-aligned battery block
    pct = state.battery_pct
    if pct is None:
        batt_text = "-- %"
        batt_w = text_width(batt_text, font_meta)
        batt_icon_x = RIGHT_EDGE - batt_w - 36
        _draw_battery_icon(canvas, batt_icon_x, 20, None, is_low=False)
        canvas.text((RIGHT_EDGE, 18), batt_text, font=font_meta, color="black", anchor="ra")
        left_of_batt = batt_icon_x - 18
    elif pct < 10:
        batt_text = f"Akku laden! ({pct} %)"
        batt_w = text_width(batt_text, font_alert)
        warn_icon, _ = load_icon("ui_warning")
        warn_x = RIGHT_EDGE - batt_w - 24
        canvas.paste_mask((warn_x, 18), warn_icon, color="red")
        canvas.text((RIGHT_EDGE, 18), batt_text, font=font_alert, color="red", anchor="ra")
        left_of_batt = warn_x - 16
    elif pct < 20:
        batt_text = f"{pct} %"
        batt_w = text_width(batt_text, font_alert)
        batt_icon_x = RIGHT_EDGE - batt_w - 36
        _draw_battery_icon(canvas, batt_icon_x, 20, pct, is_low=True)
        canvas.text((RIGHT_EDGE, 18), batt_text, font=font_alert, color="red", anchor="ra")
        left_of_batt = batt_icon_x - 18
    else:
        batt_text = f"{pct} %"
        batt_w = text_width(batt_text, font_meta)
        batt_icon_x = RIGHT_EDGE - batt_w - 36
        _draw_battery_icon(canvas, batt_icon_x, 20, pct, is_low=False)
        canvas.text((RIGHT_EDGE, 18), batt_text, font=font_meta, color="black", anchor="ra")
        left_of_batt = batt_icon_x - 18

    stand_text = f"Stand: {local_now:%H:%M}"
    if state.is_offline:
        offline_text = f"OFFLINE · {stand_text}"
        off_w = text_width(offline_text, font_alert)
        wifi_icon, _ = load_icon("ui_wifi_off")
        canvas.paste_mask((left_of_batt - off_w - 24, 19), wifi_icon, color="red")
        canvas.text((left_of_batt, 18), offline_text, font=font_alert, color="red", anchor="ra")
    else:
        canvas.text((left_of_batt, 18), stand_text, font=font_meta, color="black", anchor="ra")

    canvas.hline(MARGIN, RIGHT_EDGE, 44, thickness=2, color="black")


def _effective_room_temperature(climate: ClimateData | None) -> float | None:
    """Return main room temperature, or average across available radiators as fallback."""
    if climate is None:
        return None
    if climate.room_temperature_c is not None:
        return climate.room_temperature_c
    radiator_temps = [r.temperature_c for r in climate.radiators if r.temperature_c is not None]
    if not radiator_temps:
        return None
    return sum(radiator_temps) / len(radiator_temps)


def _draw_climate_section(canvas: DualPlaneCanvas, state: DashboardState) -> None:
    font_hdr = load_font(15, "bold")
    font_sub = load_font(14, "regular")
    font_hero = load_font(66, "bold")
    font_micro = load_font(14, "bold")
    font_rad_name = load_font(15, "medium")
    font_rad_temp = load_font(18, "bold")
    font_rad_hum = load_font(15, "medium")

    canvas.text((16, 52), "WOHNZIMMER", font=font_hdr, color="black")
    canvas.text((16, 70), "Raumtemperatur", font=font_sub, color="black")

    climate = state.climate
    room_temp_str = format_temp_de(_effective_room_temperature(climate), digits=1)
    canvas.text((LEFT_COL_CX, 118), room_temp_str, font=font_hero, color="black", anchor="mm")

    # 1 px dotted separator with [radiator] HEIZKÖRPER
    rad_icon, _ = load_icon("ui_radiator")
    label = "HEIZKÖRPER"
    label_w = text_width(label, font_micro)
    total_badge_w = rad_icon.width + 6 + label_w
    badge_x0 = LEFT_COL_CX - total_badge_w // 2
    canvas.dotted_hline(16, badge_x0 - 8, 166, dash=1, gap=2, color="black")
    canvas.paste_mask((badge_x0, 159), rad_icon, color="black")
    canvas.text((badge_x0 + rad_icon.width + 6, 158), label, font=font_micro, color="black")
    canvas.dotted_hline(badge_x0 + total_badge_w + 8, LEFT_COL_X1 - 4, 166, dash=1, gap=2, color="black")

    if climate is None or not climate.radiators:
        canvas.text(
            (LEFT_COL_CX, 210),
            "Keine Daten",
            font=load_font(16, "regular"),
            color="black",
            anchor="mm",
        )
        return

    droplet_icon, _ = load_icon("ui_droplet")
    col_width = 136
    for idx, rad in enumerate(climate.radiators[:3]):
        cx = 16 + idx * col_width + col_width // 2
        short_name = shorten_radiator_label_de(rad.name)
        name_clean = truncate_to_width(short_name, font_rad_name, col_width - 8)
        canvas.text((cx, 182), name_clean, font=font_rad_name, color="black", anchor="mt")

        # Never color warm radiator temperatures Red
        temp_label = format_temp_de(rad.temperature_c, digits=1)
        canvas.text((cx, 202), temp_label, font=font_rad_temp, color="black", anchor="mt")

        hum_text = "-- %" if rad.humidity_pct is None else f"{round(rad.humidity_pct)} %"
        hum_color = "red" if rad.is_humidity_alert else "black"
        hum_w = text_width(hum_text, font_rad_hum)
        row_w = droplet_icon.width + 4 + hum_w
        row_x0 = cx - row_w // 2
        canvas.paste_mask((row_x0, 226), droplet_icon, color=hum_color)
        canvas.text((row_x0 + droplet_icon.width + 4, 225), hum_text, font=font_rad_hum, color=hum_color)


def _draw_departure_row(
    canvas: DualPlaneCanvas,
    dep: Departure,
    y: int,
    tz: ZoneInfo,
    *,
    is_first: bool,
) -> None:
    font_time = load_font(24 if is_first else 20, "bold")
    font_status = load_font(17, "bold")
    font_delay_sig = load_font(20 if is_first else 18, "bold")
    font_delay_minor = load_font(17, "medium")
    font_dest = load_font(18, "bold" if dep.is_early_termination else "medium")
    font_plat = load_font(15, "bold")

    local_sched = dep.scheduled_time.astimezone(tz)
    time_y = y if is_first else y + 2
    canvas.text((16, time_y), f"{local_sched:%H:%M}", font=font_time, color="black", strikethrough=dep.cancelled)

    # Optional platform-change badge right-aligned
    right_limit = LEFT_COL_X1 - 2
    if dep.platform_changed and dep.platform:
        plat_text = f"Gl. {dep.platform}"
        plat_w = text_width(plat_text, font_plat)
        canvas.text((right_limit, y + 5), plat_text, font=font_plat, color="red", anchor="ra")
        right_limit -= plat_w + 10

    # Delay / Cancellation column + Destination
    if dep.cancelled:
        canvas.text((92, y + 4), "Fällt aus", font=font_status, color="red")
        dest_x = 176
    elif dep.delay_minutes > 0:
        if dep.is_significant_delay:
            canvas.text((94, y + (2 if is_first else 3)), f"+{dep.delay_minutes}", font=font_delay_sig, color="red")
        else:
            canvas.text((94, y + 4), f"+{dep.delay_minutes}", font=font_delay_minor, color="black")
        dest_x = 148
    else:
        dest_x = 148

    dest_raw = normalize_destination_de(dep.destination, short_for_early_end=dep.is_early_termination)
    dest_clean = truncate_to_width(dest_raw, font_dest, max(60, right_limit - dest_x))
    dest_color = "red" if dep.is_early_termination else "black"
    canvas.text((dest_x, y + 4), dest_clean, font=font_dest, color=dest_color)


PET_PLACEHOLDER_VARIANTS: tuple[str, ...] = (
    *(f"cat_placeholder_{idx}" for idx in range(7)),
    *(f"dog_placeholder_{idx}" for idx in range(5)),
)


def uses_pet_placeholder(state: DashboardState) -> bool:
    """Return True when S-Bahn data is not yet configured and a pet placeholder is shown."""
    return (
        state.sbahn_fetched_at is None
        and not state.departures
        and not state.sbahn_is_betriebsruhe
    )


def _draw_sbahn_section(
    canvas: DualPlaneCanvas,
    state: DashboardState,
    tz: ZoneInfo,
    *,
    pet_variant: int = 0,
) -> None:
    # Unconfigured S-Bahn state: render randomized dithered cat/dog portrait
    if uses_pet_placeholder(state):
        variant_name = PET_PLACEHOLDER_VARIANTS[pet_variant % len(PET_PLACEHOLDER_VARIANTS)]
        pet_mask, pet_red = load_icon(variant_name)
        pet_x = LEFT_COL_CX - pet_mask.width // 2
        pet_y = 250 + (468 - 250 - pet_mask.height) // 2
        canvas.paste_mask((pet_x, pet_y), pet_mask, color="black")
        if pet_red is not None:
            canvas.paste_mask((pet_x, pet_y), pet_red, color="red")
        return

    font_badge = load_font(16, "bold")
    font_hdr = load_font(18, "bold")
    font_body = load_font(16, "regular")
    font_disrupt_hdr = load_font(14, "bold")
    font_disrupt = load_font(14, "medium")

    has_major_issue = bool(state.sbahn_disruption) or any(d.cancelled for d in state.departures)
    badge_fill = "red" if has_major_issue else "black"
    badge_w = canvas.pill(16, 258, "S8", font_badge, fill=badge_fill, text_color="white", pad_x=10, pad_y=4)
    canvas.text((16 + badge_w + 10, 259), "Neugilching → München", font=font_hdr, color="black")

    # >15 min stale S-Bahn guardrail (never show old times as live)
    if state.is_sbahn_stale(state.rendered_at):
        stale_time = (
            f"{state.sbahn_fetched_at.astimezone(tz):%H:%M}"
            if state.sbahn_fetched_at is not None
            else "--:--"
        )
        msg = f"S-Bahn-Daten veraltet ({stale_time})"
        font_err = load_font(16, "bold")
        msg_w = text_width(msg, font_err)
        warn_icon, _ = load_icon("ui_warning")
        total_w = warn_icon.width + 8 + msg_w
        x0 = LEFT_COL_CX - total_w // 2
        canvas.paste_mask((x0, 358), warn_icon, color="red")
        canvas.text((x0 + warn_icon.width + 8, 357), msg, font=font_err, color="red")
        return

    # Calm nighttime Betriebsruhe
    if state.sbahn_is_betriebsruhe:
        moon_icon, _ = load_icon("ui_moon")
        canvas.paste_mask((LEFT_COL_CX - moon_icon.width // 2, 316), moon_icon, color="black")
        canvas.text((LEFT_COL_CX, 364), "Betriebsruhe", font=load_font(20, "bold"), color="black", anchor="mm")
        if state.sbahn_next_morning is not None:
            first_t = state.sbahn_next_morning.scheduled_time.astimezone(tz)
            dest = normalize_destination_de(state.sbahn_next_morning.destination)
            canvas.text(
                (LEFT_COL_CX, 394),
                f"Nächste S8: {first_t:%H:%M} → {dest}",
                font=font_body,
                color="black",
                anchor="mm",
            )
        else:
            canvas.text(
                (LEFT_COL_CX, 394),
                "Erste Abfahrt ca. 04:40 Uhr",
                font=font_body,
                color="black",
                anchor="mm",
            )
        return

    # Disruption wrapping & graceful degradation (drop 3rd train when >=3 lines needed)
    disruption_lines: list[str] = []
    if state.sbahn_disruption:
        cleaned = clean_disruption_text(state.sbahn_disruption)
        disruption_lines = wrap_text_to_width(f"STÖRUNG: {cleaned}", font_disrupt, max_width=392, max_lines=3)

    if len(disruption_lines) >= 3:
        max_trains = 2
        row_ys = (300, 340)
        box_y0 = 386
    elif disruption_lines:
        max_trains = 3
        row_ys = (296, 330, 364)
        box_y0 = 404
    else:
        max_trains = 3
        row_ys = (302, 342, 382)
        box_y0 = 0

    for idx, dep in enumerate(state.departures[:max_trains]):
        _draw_departure_row(canvas, dep, row_ys[idx], tz, is_first=(idx == 0))

    if disruption_lines:
        line_h = 19
        box_y1 = min(466, box_y0 + len(disruption_lines) * line_h + 6)
        canvas.rect(16, box_y0, 19, box_y1, fill="red")
        for idx, line in enumerate(disruption_lines):
            ly = box_y0 + 2 + idx * line_h
            if idx == 0 and line.startswith("STÖRUNG:"):
                prefix = "STÖRUNG:"
                rest = line[len(prefix):]
                canvas.text((28, ly), prefix, font=font_disrupt_hdr, color="red")
                canvas.text((28 + text_width(prefix, font_disrupt_hdr), ly), rest, font=font_disrupt, color="black")
            else:
                canvas.text((28, ly), line, font=font_disrupt, color="black")


def _format_warning_banner_text(warning: WeatherWarning) -> str:
    """Combine and clean all active DWD warning headlines without boilerplate."""
    raw_list = warning.headlines if warning.headlines else (warning.headline,)
    cleaned: list[str] = []
    seen: set[str] = set()
    for raw in raw_list:
        item = clean_dwd_warning_headline(raw)
        key = item.casefold()
        if item and key not in seen:
            seen.add(key)
            cleaned.append(item)
    return " · ".join(cleaned) if cleaned else clean_dwd_warning_headline(warning.headline)


def _draw_dwd_warning_banner(canvas: DualPlaneCanvas, warning: WeatherWarning) -> None:
    font_warn_bold = load_font(14, "bold")
    font_warn_med = load_font(14, "medium")
    warn_icon, _ = load_icon("ui_warning")
    combined = _format_warning_banner_text(warning)

    if warning.level >= 3:
        canvas.rect(RIGHT_COL_X0, 50, RIGHT_COL_X1, 90, fill="red")
        icon_color = "white"
        text_color = "white"
        font = font_warn_bold
    elif warning.level == 2:
        canvas.rect(RIGHT_COL_X0, 50, RIGHT_COL_X1, 90, fill="white", outline="red", width=2)
        icon_color = "red"
        text_color = "black"
        font = font_warn_bold
    else:
        canvas.rect(RIGHT_COL_X0, 50, RIGHT_COL_X1, 90, fill="white", outline="black", width=1)
        icon_color = "red"
        text_color = "black"
        font = font_warn_med

    canvas.paste_mask((RIGHT_COL_X0 + 8, 62), warn_icon, color=icon_color)
    lines = wrap_text_to_width(combined, font, max_width=308, max_lines=2)
    if len(lines) == 1:
        canvas.text((RIGHT_COL_X0 + 30, 61), lines[0], font=font, color=text_color)
    else:
        lines = [line.strip(" ·") for line in lines]
        for idx, line in enumerate(lines):
            canvas.text((RIGHT_COL_X0 + 30, 53 + idx * 17), line, font=font, color=text_color)


def _draw_weather_card(
    canvas: DualPlaneCanvas,
    y_top: int,
    *,
    is_today: bool,
    compact: bool,
    day: WeatherDay | None,
    fallback_date: datetime,
) -> None:
    font_pill = load_font(14, "bold")
    font_day_sub = load_font(15, "medium")
    font_cond = load_font(15, "medium")
    font_max = load_font(36 if not compact else 32, "bold")
    font_min = load_font(24 if not compact else 22, "medium")
    font_metric = load_font(15 if compact else 16, "regular")

    if is_today:
        badge_w = canvas.pill(
            RIGHT_COL_X0 + 4,
            y_top + 4,
            "HEUTE",
            font_pill,
            fill="black",
            text_color="white",
            pad_x=8,
            pad_y=3,
        )
        after_badge_x = RIGHT_COL_X0 + 4 + badge_w + 8
    else:
        badge_w = canvas.pill(
            RIGHT_COL_X0 + 4,
            y_top + 4,
            "MORGEN",
            font_pill,
            fill="white",
            outline="black",
            text_color="black",
            pad_x=8,
            pad_y=3,
        )
        wd_date = day.forecast_date if day is not None else (fallback_date + timedelta(days=1)).date()
        wd_str = f"({weekday_short_de(wd_date)})"
        wd_x = RIGHT_COL_X0 + 4 + badge_w + 6
        canvas.text((wd_x, y_top + 6), wd_str, font=font_day_sub, color="black")
        after_badge_x = wd_x + text_width(wd_str, font_day_sub) + 8

    if day is None:
        canvas.text((RIGHT_COL_X0 + 8, y_top + (46 if compact else 56)), "--° / --°", font=font_max, color="black")
        canvas.text(
            (RIGHT_COL_X0 + 8, y_top + (104 if compact else 120)),
            "Keine Daten",
            font=font_metric,
            color="black",
        )
        return

    # Right-aligned condition label
    max_cond_w = max(60, RIGHT_COL_X1 - 4 - after_badge_x)
    cond_clean = truncate_to_width(day.condition_label_de, font_cond, max_cond_w)
    canvas.text((RIGHT_COL_X1 - 4, y_top + 6), cond_clean, font=font_cond, color="black", anchor="ra")

    # Weather icon + Max / Min temperatures
    icon_dim = 48 if compact else 56
    icon_y = y_top + (34 if compact else 38)
    primary_mask, red_mask = load_icon(f"weather_{day.condition_code}", size=(icon_dim, icon_dim))
    canvas.paste_mask((RIGHT_COL_X0 + 6, icon_y), primary_mask, color="black")
    if red_mask is not None:
        canvas.paste_mask((RIGHT_COL_X0 + 6, icon_y), red_mask, color="red")

    temp_x = RIGHT_COL_X0 + icon_dim + 22
    temp_y = icon_y + (6 if compact else 8)
    max_str = f"{round(day.temp_max_c)}°"
    min_str = f" / {round(day.temp_min_c)}°"
    canvas.text((temp_x, temp_y), max_str, font=font_max, color="black")
    canvas.text(
        (temp_x + text_width(max_str, font_max), temp_y + (9 if compact else 11)),
        min_str,
        font=font_min,
        color="black",
    )

    # 3 metric rows with crisp 1-bit inline icons
    metrics_y0 = y_top + (96 if compact else 110)
    row_step = 26 if compact else 28

    droplet_icon, _ = load_icon("ui_droplet")
    wind_icon, _ = load_icon("ui_wind")
    sun_icon, _ = load_icon("ui_sun")

    rows = (
        (droplet_icon, 2, f"Regen: {format_rain_de(day.precipitation_probability_pct, day.precipitation_mm)}"),
        (wind_icon, 0, f"Wind: {format_wind_de(day.wind_speed_kmh, day.wind_gust_kmh)}"),
        (sun_icon, 1, f"Sonne: {format_sun_de(day.sunshine_hours)}"),
    )
    text_x = RIGHT_COL_X0 + 30
    max_metric_w = RIGHT_COL_X1 - 4 - text_x
    for idx, (icon_mask, x_nudge, line_text) in enumerate(rows):
        ry = metrics_y0 + idx * row_step
        canvas.paste_mask((RIGHT_COL_X0 + 6 + x_nudge, ry + 2), icon_mask, color="black")
        canvas.text((text_x, ry), truncate_to_width(line_text, font_metric, max_metric_w), font=font_metric, color="black")


def render_dashboard(
    state: DashboardState,
    *,
    tz_name: str = "Europe/Berlin",
    pet_variant: int = 0,
) -> DualPlaneCanvas:
    """Render ``state`` onto an 800x480 dual-plane 1-bit canvas (Concept A)."""
    tz = ZoneInfo(tz_name)
    local_now = state.rendered_at.astimezone(tz)
    canvas = DualPlaneCanvas()

    _draw_status_bar(canvas, state, local_now)
    canvas.vline(DIVIDER_X, 46, 468, thickness=2, color="black")

    _draw_climate_section(canvas, state)
    canvas.hline(LEFT_COL_X0, LEFT_COL_X1, 248, thickness=2, color="black")
    _draw_sbahn_section(canvas, state, tz, pet_variant=pet_variant)

    has_warning = state.weather_warning is not None and state.weather_warning.level > 0
    if has_warning:
        assert state.weather_warning is not None
        _draw_dwd_warning_banner(canvas, state.weather_warning)
        _draw_weather_card(
            canvas,
            96,
            is_today=True,
            compact=True,
            day=state.weather_today,
            fallback_date=local_now,
        )
        canvas.hline(RIGHT_COL_X0, RIGHT_COL_X1, 281, thickness=1, color="black")
        _draw_weather_card(
            canvas,
            286,
            is_today=False,
            compact=True,
            day=state.weather_tomorrow,
            fallback_date=local_now,
        )
    else:
        _draw_weather_card(
            canvas,
            50,
            is_today=True,
            compact=False,
            day=state.weather_today,
            fallback_date=local_now,
        )
        canvas.hline(RIGHT_COL_X0, RIGHT_COL_X1, 259, thickness=1, color="black")
        _draw_weather_card(
            canvas,
            264,
            is_today=False,
            compact=False,
            day=state.weather_tomorrow,
            fallback_date=local_now,
        )

    return canvas
