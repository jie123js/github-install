"""Generate a crisp multi-size Windows .ico icon for GitStore."""
import math
from pathlib import Path
from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parent.parent
OUT_PATH = ROOT / "assets" / "gitstore.ico"


def _lerp_color(c1, c2, t):
    return tuple(int(c1[i] + (c2[i] - c1[i]) * t) for i in range(3))


def make_icon() -> Path:
    size = 512  # Draw at 2x for crisp anti-aliased downscaling
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))

    # Gradient rounded square background (#4f46e5 -> #06b6d4)
    c_start = (79, 70, 229)
    c_end = (6, 182, 212)
    grad = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    px = grad.load()
    for y in range(size):
        for x in range(size):
            t = (x + y) / float(2 * (size - 1))
            r, g, b = _lerp_color(c_start, c_end, t)
            px[x, y] = (r, g, b, 255)

    mask = Image.new("L", (size, size), 0)
    md = ImageDraw.Draw(mask)
    pad = 24
    radius = 108
    md.rounded_rectangle([pad, pad, size - pad, size - pad], radius=radius, fill=255)
    img.paste(grad, (0, 0), mask)

    draw = ImageDraw.Draw(img)

    # Subtle inner border highlight
    draw.rounded_rectangle(
        [pad + 6, pad + 6, size - pad - 6, size - pad - 6],
        radius=radius - 6,
        outline=(255, 255, 255, 58),
        width=6,
    )

    # Crisp white hexagon emblem
    cx, cy = size / 2, size / 2
    hex_r = 152
    hex_pts = [
        (cx + hex_r * math.cos(math.radians(60 * i - 90)), cy + hex_r * math.sin(math.radians(60 * i - 90)))
        for i in range(6)
    ]
    draw.polygon(hex_pts, fill=(255, 255, 255, 36), outline=(255, 255, 255, 240))
    # Thick outline via line segments with rounded look
    for i in range(6):
        p1 = hex_pts[i]
        p2 = hex_pts[(i + 1) % 6]
        draw.line([p1, p2], fill=(255, 255, 255, 245), width=22)
        draw.ellipse([p1[0] - 11, p1[1] - 11, p1[0] + 11, p1[1] + 11], fill=(255, 255, 255, 245))

    # One-click download arrow inside hexagon
    shaft_w = 24
    draw.rounded_rectangle([cx - shaft_w / 2, cy - 78, cx + shaft_w / 2, cy + 32], radius=12, fill=(255, 255, 255, 255))
    arrow_pts = [(cx - 64, cy + 2), (cx + 64, cy + 2), (cx, cy + 72)]
    draw.polygon(arrow_pts, fill=(255, 255, 255, 255))
    # Base tray bar
    draw.rounded_rectangle([cx - 68, cy + 76, cx + 68, cy + 98], radius=11, fill=(255, 255, 255, 255))

    OUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    sizes = [(16, 16), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)]
    img.resize((256, 256), Image.Resampling.LANCZOS).save(OUT_PATH, format="ICO", sizes=sizes)
    print(f"Generated icon: {OUT_PATH} ({OUT_PATH.stat().st_size} bytes)")
    return OUT_PATH


if __name__ == "__main__":
    make_icon()
