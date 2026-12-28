"""Generate GreatChess app icon assets matching the game's frosted-glass aesthetic.

Outputs:
  assets/icon_1024.png   (1024x1024 master)
  assets/icon.png        (512x512 desktop / Android icon)
  assets/icon.ico        (multi-size Windows icon)
  assets/icon.icns       (macOS app bundle icon)
  assets/presplash.png   (1280x800 Android launch screen)
"""
import math
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from PIL import Image, ImageDraw, ImageFilter  # noqa: E402
from pieces_data import KNIGHT, SHAPES  # noqa: E402

ASSETS = os.path.join(ROOT, "assets")


def _lerp(a, b, t):
    return a + (b - a) * t


def _draw_bg(size):
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    px = img.load()
    # Soft dark-indigo gradient matching Background in gfx.py
    c0 = (16, 19, 38)
    c1 = (32, 26, 68)
    for y in range(size):
        ty = y / max(1, size - 1)
        for x in range(size):
            tx = x / max(1, size - 1)
            t = min(1.0, max(0.0, 0.55 * ty + 0.45 * tx))
            px[x, y] = (
                int(_lerp(c0[0], c1[0], t)),
                int(_lerp(c0[1], c1[1], t)),
                int(_lerp(c0[2], c1[2], t)),
                255,
            )

    # Subtle cyan and violet atmospheric orbs
    glow = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    gd = ImageDraw.Draw(glow)
    gd.ellipse(
        (-int(size * 0.12), -int(size * 0.12), int(size * 0.72), int(size * 0.72)),
        fill=(92, 180, 255, 115),
    )
    gd.ellipse(
        (int(size * 0.36), int(size * 0.34), int(size * 1.15), int(size * 1.12)),
        fill=(168, 118, 255, 105),
    )
    gd.ellipse(
        (int(size * 0.25), int(size * 0.58), int(size * 0.85), int(size * 1.10)),
        fill=(255, 214, 102, 48),
    )
    glow = glow.filter(ImageFilter.GaussianBlur(size * 0.16))
    img = Image.alpha_composite(img, glow)

    # Rounded square mask (macOS / modern icon silhouette)
    mask = Image.new("L", (size, size), 0)
    md = ImageDraw.Draw(mask)
    pad = int(size * 0.04)
    rad = int(size * 0.22)
    md.rounded_rectangle((pad, pad, size - pad, size - pad), radius=rad, fill=255)
    out = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    out.paste(img, (0, 0), mask)
    return out, (pad, pad, size - pad, size - pad), rad


def _draw_knight_layer(size, box_scale=0.66, y_shift=0.0):
    # Render on 2x supersampled canvas for ultra-clean vector edges
    S = size * 2
    layer = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)

    ops = SHAPES[KNIGHT]  # 100x100 coordinate space from pieces_data.py
    unit = (S * box_scale) / 100.0
    ox = (S - 100.0 * unit) * 0.5
    oy = (S - 100.0 * unit) * (0.5 + y_shift)

    def pt(x, y):
        return (ox + x * unit, oy + y * unit)

    fill_col = (244, 247, 255, 255)
    base_col = (228, 235, 252, 255)
    stroke_col = (26, 32, 62, 255)
    sw = max(2, int(unit * 2.6))

    for idx, op in enumerate(ops):
        kind = op[0]
        if kind == "poly":
            pts = [pt(x, y) for x, y in op[1]]
            if len(pts) >= 3:
                d.polygon(pts, fill=fill_col if idx == 0 else base_col)
                d.line(pts + [pts[0]], fill=stroke_col, width=sw, joint="curve")
        elif kind == "detail_circle":
            cx, cy, r = op[1], op[2], op[3]
            x0, y0 = pt(cx - r, cy - r)
            x1, y1 = pt(cx + r, cy + r)
            d.ellipse((x0, y0, x1, y1), fill=stroke_col)
        elif kind == "line":
            p1, p2 = pt(*op[1]), pt(*op[2])
            d.line([p1, p2], fill=stroke_col, width=max(2, int(unit * 2.2)))

    return layer.resize((size, size), Image.Resampling.LANCZOS)


def build_icon(size=1024):
    base, rect, rad = _draw_bg(size)
    draw = ImageDraw.Draw(base)

    # Frosted inner glass panel
    inset = int(size * 0.13)
    glass_rect = (inset, inset, size - inset, size - inset)
    glass = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    gd = ImageDraw.Draw(glass)
    gd.rounded_rectangle(
        glass_rect,
        radius=int(size * 0.16),
        fill=(255, 255, 255, 26),
        outline=(255, 255, 255, 92),
        width=max(2, int(size * 0.008)),
    )
    # Subtle 2x2 chessboard watermark inside the glass panel
    gx0, gy0, gx1, gy1 = glass_rect
    gw, gh = gx1 - gx0, gy1 - gy0
    sq = gw // 2
    checker = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    cd = ImageDraw.Draw(checker)
    cd.rectangle((gx0, gy0, gx0 + sq, gy0 + sq), fill=(255, 255, 255, 16))
    cd.rectangle((gx0 + sq, gy0 + sq, gx1, gy1), fill=(255, 255, 255, 16))
    cmask = Image.new("L", (size, size), 0)
    ImageDraw.Draw(cmask).rounded_rectangle(glass_rect, radius=int(size * 0.16), fill=255)
    glass.paste(Image.alpha_composite(glass, checker), (0, 0), cmask)
    base = Image.alpha_composite(base, glass)

    # Subtle outer glass border
    edge = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    ImageDraw.Draw(edge).rounded_rectangle(
        rect,
        radius=rad,
        outline=(255, 255, 255, 68),
        width=max(2, int(size * 0.01)),
    )
    base = Image.alpha_composite(base, edge)

    # Knight soft drop shadow + gold rim glow
    knight = _draw_knight_layer(size, box_scale=0.60, y_shift=0.01)
    alpha = knight.split()[3]

    shadow = Image.new("RGBA", (size, size), (8, 10, 24, 0))
    shadow.putalpha(alpha.point(lambda a: int(a * 0.55)))
    shadow = shadow.filter(ImageFilter.GaussianBlur(size * 0.025))
    shadow_shifted = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    shadow_shifted.paste(shadow, (0, int(size * 0.022)))
    base = Image.alpha_composite(base, shadow_shifted)

    halo = Image.new("RGBA", (size, size), (255, 214, 102, 0))
    halo.putalpha(alpha.point(lambda a: int(a * 0.30)))
    halo = halo.filter(ImageFilter.GaussianBlur(size * 0.032))
    base = Image.alpha_composite(base, halo)

    base = Image.alpha_composite(base, knight)

    # Tiny golden sparkle dot in top-right of glass card
    sx, sy = int(size * 0.76), int(size * 0.24)
    sr = int(size * 0.034)
    sp = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    sd = ImageDraw.Draw(sp)
    sd.ellipse((sx - sr * 3, sy - sr * 3, sx + sr * 3, sy + sr * 3), fill=(255, 214, 102, 110))
    sp = sp.filter(ImageFilter.GaussianBlur(sr * 1.4))
    ImageDraw.Draw(sp).ellipse((sx - sr, sy - sr, sx + sr, sy + sr), fill=(255, 224, 128, 255))
    base = Image.alpha_composite(base, sp)

    return base


def build_presplash(icon, w=1280, h=800):
    bg = Image.new("RGBA", (w, h), (16, 19, 38, 255))
    glow = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    gd = ImageDraw.Draw(glow)
    gd.ellipse((w // 2 - 420, h // 2 - 360, w // 2 + 120, h // 2 + 220), fill=(92, 180, 255, 70))
    gd.ellipse((w // 2 - 80, h // 2 - 220, w // 2 + 440, h // 2 + 340), fill=(168, 118, 255, 65))
    glow = glow.filter(ImageFilter.GaussianBlur(140))
    bg = Image.alpha_composite(bg, glow)
    small = icon.resize((220, 220), Image.Resampling.LANCZOS)
    bg.paste(small, ((w - 220) // 2, (h - 220) // 2), small)
    return bg.convert("RGB")


def main():
    os.makedirs(ASSETS, exist_ok=True)
    icon_1024 = build_icon(1024)
    icon_1024.save(os.path.join(ASSETS, "icon_1024.png"))
    icon_512 = icon_1024.resize((512, 512), Image.Resampling.LANCZOS)
    icon_512.save(os.path.join(ASSETS, "icon.png"))

    icon_1024.save(
        os.path.join(ASSETS, "icon.ico"),
        format="ICO",
        sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)],
    )
    icon_1024.save(os.path.join(ASSETS, "icon.icns"), format="ICNS")
    build_presplash(icon_1024).save(os.path.join(ASSETS, "presplash.png"))
    print("Generated icons in", ASSETS)


if __name__ == "__main__":
    main()
