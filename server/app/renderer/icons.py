"""Crisp bold-stroke 1-bit icons for the 800x480 3-color e-ink dashboard.

Icons are stored as native 1-bit PNGs in ``server/assets/icons/`` (active-low:
pixel ``0`` = ink, pixel ``1`` = transparent/white). Hazardous weather icons
provide a separate ``*_red.png`` mask for Red-plane accents (e.g. lightning).
"""

from __future__ import annotations

import functools
import math
from pathlib import Path

from PIL import Image, ImageDraw

ICONS_DIR = Path(__file__).resolve().parents[2] / "assets" / "icons"


def _new_mask(w: int, h: int) -> tuple[Image.Image, ImageDraw.ImageDraw]:
    img = Image.new("1", (w, h), 1)
    return img, ImageDraw.Draw(img)


def _draw_cloud(draw: ImageDraw.ImageDraw, x0: int, y0: int, w: int, h: int) -> None:
    """Draw a bold, clean cloud silhouette (solid outline, white interior)."""
    # Outer filled cloud silhouette in black (0), then punch inner white (1) with 3 px stroke.
    def _cloud_shapes(pad: int, fill: int) -> None:
        base_y1 = y0 + h - pad
        base_y0 = y0 + int(h * 0.45) + pad
        draw.rounded_rectangle(
            (x0 + pad, base_y0, x0 + w - pad, base_y1),
            radius=max(2, int(h * 0.28) - pad),
            fill=fill,
        )
        # Left bump
        draw.ellipse(
            (
                x0 + int(w * 0.14) + pad,
                y0 + int(h * 0.22) + pad,
                x0 + int(w * 0.56) - pad,
                y0 + int(h * 0.78) - pad,
            ),
            fill=fill,
        )
        # Tall center-right bump
        draw.ellipse(
            (
                x0 + int(w * 0.34) + pad,
                y0 + pad,
                x0 + int(w * 0.80) - pad,
                y0 + int(h * 0.72) - pad,
            ),
            fill=fill,
        )

    _cloud_shapes(0, 0)
    _cloud_shapes(3, 1)


def _draw_sun_rays(
    draw: ImageDraw.ImageDraw,
    cx: int,
    cy: int,
    core_r: int,
    ray_inner: int,
    ray_outer: int,
    ray_width: int = 3,
) -> None:
    draw.ellipse((cx - core_r, cy - core_r, cx + core_r, cy + core_r), fill=0)
    for step in range(8):
        angle = step * (math.pi / 4.0)
        x1 = round(cx + math.cos(angle) * ray_inner)
        y1 = round(cy + math.sin(angle) * ray_inner)
        x2 = round(cx + math.cos(angle) * ray_outer)
        y2 = round(cy + math.sin(angle) * ray_outer)
        draw.line((x1, y1, x2, y2), fill=0, width=ray_width)


def _draw_snowflake(draw: ImageDraw.ImageDraw, cx: int, cy: int, r: int) -> None:
    for deg in (0, 60, 120):
        rad = math.radians(deg)
        dx = round(math.cos(rad) * r)
        dy = round(math.sin(rad) * r)
        draw.line((cx - dx, cy - dy, cx + dx, cy + dy), fill=0, width=2)


def _draw_lightning_bolt(draw: ImageDraw.ImageDraw, cx: int, y0: int, h: int) -> None:
    pts = [
        (cx + 3, y0),
        (cx - 5, y0 + int(h * 0.52)),
        (cx, y0 + int(h * 0.52)),
        (cx - 4, y0 + h),
        (cx + 6, y0 + int(h * 0.42)),
        (cx + 1, y0 + int(h * 0.42)),
    ]
    draw.polygon(pts, fill=0)


def _build_weather_icons() -> dict[str, tuple[Image.Image, Image.Image | None]]:
    """Generate crisp 56x56 weather icon (black_mask, optional red_mask) pairs."""
    icons: dict[str, tuple[Image.Image, Image.Image | None]] = {}

    # sunny
    img, d = _new_mask(56, 56)
    _draw_sun_rays(d, 28, 28, core_r=11, ray_inner=16, ray_outer=24, ray_width=3)
    icons["weather_sunny"] = (img, None)

    # clear-night
    img, d = _new_mask(56, 56)
    d.ellipse((10, 10, 44, 44), fill=0)
    d.ellipse((20, 6, 52, 38), fill=1)
    # Two bold 4-pt stars
    for sx, sy in ((42, 14), (46, 26)):
        d.line((sx - 3, sy, sx + 3, sy), fill=0, width=2)
        d.line((sx, sy - 3, sx, sy + 3), fill=0, width=2)
    icons["weather_clear-night"] = (img, None)

    # partlycloudy
    img, d = _new_mask(56, 56)
    _draw_sun_rays(d, 35, 19, core_r=8, ray_inner=12, ray_outer=17, ray_width=2)
    # Clear behind cloud then draw cloud
    d.rounded_rectangle((6, 28, 46, 48), radius=10, fill=1)
    d.ellipse((14, 18, 38, 42), fill=1)
    _draw_cloud(d, 5, 20, 44, 28)
    icons["weather_partlycloudy"] = (img, None)

    # cloudy
    img, d = _new_mask(56, 56)
    _draw_cloud(d, 4, 15, 48, 30)
    icons["weather_cloudy"] = (img, None)

    # fog
    img, d = _new_mask(56, 56)
    _draw_cloud(d, 6, 8, 44, 25)
    for y in (37, 43, 49):
        d.line((8, y, 48, y), fill=0, width=3)
    icons["weather_fog"] = (img, None)

    # rainy
    img, d = _new_mask(56, 56)
    _draw_cloud(d, 5, 6, 46, 27)
    for x in (16, 28, 40):
        d.line((x, 37, x - 4, 48), fill=0, width=3)
    icons["weather_rainy"] = (img, None)

    # pouring
    img, d = _new_mask(56, 56)
    _draw_cloud(d, 5, 5, 46, 26)
    for x in (12, 20, 28, 36, 44):
        d.line((x, 35, x - 5, 50), fill=0, width=3)
    icons["weather_pouring"] = (img, None)

    # snowy
    img, d = _new_mask(56, 56)
    _draw_cloud(d, 5, 6, 46, 26)
    for sx, sy in ((16, 42), (28, 46), (40, 42)):
        _draw_snowflake(d, sx, sy, r=5)
    icons["weather_snowy"] = (img, None)

    # snowy-rainy
    img, d = _new_mask(56, 56)
    _draw_cloud(d, 5, 6, 46, 26)
    d.line((17, 36, 13, 48), fill=0, width=3)
    d.line((39, 36, 35, 48), fill=0, width=3)
    _draw_snowflake(d, 28, 44, r=5)
    icons["weather_snowy-rainy"] = (img, None)

    # hail
    img, d = _new_mask(56, 56)
    _draw_cloud(d, 5, 6, 46, 26)
    for hx, hy in ((16, 41), (28, 45), (40, 41), (22, 50), (34, 50)):
        d.ellipse((hx - 3, hy - 3, hx + 3, hy + 3), fill=0)
    icons["weather_hail"] = (img, None)

    # lightning (Red bolt!)
    img_b, db = _new_mask(56, 56)
    img_r, dr = _new_mask(56, 56)
    _draw_cloud(db, 5, 5, 46, 27)
    _draw_lightning_bolt(dr, 28, 31, 21)
    icons["weather_lightning"] = (img_b, img_r)

    # lightning-rainy (Red bolt + black rain!)
    img_b, db = _new_mask(56, 56)
    img_r, dr = _new_mask(56, 56)
    _draw_cloud(db, 5, 5, 46, 27)
    db.line((15, 36, 11, 48), fill=0, width=3)
    db.line((43, 36, 39, 48), fill=0, width=3)
    _draw_lightning_bolt(dr, 28, 31, 21)
    icons["weather_lightning-rainy"] = (img_b, img_r)

    # windy / windy-variant
    img, d = _new_mask(56, 56)
    d.line((6, 20, 38, 20), fill=0, width=3)
    d.arc((32, 10, 46, 21), start=220, end=90, fill=0, width=3)
    d.line((4, 30, 44, 30), fill=0, width=3)
    d.arc((38, 29, 52, 41), start=270, end=140, fill=0, width=3)
    d.line((10, 40, 34, 40), fill=0, width=3)
    d.arc((28, 39, 40, 49), start=270, end=140, fill=0, width=3)
    icons["weather_windy"] = (img, None)
    icons["weather_windy-variant"] = (img.copy(), None)

    # unknown / exceptional fallback
    img, d = _new_mask(56, 56)
    _draw_cloud(d, 4, 15, 48, 30)
    icons["weather_unknown"] = (img, None)

    return icons


def _build_ui_icons() -> dict[str, tuple[Image.Image, Image.Image | None]]:
    """Generate crisp small inline 1-bit UI icons."""
    icons: dict[str, tuple[Image.Image, Image.Image | None]] = {}

    # radiator (18x14): 4 vertical fins + top/bottom rails
    img, d = _new_mask(18, 14)
    d.line((0, 4, 17, 4), fill=0, width=2)
    d.line((0, 10, 17, 10), fill=0, width=2)
    for x in (2, 6, 10, 14):
        d.rounded_rectangle((x, 1, x + 2, 12), radius=1, fill=0)
    icons["ui_radiator"] = (img, None)

    # droplet (12x16)
    img, d = _new_mask(12, 16)
    d.polygon([(6, 1), (1, 10), (11, 10)], fill=0)
    d.ellipse((1, 6, 11, 15), fill=0)
    icons["ui_droplet"] = (img, None)

    # wind small (18x14)
    img, d = _new_mask(18, 14)
    d.line((1, 4, 13, 4), fill=0, width=2)
    d.arc((10, 1, 16, 5), start=220, end=90, fill=0, width=2)
    d.line((0, 8, 15, 8), fill=0, width=2)
    d.line((3, 12, 12, 12), fill=0, width=2)
    icons["ui_wind"] = (img, None)

    # sun small (16x16)
    img, d = _new_mask(16, 16)
    _draw_sun_rays(d, 8, 8, core_r=3, ray_inner=5, ray_outer=7, ray_width=2)
    icons["ui_sun"] = (img, None)

    # warning triangle (18x16)
    img, d = _new_mask(18, 16)
    d.polygon([(9, 1), (1, 15), (17, 15)], fill=0)
    # Exclamation mark knocked out in white
    d.rectangle((8, 5, 10, 10), fill=1)
    d.rectangle((8, 12, 10, 13), fill=1)
    icons["ui_warning"] = (img, None)

    # moon (28x28) for Betriebsruhe
    img, d = _new_mask(28, 28)
    d.ellipse((3, 3, 25, 25), fill=0)
    d.ellipse((10, 1, 29, 20), fill=1)
    icons["ui_moon"] = (img, None)

    # wifi_off (18x15) for OFFLINE status bar
    img, d = _new_mask(18, 15)
    d.arc((1, 2, 17, 18), start=220, end=320, fill=0, width=2)
    d.arc((4, 6, 14, 16), start=220, end=320, fill=0, width=2)
    d.ellipse((7, 11, 11, 15), fill=0)
    d.line((2, 1, 16, 14), fill=0, width=2)
    icons["ui_wifi_off"] = (img, None)

    return icons


def generate_icon_assets(output_dir: Path = ICONS_DIR) -> list[Path]:
    """Write all 1-bit icon PNG assets into ``output_dir``."""
    output_dir.mkdir(parents=True, exist_ok=True)
    written: list[Path] = []
    all_icons = {**_build_weather_icons(), **_build_ui_icons()}
    for name, (black_img, red_img) in sorted(all_icons.items()):
        b_path = output_dir / f"{name}.png"
        black_img.save(b_path, format="PNG")
        written.append(b_path)
        if red_img is not None:
            r_path = output_dir / f"{name}_red.png"
            red_img.save(r_path, format="PNG")
            written.append(r_path)
    return written


@functools.lru_cache(maxsize=64)
def load_icon(name: str, *, size: tuple[int, int] | None = None) -> tuple[Image.Image, Image.Image | None]:
    """Load a 1-bit icon ``(primary_mask, optional_red_mask)`` from ``server/assets/icons/``."""
    b_path = ICONS_DIR / f"{name}.png"
    r_path = ICONS_DIR / f"{name}_red.png"
    if not b_path.exists():
        # Fall back to weather_unknown if an unrecognized condition code arrives
        if name.startswith("weather_"):
            b_path = ICONS_DIR / "weather_unknown.png"
            r_path = ICONS_DIR / "weather_unknown_red.png"
        else:
            raise FileNotFoundError(f"Missing icon asset: {b_path}")

    primary = Image.open(b_path).convert("1")
    red_accent = Image.open(r_path).convert("1") if r_path.exists() else None

    if size is not None and primary.size != size:
        primary = primary.resize(size, resample=Image.Resampling.NEAREST)
        if red_accent is not None:
            red_accent = red_accent.resize(size, resample=Image.Resampling.NEAREST)

    return primary, red_accent
