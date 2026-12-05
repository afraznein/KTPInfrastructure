"""Draws the site icon and the share card into ../static/, where build_site.py
picks them up. The outputs are committed, so a build needs no Pillow; rerun this
only to change the artwork.

  static/favicon.ico          16/32/48 px, the W mark
  static/assets/icon.svg      the same mark as a vector
  static/assets/icon-180.png  home-screen icon
  static/assets/share.png     1200x630 card for Discord and other unfurls

Usage: python make_share_assets.py [--font-bold PATH] [--font PATH]
The defaults are Consolas, the monospace the site falls back to on Windows.
"""
import argparse
import os

from PIL import Image, ImageDraw, ImageFont

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "..", "static")

BG, INSET, BORDER = "#171c0a", "#101407", "#3d432b"
TEXT, DIM, RUST, MOSS = "#eae7d4", "#b6b299", "#d0513b", "#9fb45c"

# The W as a stroke on a 32-unit grid, so the vector and every raster agree.
W_POINTS = [(7, 10), (11.5, 22.5), (16, 13.5), (20.5, 22.5), (25, 10)]
W_STROKE = 3.4

ICON_SVG = (
    '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 32 32">'
    '<rect x="0.5" y="0.5" width="31" height="31" rx="7" fill="%s" stroke="%s"/>'
    '<polyline points="%s" fill="none" stroke="%s" stroke-width="%s" '
    'stroke-linecap="round" stroke-linejoin="round"/></svg>\n'
    % (BG, BORDER, " ".join("%g,%g" % p for p in W_POINTS), RUST, W_STROKE))


def draw_w(d, scale, ox=0, oy=0):
    pts = [(ox + x * scale, oy + y * scale) for x, y in W_POINTS]
    w = max(1, round(W_STROKE * scale))
    d.line(pts, fill=RUST, width=w, joint="curve")
    r = w / 2
    for x, y in (pts[0], pts[-1]):
        d.ellipse((x - r, y - r, x + r, y + r), fill=RUST)


def icon(size):
    # drawn at 8x and scaled down, so the small sizes are antialiased
    s = size * 8
    im = Image.new("RGBA", (s, s), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    d.rounded_rectangle((0, 0, s - 1, s - 1), radius=round(s * 7 / 32), fill=BG,
                        outline=BORDER, width=max(1, s // 32))
    draw_w(d, s / 32)
    return im.resize((size, size), Image.LANCZOS)


def share(font_bold, font):
    W, H = 1200, 630
    im = Image.new("RGB", (W, H), BG)
    d = ImageDraw.Draw(im)
    d.rounded_rectangle((40, 40, W - 41, H - 41), radius=28, fill=INSET, outline=BORDER, width=2)

    mark = icon(112)
    im.paste(mark, (96, 96), mark)

    small = ImageFont.truetype(font, 26)
    d.rectangle((240, 146, 280, 150), fill=MOSS)
    d.text((296, 148), "THE WORLD SERIES OF DAY OF DEFEAT", font=small, fill=DIM, anchor="lm")

    big = ImageFont.truetype(font_bold, 88)
    x, y = 96, 330
    d.text((x, y), "WSDoD", font=big, fill=RUST, anchor="ls")
    x += d.textlength("WSDoD ", font=big)
    d.text((x, y), "· Philly 2027", font=big, fill=TEXT, anchor="ls")

    mid = ImageFont.truetype(font, 34)
    d.text((96, 410), "Day of Defeat 1.3 LAN", font=mid, fill=TEXT, anchor="ls")
    d.text((96, 460), "TAP Esports Center, Philadelphia", font=mid, fill=DIM, anchor="ls")
    d.text((96, 546), "dodworldseries.com", font=ImageFont.truetype(font_bold, 30),
           fill=MOSS, anchor="ls")
    return im


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--font-bold", default=r"C:\Windows\Fonts\consolab.ttf")
    ap.add_argument("--font", default=r"C:\Windows\Fonts\consola.ttf")
    a = ap.parse_args()
    os.makedirs(os.path.join(OUT, "assets"), exist_ok=True)
    with open(os.path.join(OUT, "assets", "icon.svg"), "w", encoding="utf-8", newline="\n") as f:
        f.write(ICON_SVG)
    icon(48).save(os.path.join(OUT, "favicon.ico"), sizes=[(16, 16), (32, 32), (48, 48)])
    touch = Image.new("RGB", (180, 180), BG)
    touch.paste(icon(180), (0, 0), icon(180))
    touch.save(os.path.join(OUT, "assets", "icon-180.png"), optimize=True)
    share(a.font_bold, a.font).save(os.path.join(OUT, "assets", "share.png"), optimize=True)


if __name__ == "__main__":
    main()
