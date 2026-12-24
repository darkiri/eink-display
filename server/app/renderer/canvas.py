"""Native 1-bit dual-plane Pillow canvas matching GxEPD2_750c_Z08."""

from __future__ import annotations

import functools
import io
from pathlib import Path
from typing import Literal

from PIL import Image, ImageChops, ImageDraw, ImageFont

DISPLAY_WIDTH = 800
DISPLAY_HEIGHT = 480
PLANE_BYTES = (DISPLAY_WIDTH * DISPLAY_HEIGHT) // 8  # 48,000 bytes
FRAME_BYTES = PLANE_BYTES * 2  # 96,000 bytes

RGB_WHITE = (255, 255, 255)
RGB_BLACK = (0, 0, 0)
RGB_RED = (208, 32, 32)

ColorName = Literal["black", "red", "white"]
FontWeight = Literal["regular", "medium", "bold"]

FONTS_DIR = Path(__file__).resolve().parents[2] / "assets" / "fonts"
_FONT_FILES: dict[FontWeight, str] = {
    "regular": "IBMPlexSans-Regular.ttf",
    "medium": "IBMPlexSans-Medium.ttf",
    "bold": "IBMPlexSans-Bold.ttf",
}


@functools.lru_cache(maxsize=64)
def load_font(size: int, weight: FontWeight = "regular") -> ImageFont.FreeTypeFont:
    """Load bundled IBM Plex Sans TrueType font at ``size`` px (hard min 14 px)."""
    if size < 14:
        raise ValueError(f"Font size {size} px violates the 14 px hard minimum")
    font_path = FONTS_DIR / _FONT_FILES[weight]
    if font_path.exists():
        return ImageFont.truetype(str(font_path), size=size)
    return ImageFont.load_default(size=size)


class DualPlaneCanvas:
    """Two native 1-bit planes (active-low: ``0`` = ink, ``1`` = white)."""

    def __init__(self, width: int = DISPLAY_WIDTH, height: int = DISPLAY_HEIGHT) -> None:
        self.width = width
        self.height = height
        self.black = Image.new("1", (width, height), 1)
        self.red = Image.new("1", (width, height), 1)
        self.draw_black = ImageDraw.Draw(self.black)
        self.draw_red = ImageDraw.Draw(self.red)
        self.draw_black.fontmode = "1"
        self.draw_red.fontmode = "1"

    def hline(
        self,
        x0: int,
        x1: int,
        y: int,
        *,
        thickness: int = 1,
        color: ColorName = "black",
    ) -> None:
        """Draw a solid horizontal line."""
        self.rect(x0, y, x1, y + max(1, thickness) - 1, fill=color)

    def vline(
        self,
        x: int,
        y0: int,
        y1: int,
        *,
        thickness: int = 1,
        color: ColorName = "black",
    ) -> None:
        """Draw a solid vertical line."""
        self.rect(x, y0, x + max(1, thickness) - 1, y1, fill=color)

    def dotted_hline(
        self,
        x0: int,
        x1: int,
        y: int,
        *,
        dash: int = 1,
        gap: int = 2,
        color: ColorName = "black",
    ) -> None:
        """Draw a 1 px dotted horizontal separator."""
        x = x0
        step = max(1, dash) + max(1, gap)
        while x <= x1:
            end_x = min(x + dash - 1, x1)
            self.hline(x, end_x, y, thickness=1, color=color)
            x += step

    def rect(
        self,
        x0: int,
        y0: int,
        x1: int,
        y1: int,
        *,
        fill: ColorName | None = None,
        outline: ColorName | None = None,
        width: int = 1,
    ) -> None:
        """Draw a rectangle on the appropriate 1-bit planes."""
        box = (int(x0), int(y0), int(x1), int(y1))
        if fill == "white":
            self.draw_black.rectangle(box, fill=1)
            self.draw_red.rectangle(box, fill=1)
        elif fill == "black":
            self.draw_black.rectangle(box, fill=0)
            self.draw_red.rectangle(box, fill=1)
        elif fill == "red":
            self.draw_black.rectangle(box, fill=1)
            self.draw_red.rectangle(box, fill=0)

        if outline == "black":
            self.draw_black.rectangle(box, outline=0, width=width)
        elif outline == "red":
            self.draw_red.rectangle(box, outline=0, width=width)
        elif outline == "white":
            self.draw_black.rectangle(box, outline=1, width=width)
            self.draw_red.rectangle(box, outline=1, width=width)

    def pill(
        self,
        x: int,
        y: int,
        label: str,
        font: ImageFont.FreeTypeFont,
        *,
        fill: ColorName | None = "black",
        outline: ColorName | None = None,
        text_color: ColorName = "white",
        pad_x: int = 8,
        pad_y: int = 3,
        radius: int = 3,
    ) -> int:
        """Draw a rounded badge pill and return its total width in pixels."""
        bbox = font.getbbox(label)
        tw = int(bbox[2] - bbox[0])
        th = int(bbox[3] - bbox[1])
        x1 = x + tw + 2 * pad_x
        y1 = y + th + 2 * pad_y
        box = (int(x), int(y), int(x1), int(y1))

        if fill == "black":
            self.draw_black.rounded_rectangle(box, radius=radius, fill=0)
            self.draw_red.rounded_rectangle(box, radius=radius, fill=1)
        elif fill == "red":
            self.draw_black.rounded_rectangle(box, radius=radius, fill=1)
            self.draw_red.rounded_rectangle(box, radius=radius, fill=0)
        elif fill == "white":
            self.draw_black.rounded_rectangle(box, radius=radius, fill=1)
            self.draw_red.rounded_rectangle(box, radius=radius, fill=1)

        if outline == "black":
            self.draw_black.rounded_rectangle(box, radius=radius, outline=0, width=2)
        elif outline == "red":
            self.draw_red.rounded_rectangle(box, radius=radius, outline=0, width=2)

        tx = int(x + pad_x - bbox[0])
        ty = int(y + pad_y - bbox[1])
        self.text((tx, ty), label, font=font, color=text_color)
        return int(x1 - x)

    def text(
        self,
        xy: tuple[int, int],
        value: str,
        font: ImageFont.FreeTypeFont,
        *,
        color: ColorName = "black",
        anchor: str | None = None,
        strikethrough: bool = False,
    ) -> None:
        """Draw crisp 1-bit text without anti-aliasing."""
        kwargs = {"font": font}
        if anchor is not None:
            kwargs["anchor"] = anchor

        if color == "black":
            self.draw_black.text(xy, value, fill=0, **kwargs)
            self.draw_red.text(xy, value, fill=1, **kwargs)
        elif color == "red":
            self.draw_red.text(xy, value, fill=0, **kwargs)
            self.draw_black.text(xy, value, fill=1, **kwargs)
        elif color == "white":
            self.draw_black.text(xy, value, fill=1, **kwargs)
            self.draw_red.text(xy, value, fill=1, **kwargs)

        if strikethrough:
            bbox = self.draw_black.textbbox(xy, value, **kwargs)
            mid_y = (bbox[1] + bbox[3]) // 2
            self.hline(bbox[0], bbox[2], mid_y, thickness=2, color=color)

    def paste_mask(
        self,
        xy: tuple[int, int],
        mask: Image.Image,
        *,
        color: ColorName = "black",
    ) -> None:
        """Blit an active-low 1-bit icon mask (0 = ink, 1 = transparent) onto canvas."""
        ink_alpha = ImageChops.invert(mask.convert("L"))
        x, y = int(xy[0]), int(xy[1])
        if color == "black":
            self.black.paste(0, (x, y), ink_alpha)
            self.red.paste(1, (x, y), ink_alpha)
        elif color == "red":
            self.red.paste(0, (x, y), ink_alpha)
            self.black.paste(1, (x, y), ink_alpha)
        elif color == "white":
            self.black.paste(1, (x, y), ink_alpha)
            self.red.paste(1, (x, y), ink_alpha)

    def normalized_planes(self) -> tuple[Image.Image, Image.Image]:
        """Return ``(black, red)`` 1-bit planes with red masking out black."""
        # Avoid ImageChops.invert() on mode "1" (Pillow quirk returns all 1s).
        # Active-low: red==0 (ink) forces black=1 (white): b | (~r).
        b_raw = self.black.tobytes()
        r_raw = self.red.tobytes()
        all_ones = (1 << (len(b_raw) * 8)) - 1
        b_int = int.from_bytes(b_raw, "big")
        r_int = int.from_bytes(r_raw, "big")
        b_masked = (b_int | (all_ones ^ r_int)).to_bytes(len(b_raw), "big")
        black_clean = Image.frombytes("1", (self.width, self.height), b_masked)
        return black_clean, self.red.copy()

    def to_frame_bytes(self) -> bytes:
        """Serialize both planes as ``96,000`` bytes (Black then Red, MSB-first)."""
        black_clean, red_clean = self.normalized_planes()
        payload = black_clean.tobytes() + red_clean.tobytes()
        if self.width == DISPLAY_WIDTH and self.height == DISPLAY_HEIGHT:
            assert len(payload) == FRAME_BYTES
        return payload

    def to_preview_image(self) -> Image.Image:
        """Compose an exact 3-color RGB image matching the e-ink palette."""
        black_clean, red_clean = self.normalized_planes()
        img = Image.new("RGB", (self.width, self.height), RGB_WHITE)
        black_mask = ImageChops.invert(black_clean.convert("L"))
        red_mask = ImageChops.invert(red_clean.convert("L"))
        img.paste(RGB_BLACK, mask=black_mask)
        img.paste(RGB_RED, mask=red_mask)
        return img

    def to_preview_png(self) -> bytes:
        """Encode the exact 3-color preview as PNG bytes."""
        buf = io.BytesIO()
        self.to_preview_image().save(buf, format="PNG", optimize=True)
        return buf.getvalue()

    def red_ink_ratio(self) -> float:
        """Return fraction of pixels active on the Red plane (target <= 0.05)."""
        _, red_clean = self.normalized_planes()
        red_pixels = red_clean.histogram()[0]
        return red_pixels / (self.width * self.height)
