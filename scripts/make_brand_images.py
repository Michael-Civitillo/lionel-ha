#!/usr/bin/env python3
"""Generate the brand images (icon.png, icon@2x.png, logo.png) with Pillow.

The icon is a simple locomotive silhouette in Lionel-like orange on dark blue.
It is deliberately generic so it does not reproduce any Lionel artwork.
"""

from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw

BACKGROUND = (12, 44, 92, 255)
ORANGE = (244, 121, 32, 255)
LIGHT = (255, 214, 120, 255)
DARK = (8, 28, 60, 255)


def draw_icon(size: int) -> Image.Image:
    """Draw the icon at the requested size."""
    scale = size / 256
    image = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)

    def box(x0: float, y0: float, x1: float, y1: float) -> tuple[float, float, float, float]:
        return (x0 * scale, y0 * scale, x1 * scale, y1 * scale)

    draw.rounded_rectangle(box(0, 0, 256, 256), radius=56 * scale, fill=BACKGROUND)
    # Rails
    draw.rectangle(box(24, 206, 232, 214), fill=DARK)
    # Boiler and cab
    draw.rounded_rectangle(box(48, 110, 168, 166), radius=20 * scale, fill=ORANGE)
    draw.rounded_rectangle(box(150, 76, 214, 170), radius=14 * scale, fill=ORANGE)
    draw.rectangle(box(162, 92, 202, 124), fill=BACKGROUND)
    # Smoke stack and dome
    draw.rectangle(box(70, 76, 96, 116), fill=ORANGE)
    draw.ellipse(box(112, 92, 144, 118), fill=ORANGE)
    # Headlight
    draw.ellipse(box(36, 124, 60, 148), fill=LIGHT)
    # Frame and wheels
    draw.rectangle(box(40, 162, 220, 178), fill=ORANGE)
    for cx in (72, 118, 164, 204):
        draw.ellipse(box(cx - 18, 172, cx + 18, 208), fill=ORANGE)
        draw.ellipse(box(cx - 7, 183, cx + 7, 197), fill=BACKGROUND)
    # Smoke puffs
    for cx, cy, r in ((84, 54, 14), (104, 40, 11), (124, 30, 8)):
        draw.ellipse(box(cx - r, cy - r, cx + r, cy + r), fill=LIGHT)
    return image


def main() -> None:
    root = Path(__file__).resolve().parent.parent
    # Repository level assets (for HACS and a future home-assistant/brands pull request).
    out = root / "brand"
    out.mkdir(exist_ok=True)
    draw_icon(256).save(out / "icon.png")
    draw_icon(512).save(out / "icon@2x.png")
    draw_icon(256).save(out / "logo.png")
    draw_icon(512).save(out / "logo@2x.png")
    # Local brand images picked up by Home Assistant 2026.3 and newer.
    local = root / "custom_components" / "lionchief" / "brand"
    local.mkdir(exist_ok=True)
    draw_icon(256).save(local / "icon.png")
    draw_icon(512).save(local / "icon@2x.png")
    print(f"wrote brand images to {out} and {local}")


if __name__ == "__main__":
    main()
