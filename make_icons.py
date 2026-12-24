#!/usr/bin/env python3
"""Generate the GPU Switcher tray icon (white, for the dark Cutefish panel).

Produces SVG + PNG files in ./icons/ laid out as a user icon-theme overlay:
  icons/Cutefish/apps/{scalable,22}/gpu-switcher.{svg,png}
  icons/Cutefish/apps@2x/22/gpu-switcher.png      (44 px)
  icons/Cutefish/apps@3x/22/gpu-switcher.png      (66 px)
  icons/hicolor/...                               (scalable + 22/24/32/48/64)
"""
import math
import os
import struct
import zlib

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "icons")

COLOR = (255, 255, 255)  # white

# Variantes por estado: sufijo del nombre de icono -> color RGB (None = base).
BADGES = {
    "": None,
    "-intel": (48, 209, 88),      # #30d158 verde
    "-radeon": (255, 159, 10),    # #ff9f0a naranja
    "-pending": (10, 132, 255),   # #0a84ff azul
}
BADGE_HEX = {
    "-intel": "#30d158",
    "-radeon": "#ff9f0a",
    "-pending": "#0a84ff",
}
BADGE_CX, BADGE_CY, BADGE_R = 18.3, 4.1, 2.5

BASE_SVG = """<svg xmlns="http://www.w3.org/2000/svg" width="22" height="22" viewBox="0 0 22 22">
  <g fill="none" stroke="#ffffff" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round">
    <rect x="1.9" y="3.2" width="18.2" height="12.2" rx="2.4"/>
    <path d="M11 15.4v3.2M7.4 18.6h7.2"/>
    <path d="M13.06 6.97a2.9 2.9 0 1 1-4.12 0"/>
    <path d="M11 5.5v4.1"/>
  </g>%s
</svg>
"""


def icon_svg(suffix):
    color = BADGE_HEX.get(suffix)
    badge = ""
    if color:
        badge = ('\n  <circle cx="%.1f" cy="%.1f" r="%.1f" fill="%s"/>'
                 % (BADGE_CX, BADGE_CY, BADGE_R, color))
    return BASE_SVG % badge

# --- geometry (same shapes as the SVG, in a 22x22 box) -----------------------
SW = 1.6  # stroke width
HALF = SW / 2.0


def _len(x, y):
    return math.hypot(x, y)


def sd_round_rect(px, py, cx, cy, hw, hh, r):
    qx = abs(px - cx) - hw + r
    qy = abs(py - cy) - hh + r
    return _len(max(qx, 0.0), max(qy, 0.0)) + min(max(qx, qy), 0.0) - r


def sd_segment(px, py, ax, ay, bx, by):
    pax, pay = px - ax, py - ay
    bax, bay = bx - ax, by - ay
    h = (pax * bax + pay * bay) / (bax * bax + bay * bay)
    h = max(0.0, min(1.0, h))
    return _len(pax - bax * h, pay - bay * h)


def sd_arc(px, py, cx, cy, r, a0, a1):
    """Distance to circular arc from angle a0 to a1 (degrees, screen coords)."""
    vx, vy = px - cx, py - cy
    ang = math.degrees(math.atan2(vy, vx))
    # normalize to be comparable with [a0, a1]
    while ang < a0:
        ang += 360.0
    if ang <= a1:
        return abs(_len(vx, vy) - r)
    # closest endpoint
    e0 = (cx + r * math.cos(math.radians(a0)), cy + r * math.sin(math.radians(a0)))
    e1 = (cx + r * math.cos(math.radians(a1)), cy + r * math.sin(math.radians(a1)))
    return min(_len(px - e0[0], py - e0[1]), _len(px - e1[0], py - e1[1]))


def inside(px, py):
    # monitor outline: rounded rect centred (11, 9.3), 18.2 x 12.2, r 2.4
    if abs(sd_round_rect(px, py, 11.0, 9.3, 9.1, 6.1, 2.4)) <= HALF:
        return True
    # stand column
    if sd_segment(px, py, 11.0, 15.4, 11.0, 18.6) <= HALF:
        return True
    # stand base
    if sd_segment(px, py, 7.4, 18.6, 14.6, 18.6) <= HALF:
        return True
    # power arc: circle centre (11, 9.3), r 2.9, gap at the top
    # centre of the top gap is -90 deg; gap half-angle chosen to match the SVG
    gap = 41.5
    if sd_arc(px, py, 11.0, 9.3, 2.9, -90.0 + gap, 270.0 - gap) <= HALF:
        return True
    # power stem
    if sd_segment(px, py, 11.0, 5.5, 11.0, 9.6) <= HALF:
        return True
    return False


def inside_badge(px, py):
    return _len(px - BADGE_CX, py - BADGE_CY) <= BADGE_R


def render(size, ss=8, badge=None):
    """Render RGBA bytes (size x size) of the icon, supersampled.

    Si badge es una tupla RGB, dibuja el punto de estado encima del icono base.
    """
    out = bytearray()
    n = ss * ss
    step = 22.0 / size
    br, bg, bb = badge if badge else (255, 255, 255)
    for y in range(size):
        out.append(0)  # PNG filter type 0
        for x in range(size):
            hit = 0
            rsum = gsum = bsum = 0
            for sy in range(ss):
                py = (y + (sy + 0.5) / ss) * step
                for sx in range(ss):
                    px = (x + (sx + 0.5) / ss) * step
                    if badge is not None and inside_badge(px, py):
                        hit += 1
                        rsum += br
                        gsum += bg
                        bsum += bb
                    elif inside(px, py):
                        hit += 1
                        rsum += 255
                        gsum += 255
                        bsum += 255
            a = int(round(255.0 * hit / n))
            if badge is None:
                out += bytes((COLOR[0], COLOR[1], COLOR[2], a))
            elif hit:
                out += bytes((int(round(rsum / hit)), int(round(gsum / hit)),
                              int(round(bsum / hit)), a))
            else:
                out += b"\x00\x00\x00\x00"
    return bytes(out)


def write_png(path, size, rgba):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    raw = rgba
    def chunk(tag, data):
        return (struct.pack(">I", len(data)) + tag + data +
                struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF))
    ihdr = struct.pack(">IIBBBBB", size, size, 8, 6, 0, 0, 0)
    png = (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr) +
           chunk(b"IDAT", zlib.compress(raw, 9)) + chunk(b"IEND", b""))
    with open(path, "wb") as f:
        f.write(png)


def write_text(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        f.write(text)


def main():
    cache = {}

    def png(size, badge):
        key = (size, badge)
        if key not in cache:
            cache[key] = render(size, badge=badge)
        return cache[key]

    for suffix, badge in BADGES.items():
        name = "gpu-switcher" + suffix
        svg = icon_svg(suffix)

        # Cutefish theme overlay (used by the compositor/tray)
        write_text(os.path.join(OUT, "Cutefish/apps/scalable/%s.svg" % name), svg)
        write_png(os.path.join(OUT, "Cutefish/apps/22/%s.png" % name), 22, png(22, badge))
        write_png(os.path.join(OUT, "Cutefish/apps@2x/22/%s.png" % name), 44, png(44, badge))
        write_png(os.path.join(OUT, "Cutefish/apps@3x/22/%s.png" % name), 66, png(66, badge))

        # hicolor fallback (and for the app launcher / menus)
        write_text(os.path.join(OUT, "hicolor/scalable/apps/%s.svg" % name), svg)
        for s in (22, 24, 32, 48, 64):
            write_png(os.path.join(OUT, "hicolor/%dx%d/apps/%s.png" % (s, s, name)),
                      s, png(s, badge))
        write_png(os.path.join(OUT, "hicolor/22x22@2/apps/%s.png" % name), 44, png(44, badge))
        write_png(os.path.join(OUT, "hicolor/22x22@3/apps/%s.png" % name), 66, png(66, badge))
    print("icons written to", OUT)


if __name__ == "__main__":
    main()
