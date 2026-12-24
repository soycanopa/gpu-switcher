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

SVG = """<svg xmlns="http://www.w3.org/2000/svg" width="22" height="22" viewBox="0 0 22 22">
  <g fill="none" stroke="#ffffff" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round">
    <rect x="1.9" y="3.2" width="18.2" height="12.2" rx="2.4"/>
    <path d="M11 15.4v3.2M7.4 18.6h7.2"/>
    <path d="M13.06 6.97a2.9 2.9 0 1 1-4.12 0"/>
    <path d="M11 5.5v4.1"/>
  </g>
</svg>
"""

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


def render(size, ss=8):
    """Render RGBA bytes (size x size) of the white icon, supersampled."""
    out = bytearray()
    n = ss * ss
    inv = 1.0 / (size * 22.0)  # pixel-space step in viewBox units
    step = 22.0 / size
    for y in range(size):
        out.append(0)  # PNG filter type 0
        for x in range(size):
            hit = 0
            for sy in range(ss):
                py = (y + (sy + 0.5) / ss) * step
                for sx in range(ss):
                    px = (x + (sx + 0.5) / ss) * step
                    if inside(px, py):
                        hit += 1
            a = int(round(255.0 * hit / n))
            out += bytes((COLOR[0], COLOR[1], COLOR[2], a))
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
    def png(size):
        if size not in cache:
            cache[size] = render(size)
        return cache[size]

    # Cutefish theme overlay (used by the compositor/tray)
    write_text(os.path.join(OUT, "Cutefish/apps/scalable/gpu-switcher.svg"), SVG)
    write_png(os.path.join(OUT, "Cutefish/apps/22/gpu-switcher.png"), 22, png(22))
    write_png(os.path.join(OUT, "Cutefish/apps@2x/22/gpu-switcher.png"), 44, png(44))
    write_png(os.path.join(OUT, "Cutefish/apps@3x/22/gpu-switcher.png"), 66, png(66))

    # hicolor fallback (and for the app launcher / menus)
    write_text(os.path.join(OUT, "hicolor/scalable/apps/gpu-switcher.svg"), SVG)
    for s in (22, 24, 32, 48, 64):
        write_png(os.path.join(OUT, "hicolor/%dx%d/apps/gpu-switcher.png" % (s, s)), s, png(s))
    write_png(os.path.join(OUT, "hicolor/22x22@2/apps/gpu-switcher.png"), 44, png(44))
    write_png(os.path.join(OUT, "hicolor/22x22@3/apps/gpu-switcher.png"), 66, png(66))
    print("icons written to", OUT)


if __name__ == "__main__":
    main()
