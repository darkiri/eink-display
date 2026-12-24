"""Visual preview generation and unit tests for the 3-color German renderer."""

from __future__ import annotations

from datetime import date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

from app.models import (
    ClimateData,
    DashboardState,
    Departure,
    RadiatorReading,
    WeatherDay,
    WeatherWarning,
)
from app.renderer.canvas import (
    DISPLAY_HEIGHT,
    DISPLAY_WIDTH,
    FRAME_BYTES,
    RGB_BLACK,
    RGB_RED,
    RGB_WHITE,
    load_font,
)
from app.renderer.icons import load_icon
from app.renderer.layout import _effective_room_temperature, _format_warning_banner_text, render_dashboard
from app.renderer.text_utils import (
    clean_disruption_text,
    clean_dwd_warning_headline,
    format_rain_de,
    format_temp_de,
    format_wind_de,
    normalize_destination_de,
    shorten_radiator_label_de,
    wrap_text_to_width,
)

BERLIN = ZoneInfo("Europe/Berlin")
OUT_DIR = Path(__file__).resolve().parents[1] / "out"


def _sample_climate(now: datetime, *, high_humidity: bool = False) -> ClimateData:
    return ClimateData(
        room_temperature_c=21.4,
        radiators=(
            RadiatorReading(name="Fenster", temperature_c=23.1, humidity_pct=68.0 if high_humidity else 48.0),
            RadiatorReading(name="Balkon", temperature_c=22.8, humidity_pct=49.0),
            RadiatorReading(name="Sofa", temperature_c=22.4, humidity_pct=51.0),
        ),
        fetched_at=now,
    )


def _sample_weather_today(*, storm: bool = False) -> WeatherDay:
    if storm:
        return WeatherDay(
            forecast_date=date(2026, 12, 23),
            condition_code="lightning-rainy",
            condition_label_de="Gewitter",
            temp_max_c=16.0,
            temp_min_c=8.0,
            precipitation_probability_pct=95,
            precipitation_mm=18.4,
            wind_speed_kmh=42.0,
            wind_gust_kmh=78.0,
            sunshine_hours=0.5,
        )
    return WeatherDay(
        forecast_date=date(2026, 12, 23),
        condition_code="partlycloudy",
        condition_label_de="Wechselnd bewölkt",
        temp_max_c=14.0,
        temp_min_c=5.0,
        precipitation_probability_pct=70,
        precipitation_mm=3.4,
        wind_speed_kmh=24.0,
        wind_gust_kmh=42.0,
        sunshine_hours=4.5,
    )


def _sample_weather_tomorrow() -> WeatherDay:
    return WeatherDay(
        forecast_date=date(2026, 12, 24),
        condition_code="rainy",
        condition_label_de="Leichter Regen",
        temp_max_c=11.0,
        temp_min_c=3.0,
        precipitation_probability_pct=85,
        precipitation_mm=6.2,
        wind_speed_kmh=18.0,
        wind_gust_kmh=34.0,
        sunshine_hours=1.2,
    )


def _build_scenarios() -> list[tuple[str, DashboardState, float]]:
    now = datetime(2026, 12, 23, 14, 15, tzinfo=BERLIN)
    night = datetime(2026, 12, 24, 2, 10, tzinfo=BERLIN)

    return [
        (
            "01_standalone_nodata.png",
            DashboardState(rendered_at=now),
            0.05,
        ),
        (
            "02_normal.png",
            DashboardState(
                rendered_at=now,
                climate=_sample_climate(now),
                departures=(
                    Departure(
                        scheduled_time=now.replace(hour=14, minute=23),
                        delay_minutes=0,
                        destination="Flughafen München",
                        platform="2",
                    ),
                    Departure(
                        scheduled_time=now.replace(hour=14, minute=43),
                        delay_minutes=2,
                        destination="Flughafen München",
                        platform="2",
                    ),
                    Departure(
                        scheduled_time=now.replace(hour=15, minute=3),
                        delay_minutes=0,
                        destination="München Ost",
                        platform="2",
                    ),
                ),
                sbahn_fetched_at=now - timedelta(minutes=1),
                weather_today=_sample_weather_today().model_copy(update={"forecast_date": date(2026, 12, 24)}),
                weather_tomorrow=_sample_weather_tomorrow().model_copy(update={"forecast_date": date(2026, 12, 25)}),
                weather_fetched_at=now - timedelta(minutes=5),
                battery_v=3.98,
                battery_pct=84,
            ),
            0.05,
        ),
        (
            "03_delays_and_cancellation.png",
            DashboardState(
                rendered_at=now,
                climate=_sample_climate(now, high_humidity=True),
                departures=(
                    Departure(
                        scheduled_time=now.replace(hour=14, minute=23),
                        delay_minutes=5,
                        destination="Flughafen München",
                        platform="1",
                        platform_changed=True,
                    ),
                    Departure(
                        scheduled_time=now.replace(hour=14, minute=43),
                        delay_minutes=0,
                        destination="München Ostbahnhof",
                        planned_destination="Flughafen München",
                        is_early_termination=True,
                        platform="2",
                    ),
                    Departure(
                        scheduled_time=now.replace(hour=15, minute=3),
                        delay_minutes=0,
                        destination="Flughafen München",
                        cancelled=True,
                        platform="2",
                    ),
                ),
                sbahn_disruption="S-Bahn München: Stammstrecke Verspätungen bis 15 Minuten.",
                sbahn_fetched_at=now - timedelta(minutes=2),
                weather_today=_sample_weather_today().model_copy(update={"forecast_date": date(2026, 12, 24)}),
                weather_tomorrow=_sample_weather_tomorrow().model_copy(update={"forecast_date": date(2026, 12, 25)}),
                weather_fetched_at=now,
                battery_v=3.85,
                battery_pct=62,
            ),
            0.05,
        ),
        (
            "04_long_disruption.png",
            DashboardState(
                rendered_at=now,
                climate=_sample_climate(now),
                departures=(
                    Departure(
                        scheduled_time=now.replace(hour=14, minute=23),
                        delay_minutes=12,
                        destination="München-Pasing",
                        planned_destination="Flughafen München",
                        is_early_termination=True,
                        platform="2",
                    ),
                    Departure(
                        scheduled_time=now.replace(hour=14, minute=43),
                        delay_minutes=8,
                        destination="München Ostbahnhof",
                        planned_destination="Flughafen München",
                        is_early_termination=True,
                        platform="2",
                    ),
                    Departure(
                        scheduled_time=now.replace(hour=15, minute=3),
                        delay_minutes=0,
                        destination="Flughafen München",
                        platform="2",
                    ),
                ),
                sbahn_disruption=(
                    "Sehr geehrte Fahrgäste, wegen einer Weichenstörung am Hauptbahnhof kommt es "
                    "auf der S8 Richtung Ostbahnhof zu Verspätungen bis 20 Minuten. Einzelne Züge "
                    "enden teilweise in Pasing, Schienenersatzverkehr ist zwischen Pasing und "
                    "Ostbahnhof eingerichtet."
                ),
                sbahn_fetched_at=now,
                weather_today=_sample_weather_today().model_copy(update={"forecast_date": date(2026, 12, 24)}),
                weather_tomorrow=_sample_weather_tomorrow().model_copy(update={"forecast_date": date(2026, 12, 25)}),
                weather_fetched_at=now,
                battery_v=3.92,
                battery_pct=75,
            ),
            0.05,
        ),
        (
            "05_dwd_unwetter.png",
            DashboardState(
                rendered_at=now,
                climate=_sample_climate(now),
                departures=(
                    Departure(
                        scheduled_time=now.replace(hour=14, minute=23),
                        delay_minutes=4,
                        destination="Flughafen München",
                        platform="2",
                    ),
                    Departure(
                        scheduled_time=now.replace(hour=14, minute=43),
                        delay_minutes=0,
                        destination="Flughafen München",
                        platform="2",
                    ),
                ),
                sbahn_disruption="Witterungsbedingte Verspätungen bis 10 Minuten.",
                sbahn_fetched_at=now,
                weather_today=_sample_weather_today(storm=True),
                weather_tomorrow=_sample_weather_tomorrow(),
                weather_warning=WeatherWarning(
                    level=3,
                    headline="Amtliche UNWETTERWARNUNG vor SCHWEREM GEWITTER",
                    headlines=(
                        "Amtliche UNWETTERWARNUNG vor SCHWEREM GEWITTER",
                        "Amtliche WARNUNG vor DAUERREGEN",
                        "Amtliche WARNUNG vor STURMBÖEN",
                    ),
                    total_active_warnings=3,
                ),
                weather_fetched_at=now,
                battery_v=3.95,
                battery_pct=80,
            ),
            0.08,  # Solid Red Level-3 UNWETTER banner adds ~3.3% red area
        ),
        (
            "06_night_betriebsruhe.png",
            DashboardState(
                rendered_at=night,
                climate=_sample_climate(night),
                sbahn_is_betriebsruhe=True,
                sbahn_next_morning=Departure(
                    scheduled_time=night.replace(hour=4, minute=43),
                    destination="Flughafen München",
                    platform="2",
                ),
                sbahn_fetched_at=night - timedelta(minutes=2),
                weather_today=_sample_weather_today().model_copy(update={"forecast_date": date(2026, 12, 24)}),
                weather_tomorrow=_sample_weather_tomorrow().model_copy(update={"forecast_date": date(2026, 12, 25)}),
                weather_fetched_at=night,
                battery_v=3.90,
                battery_pct=72,
            ),
            0.05,
        ),
        (
            "07_stale_and_low_battery.png",
            DashboardState(
                rendered_at=now,
                climate=_sample_climate(now),
                departures=(
                    Departure(
                        scheduled_time=now.replace(hour=13, minute=43),
                        destination="Flughafen München",
                        platform="2",
                    ),
                ),
                sbahn_fetched_at=now - timedelta(minutes=25),
                weather_today=_sample_weather_today().model_copy(update={"forecast_date": date(2026, 12, 24)}),
                weather_tomorrow=_sample_weather_tomorrow().model_copy(update={"forecast_date": date(2026, 12, 25)}),
                weather_fetched_at=now - timedelta(minutes=25),
                battery_v=3.45,
                battery_pct=8,
                is_offline=True,
            ),
            0.05,
        ),
    ]


def test_text_utils_german_formatting_and_cleanup() -> None:
    assert format_temp_de(21.4) == "21,4 °C"
    assert format_temp_de(None) == "--,- °C"
    assert format_rain_de(0, 0.0) == "0 %"
    assert format_rain_de(70, 3.4) == "70 % · 3,4 mm"
    assert format_wind_de(24.0, 42.0) == "24 km/h (Böen 42)"
    assert clean_dwd_warning_headline("Amtliche WARNUNG vor DAUERREGEN") == "DAUERREGEN"
    assert clean_dwd_warning_headline("Amtliche UNWETTERWARNUNG vor SCHWEREM GEWITTER") == "SCHWEREM GEWITTER"
    assert clean_dwd_warning_headline("Vorabinformation UNWETTER vor STARKEM SCHNEEFALL") == "STARKEM SCHNEEFALL"
    assert clean_dwd_warning_headline("SCHWERES GEWITTER") == "SCHWERES GEWITTER"
    combined = _format_warning_banner_text(
        WeatherWarning(
            level=2,
            headline="Amtliche WARNUNG vor DAUERREGEN",
            headlines=(
                "Amtliche WARNUNG vor DAUERREGEN",
                "Amtliche WARNUNG vor WINDBÖEN",
                "Vorabinformation vor DAUERREGEN",
            ),
            total_active_warnings=3,
        )
    )
    assert combined == "DAUERREGEN · WINDBÖEN"
    assert format_wind_de(12.0, 20.0) == "12 km/h"
    assert normalize_destination_de("Flughafen München Terminal") == "Flughafen"
    assert normalize_destination_de("München Ostbahnhof", short_for_early_end=True) == "nur Ostbf"

    assert shorten_radiator_label_de("Wohnzimmer Thermostat links Temperatur") == "links"
    assert shorten_radiator_label_de("Wohnzimmer Smart Radiator Thermostat A Temperatur") == "Thermostat A"
    assert shorten_radiator_label_de("Fenster") == "Fenster"

    cleaned = clean_disruption_text(
        "Sehr geehrte Fahrgäste, S-Bahn München: Schienenersatzverkehr Richtung Ostbahnhof, 15 Minuten."
    )
    assert cleaned == "SEV Ri. Ostbf, 15 Min."

    font = load_font(14, "medium")
    lines = wrap_text_to_width("Dies ist eine lange deutsche Störungsmeldung " * 5, font, 200, 2)
    assert len(lines) == 2
    assert lines[-1].endswith("…")


def test_effective_room_temperature_fallback() -> None:
    now = datetime(2026, 12, 24, 14, 0, tzinfo=BERLIN)
    assert _effective_room_temperature(None) is None

    with_room = ClimateData(
        room_temperature_c=20.5,
        radiators=(
            RadiatorReading(name="A", temperature_c=23.0),
            RadiatorReading(name="B", temperature_c=21.0),
        ),
        fetched_at=now,
    )
    assert _effective_room_temperature(with_room) == 20.5

    without_room = ClimateData(
        room_temperature_c=None,
        radiators=(
            RadiatorReading(name="A", temperature_c=23.6),
            RadiatorReading(name="B", temperature_c=20.9),
            RadiatorReading(name="C", temperature_c=22.4),
        ),
        fetched_at=now,
    )
    assert _effective_room_temperature(without_room) == pytest.approx(22.3)

    all_missing = ClimateData(
        room_temperature_c=None,
        radiators=(RadiatorReading(name="A", temperature_c=None),),
        fetched_at=now,
    )
    assert _effective_room_temperature(all_missing) is None


def test_icons_load_cleanly() -> None:
    for code in ("sunny", "partlycloudy", "cloudy", "rainy", "snowy", "lightning-rainy", "nonexistent"):
        primary, red = load_icon(f"weather_{code}", size=(56, 56))
        assert primary.size == (56, 56)
        assert primary.mode == "1"
        if code == "lightning-rainy":
            assert red is not None
            assert red.size == (56, 56)

    for name in (
        *(f"cat_placeholder_{idx}" for idx in range(7)),
        *(f"dog_placeholder_{idx}" for idx in range(5)),
    ):
        pet_primary, _ = load_icon(name)
        assert pet_primary.mode == "1"
        assert pet_primary.width <= 240 and pet_primary.height <= 160

    now = datetime(2026, 12, 24, 14, 0, tzinfo=BERLIN)
    pet_frames = {
        render_dashboard(DashboardState(rendered_at=now), pet_variant=idx).to_frame_bytes()
        for idx in range(12)
    }
    assert len(pet_frames) == 12


@pytest.mark.parametrize(("filename", "state", "max_red_ratio"), _build_scenarios())
def test_render_all_seven_scenarios(
    filename: str,
    state: DashboardState,
    max_red_ratio: float,
) -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    canvas = render_dashboard(state)
    frame = canvas.to_frame_bytes()
    assert len(frame) == FRAME_BYTES

    preview = canvas.to_preview_image()
    assert preview.size == (DISPLAY_WIDTH, DISPLAY_HEIGHT)
    colors = {color for _, color in preview.getcolors(maxcolors=1024)}
    assert colors.issubset({RGB_WHITE, RGB_BLACK, RGB_RED})
    assert canvas.red_ink_ratio() <= max_red_ratio

    out_path = OUT_DIR / filename
    preview.save(out_path, format="PNG")
    assert out_path.exists() and out_path.stat().st_size > 1000
