"""
مولّد خلفيات بطاقة /profile (يُشغَّل مرة وحدة عندك، النتيجة ملفات JPG داخل assets/backgrounds).
    python tools/make_backgrounds.py            ← يولّد الكل
    python tools/make_backgrounds.py aurora set_minecraft   ← يولّد خلفيات محددة
يحتاج numpy + Pillow (للتوليد فقط، البوت نفسه ما يحتاج numpy).
كل الرسوم أصلية بالكود (ألوان وأجواء مستوحاة)، بدون شعارات أو شخصيات أي عمل.
"""
import math
import os
import sys

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

W, H = 1400, 588
OUT = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "assets", "backgrounds")


# ───────────────────────── أدوات ─────────────────────────
def to_img(a):
    return Image.fromarray((np.clip(a, 0, 1) * 255).astype("uint8"))


def from_img(im):
    return np.asarray(im.convert("RGB"), dtype=np.float32) / 255


def blur(a, r):
    return from_img(to_img(a).filter(ImageFilter.GaussianBlur(r)))


def vgrad(stops):
    y = np.linspace(0, 1, H, dtype=np.float32)[:, None]
    out = np.zeros((H, W, 3), np.float32)
    for c in range(3):
        out[:, :, c] = np.interp(y, [s[0] for s in stops], [s[1][c] / 255 for s in stops])
    return out


def dgrad(stops, angle=35):
    X, Y = np.meshgrid(np.linspace(0, 1, W, dtype=np.float32), np.linspace(0, 1, H, dtype=np.float32))
    a = math.radians(angle)
    t = X * math.cos(a) * (W / H) + Y * math.sin(a)
    t = (t - t.min()) / (t.max() - t.min())
    out = np.zeros((H, W, 3), np.float32)
    for c in range(3):
        out[:, :, c] = np.interp(t, [s[0] for s in stops], [s[1][c] / 255 for s in stops])
    return out


def fbm(seed, scale=4, octaves=5, persistence=0.5):
    r = np.random.default_rng(seed)
    out = np.zeros((H, W), np.float32)
    amp, tot = 1.0, 0.0
    for o in range(octaves):
        gw = max(2, int(scale * (2 ** o)))
        gh = max(2, int(scale * (2 ** o) * H / W))
        g = (r.random((gh, gw)) * 255).astype("uint8")
        im = Image.fromarray(g).resize((W, H), Image.BICUBIC)
        out += np.asarray(im, dtype=np.float32) / 255 * amp
        tot += amp
        amp *= persistence
    out /= tot
    return (out - out.min()) / (out.max() - out.min() + 1e-6)


def screen(a, b):
    return 1 - (1 - a) * (1 - b)


def vignette(a, strength=0.5, color=(0, 0, 0)):
    X, Y = np.meshgrid(np.linspace(-1, 1, W, dtype=np.float32), np.linspace(-1, 1, H, dtype=np.float32))
    d = np.clip((X ** 2 * 0.7 + Y ** 2) / 1.4, 0, 1)[..., None]
    col = np.array(color, np.float32)[None, None, :] / 255
    return a * (1 - d * strength) + col * d * strength


def add_stars(a, n, seed, big=6):
    r = np.random.default_rng(seed)
    im = to_img(a)
    d = ImageDraw.Draw(im, "RGBA")
    glow = Image.new("RGB", (W, H), (0, 0, 0))
    gd = ImageDraw.Draw(glow)
    for i in range(n):
        x, y = r.random() * W, r.random() * H
        rad = float(r.choice([0.8, 1.0, 1.3, 1.8], p=[0.4, 0.3, 0.2, 0.1]))
        al = int(120 + r.random() * 135)
        tint = [(255, 255, 255), (200, 220, 255), (255, 230, 200)][int(r.integers(3))]
        d.ellipse((x - rad, y - rad, x + rad, y + rad), fill=tint + (al,))
    for i in range(big):
        x, y = r.random() * W, r.random() * H
        gd.ellipse((x - 5, y - 5, x + 5, y + 5), fill=(255, 255, 255))
        d.line((x - 14, y, x + 14, y), fill=(255, 255, 255, 140), width=1)
        d.line((x, y - 14, x, y + 14), fill=(255, 255, 255, 140), width=1)
    glow = glow.filter(ImageFilter.GaussianBlur(5))
    return screen(from_img(im), from_img(glow) * 0.8)


def layer():
    im = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    return im, ImageDraw.Draw(im)


def over(a, im):
    """يلصق طبقة RGBA فوق مصفوفة."""
    base = to_img(a).convert("RGBA")
    return from_img(Image.alpha_composite(base, im).convert("RGB"))


def wave1d(seed, n=6, amp=1.0):
    r = np.random.default_rng(seed)
    x = np.linspace(0, 1, W, dtype=np.float32)
    y = np.zeros(W, np.float32)
    for k in range(n):
        y += (r.random() * 0.7 + 0.3) / (k + 1) * np.sin(2 * np.pi * x * (k + 1) * (0.6 + r.random()) + r.random() * 6.28)
    return y / (np.abs(y).max() + 1e-6) * amp


def ridge(seed, base_y, amp, n=7):
    return base_y + wave1d(seed, n, amp)


def fill_below(a, ycurve, color, soft=1.2, shade=None):
    Y = np.arange(H, dtype=np.float32)[:, None]
    m = np.clip((Y - ycurve[None, :]) / soft, 0, 1)[..., None]
    col = np.array(color, np.float32)[None, None, :] / 255
    if shade is not None:
        col = col * shade
    return a * (1 - m) + col * m


# ───────────────────────── الخلفيات العامة ─────────────────────────
def bg_aurora():
    base = vgrad([(0, (4, 8, 24)), (0.6, (8, 20, 44)), (1, (14, 30, 58))])
    X = np.linspace(0, 1, W, dtype=np.float32)[None, :]
    Y = np.arange(H, dtype=np.float32)[:, None]
    r = np.random.default_rng(3)
    acc = np.zeros((H, W, 3), np.float32)
    cols = [((0.2, 1.0, 0.55), (0.1, 0.6, 0.95)), ((0.1, 0.85, 0.85), (0.65, 0.3, 1.0)), ((0.35, 1.0, 0.7), (0.95, 0.4, 0.9))]
    for i, (c1, c2) in enumerate(cols):
        ph, fr = r.random() * 6.28, 1.1 + i * 0.7
        yc = H * (0.42 + 0.07 * i) + 55 * np.sin(2 * np.pi * X * fr + ph) + 28 * np.sin(2 * np.pi * X * fr * 2.3 + ph * 1.7)
        sig = 70 + 28 * np.sin(2 * np.pi * X * 1.5 + ph)
        d = (Y - yc) / sig
        inten = np.exp(-d ** 2) * (0.55 + 0.45 * np.sin(2 * np.pi * X * (3 + i) + ph))
        t = np.clip(d * 0.5 + 0.5, 0, 1)[..., None]
        col = np.array(c1)[None, None, :] * (1 - t) + np.array(c2)[None, None, :] * t
        streak = (0.75 + 0.25 * np.sin(X * np.pi * 190 + ph * 3))[..., None]
        acc += col * inten[..., None] * streak * 0.95
    img = blur(np.clip(base + acc, 0, 1), 2.5)
    return add_stars(img, 280, 7)


def bg_sunset():
    img = vgrad([(0, (36, 18, 88)), (0.30, (176, 52, 128)), (0.58, (255, 132, 66)), (0.66, (255, 196, 112)), (1, (60, 20, 80))])
    X, Y = np.meshgrid(np.arange(W, dtype=np.float32), np.arange(H, dtype=np.float32))
    cx, cy = W * 0.72, H * 0.60
    dist = np.sqrt((X - cx) ** 2 + (Y - cy) ** 2)
    glow = np.exp(-(dist / 190) ** 2)[..., None] * np.array([1.0, 0.72, 0.42]) * 0.9
    disk = np.clip((115 - dist) / 3, 0, 1)[..., None] * np.array([1.0, 0.93, 0.72])
    img = np.clip(img + glow, 0, 1) * (1 - disk) + disk
    for i in range(6):
        yc = ridge(20 + i, H * (0.64 + 0.065 * i), 9 + 5 * i, 5)
        t = i / 5
        col = (int(150 - 110 * t), int(52 - 36 * t), int(110 - 60 * t))
        shade = (1 - 0.35 * np.clip((np.arange(H)[:, None] - H * 0.6) / (H * 0.4), 0, 1))[..., None]
        img = fill_below(img, yc, col, 1.5, shade if i == 5 else None)
    return vignette(blur(img, 0.8), 0.3)


def bg_synthwave():
    img = vgrad([(0, (14, 4, 40)), (0.35, (70, 12, 100)), (0.60, (230, 60, 130)), (0.605, (24, 6, 50)), (1, (10, 2, 28))])
    img = add_stars(img, 160, 11, 3)
    X, Y = np.meshgrid(np.arange(W, dtype=np.float32), np.arange(H, dtype=np.float32))
    y0 = H * 0.605
    cx, cy, r = W * 0.5, y0 - 4, 175
    inside = (np.sqrt((X - cx) ** 2 + (Y - cy) ** 2) < r) & (Y < y0)
    t = np.clip((Y - (cy - r)) / (r * 1.0), 0, 1)[..., None]
    sun = np.array([1.0, 0.86, 0.3]) * (1 - t) + np.array([1.0, 0.2, 0.55]) * t
    cut = np.ones((H, W), bool)
    for k in range(8):
        yy = cy - 10 + k * 20 + k * k * 1.2
        cut &= ~((Y > yy) & (Y < yy + 3 + k * 1.6))
    m = (inside & cut)[..., None]
    img = np.where(m, sun, img)
    glow = blur(np.where(inside[..., None], sun, 0).astype(np.float32), 22)
    img = screen(img, glow * 0.55)
    gl, gd = layer()
    for k in range(-26, 27):
        xb = W * 0.5 + k * 120
        gd.line((W * 0.5, y0, xb, H), fill=(0, 230, 255, 190), width=2)
    for i in range(1, 15):
        y = y0 + (H - y0) * (i / 15) ** 2.1
        gd.line((0, y, W, y), fill=(255, 60, 200, 210), width=2)
    gl_glow = gl.filter(ImageFilter.GaussianBlur(3))
    img = over(img, gl_glow)
    img = over(img, gl)
    return vignette(img, 0.35)


def bg_bokeh():
    img = dgrad([(0, (8, 8, 28)), (0.5, (34, 12, 56)), (1, (12, 20, 52))], 30)
    r = np.random.default_rng(5)
    pal = [(255, 120, 190), (120, 200, 255), (255, 210, 120), (170, 130, 255), (120, 255, 210)]
    big, bd = layer()
    small, sd = layer()
    for i in range(46):
        x, y, rad = r.random() * W, r.random() * H, float(r.choice([22, 34, 50, 70, 96]))
        c = pal[r.integers(len(pal))]
        a = int(40 + r.random() * 90)
        (bd if rad > 40 else sd).ellipse((x - rad, y - rad, x + rad, y + rad), fill=c + (a,), outline=c + (min(255, a + 80),), width=2)
    img = over(img, big.filter(ImageFilter.GaussianBlur(5)))
    img = over(img, small.filter(ImageFilter.GaussianBlur(1.2)))
    return vignette(img, 0.35)


def bg_lowpoly():
    r = np.random.default_rng(8)
    cols, rows = 18, 9
    cw, ch = W / (cols - 5), H / (rows - 5)
    pts = [[((c - 2) * cw + r.uniform(-0.32, 0.32) * cw, (rr - 2) * ch + r.uniform(-0.32, 0.32) * ch) for c in range(cols)] for rr in range(rows)]
    base = dgrad([(0, (16, 190, 170)), (0.5, (70, 60, 220)), (1, (225, 40, 130))], 25)
    im = Image.new("RGB", (W, H))
    d = ImageDraw.Draw(im)
    for rr in range(rows - 1):
        for c in range(cols - 1):
            a, b, cc, dd_ = pts[rr][c], pts[rr][c + 1], pts[rr + 1][c + 1], pts[rr + 1][c]
            for tri in ((a, b, cc), (a, cc, dd_)) if (rr + c) % 2 else ((a, b, dd_), (b, cc, dd_)):
                mx = int(sum(p[0] for p in tri) / 3)
                my = int(sum(p[1] for p in tri) / 3)
                mx, my = min(W - 1, max(0, mx)), min(H - 1, max(0, my))
                col = base[my, mx] * r.uniform(0.82, 1.12)
                d.polygon(tri, fill=tuple(int(v * 255) for v in np.clip(col, 0, 1)))
    return vignette(from_img(im), 0.4)


def bg_topo():
    img = vgrad([(0, (6, 20, 36)), (1, (8, 44, 58))])
    v = fbm(4, 3, 5) * 18
    f = np.abs((v % 1) - 0.5)
    line = np.exp(-(f / 0.055) ** 2)
    major = np.exp(-(f / 0.085) ** 2) * ((np.floor(v) % 4) == 0)
    L = (line * 0.5 + major * 0.9)[..., None] * np.array([0.35, 0.95, 0.8])
    img = np.clip(img + L, 0, 1)
    img = screen(img, blur(np.clip(L * 1.6, 0, 1), 4) * 0.6)
    return vignette(img, 0.4)


def bg_hexgrid():
    img = dgrad([(0, (6, 10, 34)), (1, (14, 26, 70))], 30)
    r = np.random.default_rng(12)
    gl, gd = layer()
    s = 38
    hh = s * math.sqrt(3)
    for col in range(-1, int(W / (1.5 * s)) + 2):
        for row in range(-1, int(H / hh) + 2):
            cx = col * 1.5 * s
            cy = row * hh + (hh / 2 if col % 2 else 0)
            pts = [(cx + s * math.cos(math.radians(60 * k)), cy + s * math.sin(math.radians(60 * k))) for k in range(6)]
            focus = math.hypot(cx - W * 0.78, cy - H * 0.45) / (W * 0.55)
            al = int(max(20, 150 - focus * 150))
            gd.polygon(pts, outline=(90, 170, 255, al))
            if r.random() < 0.13:
                c = [(0, 220, 255), (255, 70, 200), (140, 120, 255)][r.integers(3)]
                gd.polygon(pts, fill=c + (int(30 + r.random() * 90),), outline=c + (210,))
    img = over(img, gl.filter(ImageFilter.GaussianBlur(4)))
    img = over(img, gl)
    return vignette(img, 0.35)


def bg_nebula():
    a, b, c = fbm(21, 3, 6), fbm(22, 4, 5), fbm(23, 2, 6)
    img = vgrad([(0, (4, 4, 16)), (1, (8, 6, 24))])
    img += (a ** 2.2)[..., None] * np.array([0.55, 0.14, 0.85]) * 1.1
    img += (b ** 2.4)[..., None] * np.array([0.10, 0.35, 0.95]) * 1.0
    img += (c ** 3.2)[..., None] * np.array([1.0, 0.35, 0.65]) * 0.9
    img = np.clip(img, 0, 1)
    return add_stars(img, 520, 9, 10)


def bg_mountains():
    img = vgrad([(0, (10, 12, 40)), (0.5, (50, 36, 96)), (0.8, (150, 90, 150)), (1, (230, 150, 150))])
    X, Y = np.meshgrid(np.arange(W, dtype=np.float32), np.arange(H, dtype=np.float32))
    mx, my = W * 0.74, H * 0.24
    dist = np.sqrt((X - mx) ** 2 + (Y - my) ** 2)
    img = np.clip(img + np.exp(-(dist / 120) ** 2)[..., None] * np.array([0.9, 0.85, 0.7]) * 0.5, 0, 1)
    moon = np.clip((46 - dist) / 2, 0, 1)[..., None]
    img = img * (1 - moon) + np.array([1.0, 0.97, 0.88]) * moon
    img = add_stars(img, 200, 14, 3)
    for i in range(5):
        yc = ridge(30 + i, H * (0.56 + 0.08 * i), 40 - 4 * i, 7)
        t = i / 4
        col = (int(70 - 56 * t), int(56 - 44 * t), int(110 - 80 * t))
        img = fill_below(img, yc, col, 1.4)
        mist = np.exp(-((np.arange(H)[:, None] - yc[None, :] - 18) / 38) ** 2)[..., None]
        img = np.clip(img + mist * 0.10 * np.array([1, 0.8, 1]) * (1 - t * 0.5), 0, 1)
    return vignette(img, 0.3)


def bg_liquid():
    n1, n2, n3 = fbm(31, 2, 4), fbm(32, 3, 4), fbm(33, 2, 3)
    X = np.linspace(0, 1, W, dtype=np.float32)[None, :]
    t = (n1 * 2.6 + n2 * 1.4 + X * 0.9 + n3 * 0.8) % 1.0
    stops = [(0, (14, 20, 120)), (0.25, (200, 40, 170)), (0.5, (255, 130, 70)), (0.75, (30, 200, 230)), (1, (14, 20, 120))]
    out = np.zeros((H, W, 3), np.float32)
    for c in range(3):
        out[:, :, c] = np.interp(t, [s[0] for s in stops], [s[1][c] / 255 for s in stops])
    return vignette(blur(out, 1.5), 0.35)


def bg_rays():
    img = dgrad([(0, (8, 8, 30)), (1, (32, 14, 62))], 40)
    r = np.random.default_rng(15)
    gl, gd = layer()
    pal = [(120, 80, 255), (255, 80, 160), (80, 200, 255)]
    for i in range(16):
        x0 = r.uniform(-200, W)
        wid = r.uniform(30, 150)
        c = pal[r.integers(3)]
        gd.polygon([(x0, 0), (x0 + wid, 0), (x0 + wid - 420, H), (x0 - 420, H)], fill=c + (int(r.uniform(18, 70)),))
    img = over(img, gl.filter(ImageFilter.GaussianBlur(8)))
    dust, dd = layer()
    for i in range(160):
        x, y = r.uniform(0, W), r.uniform(0, H)
        dd.ellipse((x - 1.5, y - 1.5, x + 1.5, y + 1.5), fill=(255, 255, 255, int(r.uniform(40, 160))))
    return vignette(over(img, dust.filter(ImageFilter.GaussianBlur(0.8))), 0.35)


def bg_blossom():
    img = vgrad([(0, (70, 34, 108)), (0.5, (190, 100, 170)), (1, (255, 190, 200))])
    r = np.random.default_rng(17)
    far, fd = layer()
    near, nd = layer()

    def petal(d, x, y, s, rot, col):
        pts = []
        for k in range(24):
            a = 2 * math.pi * k / 24
            rx, ry = s, s * 0.55
            px, py = rx * math.cos(a), ry * math.sin(a) * (1 + 0.25 * math.cos(a))
            pts.append((x + px * math.cos(rot) - py * math.sin(rot), y + px * math.sin(rot) + py * math.cos(rot)))
        d.polygon(pts, fill=col)

    for i in range(70):
        petal(fd, r.uniform(0, W), r.uniform(0, H), r.uniform(8, 18), r.uniform(0, 6.28), (255, 205, 225, int(r.uniform(90, 200))))
    for i in range(16):
        petal(nd, r.uniform(0, W), r.uniform(0, H), r.uniform(34, 70), r.uniform(0, 6.28), (255, 190, 215, int(r.uniform(90, 160))))
    img = over(img, far.filter(ImageFilter.GaussianBlur(0.8)))
    img = over(img, near.filter(ImageFilter.GaussianBlur(7)))
    return vignette(img, 0.3)


GENERIC = dict(aurora=bg_aurora, sunset=bg_sunset, synthwave=bg_synthwave, bokeh=bg_bokeh, lowpoly=bg_lowpoly, topo=bg_topo,
               hexgrid=bg_hexgrid, nebula=bg_nebula, mountains=bg_mountains, liquid=bg_liquid, rays=bg_rays, blossom=bg_blossom)


# ───────────────────────── خلفيات الأطقم (أجواء وألوان مستوحاة فقط) ─────────────────────────
def grid_xy():
    return np.meshgrid(np.arange(W, dtype=np.float32), np.arange(H, dtype=np.float32))


def grain(a, amt=0.03, seed=0):
    n = np.random.default_rng(seed).normal(0, amt, (H, W, 1)).astype(np.float32)
    return np.clip(a + n, 0, 1)


def polyline(d, pts, color, w0=3.0, w1=1.0):
    n = len(pts) - 1
    for i in range(n):
        w = w0 + (w1 - w0) * i / max(1, n - 1)
        d.line((pts[i], pts[i + 1]), fill=color, width=max(1, int(round(w))))


def bg_among_us():
    img = vgrad([(0, (5, 6, 20)), (1, (10, 8, 30))])
    a, b = fbm(41, 3, 6), fbm(42, 3, 5)
    img = np.clip(img + (a ** 2.6)[..., None] * np.array([0.55, 0.08, 0.2]) * 0.9 + (b ** 2.8)[..., None] * np.array([0.05, 0.45, 0.6]) * 0.8, 0, 1)
    img = add_stars(img, 420, 41, 8)
    X, Y = grid_xy()
    cx, cy, r = W * 0.80, H * 0.64, 215
    nx, ny = (X - cx) / r, (Y - cy) / r
    d2 = nx ** 2 + ny ** 2
    nz = np.sqrt(np.clip(1 - d2, 0, 1))
    shade = np.clip(nx * -0.5 + ny * -0.55 + nz * 0.65, 0, 1)
    bands = fbm(43, 2, 4)
    surf = np.array([0.10, 0.62, 0.60]) * (0.6 + 0.4 * bands[..., None]) + np.array([0.04, 0.10, 0.22]) * (1 - bands[..., None])
    planet = surf * (0.10 + 0.95 * shade[..., None] ** 0.9)
    rim = (np.clip(1 - nz, 0, 1) ** 3)[..., None] * np.array([0.2, 0.9, 1.0]) * 0.9
    m = np.clip((1 - np.sqrt(d2)) * r / 2, 0, 1)[..., None]
    img = img * (1 - m) + np.clip(planet + rim * (d2 < 1)[..., None], 0, 1) * m
    img = screen(img, blur(np.where((d2 < 1.0)[..., None], 0, 1) * 0 + (np.exp(-np.maximum(np.sqrt(d2) - 1, 0) * 6))[..., None] * np.array([0.1, 0.5, 0.6]) * 0.35, 6))
    gl, gd = layer()
    for x0, col in ((60, (255, 60, 60, 230)), (110, (60, 240, 230, 230)), (160, (255, 60, 60, 230))):
        gd.polygon([(x0, H), (x0 + 22, H), (x0 + 22 + 250, H - 400), (x0 + 250, H - 400)], fill=col)
    img = over(img, gl.filter(ImageFilter.GaussianBlur(10)))
    img = over(img, Image.blend(Image.new("RGBA", (W, H), (0, 0, 0, 0)), gl, 0.45))
    return vignette(img, 0.4)


def bg_cod():
    img = dgrad([(0, (22, 28, 16)), (1, (8, 12, 8))], 40)
    for seed, thr, col in ((51, 0.52, (48, 60, 30)), (52, 0.58, (30, 40, 22)), (53, 0.64, (66, 56, 36))):
        n = fbm(seed, 6, 3)
        m = np.clip((n - thr) * 18, 0, 1)[..., None]
        img = img * (1 - m) + (np.array(col) / 255) * m
    gl, gd = layer()
    for x in range(0, W, 70):
        gd.line((x, 0, x, H), fill=(180, 220, 150, 16))
    for y in range(0, H, 70):
        gd.line((0, y, W, y), fill=(180, 220, 150, 16))
    cx, cy = W * 0.80, H * 0.5
    for rr in range(60, 330, 60):
        gd.ellipse((cx - rr, cy - rr, cx + rr, cy + rr), outline=(255, 170, 40, 120), width=2)
    for k in range(0, 360, 6):
        a = math.radians(k)
        l = 14 if k % 30 == 0 else 7
        gd.line((cx + math.cos(a) * 270, cy + math.sin(a) * 270, cx + math.cos(a) * (270 + l), cy + math.sin(a) * (270 + l)), fill=(255, 170, 40, 180), width=2)
    gd.line((cx - 330, cy, cx + 330, cy), fill=(255, 170, 40, 90), width=1)
    gd.line((cx, cy - 300, cx, cy + 300), fill=(255, 170, 40, 90), width=1)
    gd.polygon([(cx, cy), (cx + math.cos(-0.9) * 270, cy + math.sin(-0.9) * 270), (cx + math.cos(-0.5) * 270, cy + math.sin(-0.5) * 270)], fill=(255, 190, 60, 60))
    r = np.random.default_rng(55)
    for i in range(7):
        x0, y0 = r.uniform(0, W), r.uniform(0, H)
        gd.line((x0, y0, x0 + 260, y0 - 120), fill=(255, 140, 30, 200), width=2)
    img = over(img, gl.filter(ImageFilter.GaussianBlur(4)))
    img = over(img, gl)
    img[::3] *= 0.93
    return vignette(img, 0.5)


def bg_minecraft():
    px = 28
    sky = vgrad([(0, (96, 160, 255)), (1, (196, 228, 255))])
    im = to_img(sky)
    d = ImageDraw.Draw(im)
    r = np.random.default_rng(61)
    cols, rows = W // px + 2, H // px + 2
    d.rectangle((int(W * 0.72), px * 2, int(W * 0.72) + px * 3, px * 5), fill=(255, 244, 170))
    for i in range(7):
        cx, cy = int(r.integers(0, cols)) * px, int(r.integers(1, 6)) * px
        for k in range(int(r.integers(3, 7))):
            d.rectangle((cx + k * px, cy, cx + (k + 1) * px - 1, cy + px - 1), fill=(250, 252, 255))
            if k % 2 == 0:
                d.rectangle((cx + k * px + px, cy - px, cx + (k + 1) * px + px - 1, cy - 1), fill=(244, 248, 255))
    h = 7
    heights = []
    for c in range(cols):
        h = int(np.clip(h + r.integers(-1, 2), 5, 10))
        heights.append(h)
    # تلال بعيدة
    hf = 8
    for c in range(cols):
        hf = int(np.clip(hf + r.integers(-1, 2), 6, 11))
        top = H - hf * px - px * 2
        d.rectangle((c * px, top, c * px + px - 1, H), fill=(110, 150, 170))
    for c, hh in enumerate(heights):
        top = H - hh * px
        for row in range(hh + 1):
            y = top + row * px
            if row == 0:
                base = (92, 168, 58)
            elif row < 3:
                base = (134, 96, 67)
            else:
                base = (126, 126, 128)
            d.rectangle((c * px, y, c * px + px - 1, y + px - 1), fill=base)
            for _ in range(7):
                sx, sy = c * px + int(r.integers(0, px - 6)), y + int(r.integers(0, px - 6))
                dv = int(r.integers(-16, 16))
                d.rectangle((sx, sy, sx + 5, sy + 5), fill=tuple(int(np.clip(v + dv, 0, 255)) for v in base))
            if row >= 3 and r.random() < 0.07:
                ore = [(40, 40, 44), (240, 200, 70), (90, 230, 230)][int(r.integers(3))]
                d.rectangle((c * px + 8, y + 8, c * px + 18, y + 18), fill=ore)
            d.rectangle((c * px, y, c * px + px - 1, y + px - 1), outline=tuple(int(v * 0.78) for v in base))
    for c in range(3, cols - 1, 5):
        top = H - heights[c] * px
        for k in range(4):
            d.rectangle((c * px + 6, top - (k + 1) * px, c * px + px - 7, top - k * px), fill=(104, 74, 44), outline=(78, 54, 30))
        for dx in (-1, 0, 1):
            for dy in range(3):
                x = (c + dx) * px
                y = top - 4 * px - dy * px + px // 2
                d.rectangle((x, y, x + px - 1, y + px - 1), fill=(60, 150, 56), outline=(40, 110, 40))
    return vignette(from_img(im), 0.25)


def bg_roblox():
    img = vgrad([(0, (18, 18, 24)), (1, (40, 12, 16))])
    gl, gd = layer()
    r = np.random.default_rng(71)
    ang = math.radians(-14)
    ca, sa = math.cos(ang), math.sin(ang)
    sz, gap = 74, 12

    def quad(cx, cy, s):
        pts = [(-s / 2, -s / 2), (s / 2, -s / 2), (s / 2, s / 2), (-s / 2, s / 2)]
        return [(cx + x * ca - y * sa, cy + x * sa + y * ca) for x, y in pts]

    for i in range(-2, 20):
        for j in range(-2, 9):
            cx, cy = 60 + i * (sz + gap), 40 + j * (sz + gap)
            red = r.random() < 0.10
            gd.polygon(quad(cx, cy, sz), fill=(235, 50, 60, int(r.uniform(120, 220))) if red else (120, 120, 134, int(r.uniform(14, 40))))
    img = over(img, gl)
    glow, gg = layer()
    gg.ellipse((W * 0.62, H * 0.15, W * 0.98, H * 0.95), fill=(235, 50, 60, 90))
    img = screen(img, from_img(glow.filter(ImageFilter.GaussianBlur(80)).convert("RGB")) * 0.9)
    st, sd = layer()
    for i in range(0, W // 46 + 1):
        for j in range(3):
            x, y = 23 + i * 46, H - 24 - j * 46
            sd.ellipse((x - 17, y - 17, x + 17, y + 17), fill=(70, 72, 84, 255))
            sd.arc((x - 13, y - 13, x + 13, y + 13), 200, 290, fill=(190, 192, 205, 255), width=3)
    img = over(img, Image.blend(Image.new("RGBA", (W, H), (0, 0, 0, 0)), st, 0.55))
    return vignette(img, 0.4)


def bg_fortnite():
    img = vgrad([(0, (28, 14, 88)), (0.45, (110, 58, 204)), (0.75, (255, 146, 172)), (1, (255, 214, 144))])
    r = np.random.default_rng(81)
    cl, cd = layer()
    for i in range(60):
        x, y = r.uniform(-100, W + 100), H * r.uniform(0.55, 1.05)
        rw, rh = r.uniform(90, 240), r.uniform(26, 70)
        cd.ellipse((x - rw, y - rh, x + rw, y + rh), fill=(255, 235, 245, int(r.uniform(60, 130))))
    img = over(img, cl.filter(ImageFilter.GaussianBlur(18)))
    il, idr = layer()
    for cx, cy, s, col in ((W * 0.82, H * 0.34, 1.3, (38, 22, 84, 255)), (W * 0.58, H * 0.56, 0.8, (52, 30, 100, 255)), (W * 0.35, H * 0.30, 0.6, (60, 36, 110, 255))):
        top = [(cx - 130 * s, cy), (cx - 100 * s, cy - 14 * s), (cx + 100 * s, cy - 14 * s), (cx + 130 * s, cy)]
        bot = [(cx + 130 * s, cy), (cx + 60 * s, cy + 70 * s), (cx + 20 * s, cy + 150 * s), (cx - 10 * s, cy + 90 * s), (cx - 70 * s, cy + 60 * s), (cx - 130 * s, cy)]
        idr.polygon(bot, fill=col)
        idr.polygon(top, fill=tuple(min(255, int(v * 1.5)) for v in col[:3]) + (255,))
        for k in range(5):
            tx = cx - 80 * s + k * 38 * s
            idr.polygon([(tx, cy - 14 * s), (tx + 14 * s, cy - 14 * s), (tx + 7 * s, cy - 48 * s)], fill=col)
    img = over(img, il.filter(ImageFilter.GaussianBlur(0.6)))
    bl, bd = layer()
    for x0 in (W * 0.30, W * 0.55, W * 0.80):
        bd.polygon([(x0, 0), (x0 + 120, 0), (x0 - 260, H), (x0 - 420, H)], fill=(255, 235, 150, 26))
    img = over(img, bl.filter(ImageFilter.GaussianBlur(10)))
    return add_stars(vignette(img, 0.3), 70, 82, 2)


def bg_valorant():
    img = vgrad([(0, (8, 8, 12)), (1, (22, 10, 16))])
    r = np.random.default_rng(91)
    gl, gd = layer()
    cx, cy = W * 0.80, H * 0.50
    for i in range(18):
        a0 = r.uniform(0, 6.28)
        pts = []
        for k in range(3):
            ang = a0 + k * r.uniform(1.6, 2.6)
            rad = r.uniform(70, 330)
            pts.append((cx + math.cos(ang) * rad * 1.3, cy + math.sin(ang) * rad))
        gd.polygon(pts, fill=(255, 70, 85, int(r.uniform(35, 190))), outline=(255, 230, 230, 90))
    big = [(W * 0.66, H), (W * 0.9, 0), (W * 1.0, 0), (W * 1.0, H)]
    gd.polygon(big, fill=(255, 70, 85, 60))
    for off in (0, 40, 80):
        gd.line((W * 0.55 + off, H, W * 0.95 + off, 0), fill=(255, 235, 235, 150 - off), width=3)
    img = over(img, gl.filter(ImageFilter.GaussianBlur(1.0)))
    img = screen(img, blur(from_img(gl.convert("RGB")), 24) * 0.6)
    return grain(vignette(img, 0.5), 0.02, 3)


def bg_overwatch():
    img = vgrad([(0, (8, 26, 64)), (0.55, (36, 96, 180)), (0.85, (250, 170, 70)), (1, (255, 214, 130))])
    X, Y = grid_xy()
    cx, cy = W * 0.78, H * 0.86
    ang = np.arctan2(Y - cy, X - cx)
    rays = (0.5 + 0.5 * np.sin(ang * 22))[..., None] * np.exp(-(np.sqrt((X - cx) ** 2 + (Y - cy) ** 2) / 700))[..., None]
    img = np.clip(img + rays * np.array([1.0, 0.6, 0.2]) * 0.25, 0, 1)
    gl, gd = layer()
    s = 34
    hh = s * math.sqrt(3)
    for col in range(-1, int(W / (1.5 * s)) + 2):
        for row in range(-1, int(H / hh) + 2):
            x, y = col * 1.5 * s, row * hh + (hh / 2 if col % 2 else 0)
            gd.polygon([(x + s * math.cos(math.radians(60 * k)), y + s * math.sin(math.radians(60 * k))) for k in range(6)], outline=(255, 190, 80, 34))
    img = over(img, gl)
    r = np.random.default_rng(101)
    bl, bd = layer()
    x = 0
    while x < W:
        bw = int(r.integers(40, 110))
        bh = int(r.integers(120, 360)) * (1.0 if x > W * 0.3 else 0.6)
        bd.rectangle((x, H - bh, x + bw, H), fill=(6, 14, 34, 255))
        for wy in range(int(H - bh + 14), H - 10, 20):
            for wx in range(x + 8, x + bw - 8, 16):
                if r.random() < 0.28:
                    bd.rectangle((wx, wy, wx + 6, wy + 9), fill=(255, 210, 120, 220))
        x += bw + int(r.integers(2, 10))
    img = over(img, bl)
    sw, sd = layer()
    for k in range(5):
        sd.arc((-300 + k * 40, H * 0.1 + k * 12, W * 0.75, H * 1.4), 250, 330, fill=(255, 255, 255, 110 - k * 18), width=4)
    img = over(img, sw.filter(ImageFilter.GaussianBlur(1)))
    return vignette(img, 0.3)


def bg_brawlhalla():
    img = vgrad([(0, (12, 16, 32)), (0.6, (46, 62, 98)), (1, (122, 132, 164))])
    r = np.random.default_rng(111)
    cl, cd = layer()
    for i in range(34):
        x, y = r.uniform(-100, W + 100), r.uniform(0, H * 0.8)
        cd.ellipse((x - r.uniform(100, 260), y - r.uniform(24, 60), x + r.uniform(100, 260), y + r.uniform(24, 60)), fill=(140, 156, 196, int(r.uniform(30, 80))))
    img = over(img, cl.filter(ImageFilter.GaussianBlur(20)))
    X, Y = grid_xy()
    sun = np.exp(-(np.sqrt((X - W * 0.80) ** 2 + (Y - H * 0.42) ** 2) / 170) ** 2)[..., None] * np.array([1.0, 0.8, 0.45])
    img = np.clip(img + sun * 0.55, 0, 1)
    ll, ld = layer()
    x, y = W * 0.9, 0
    pts = [(x, y)]
    while y < H * 0.5:
        x += r.uniform(-34, 24)
        y += r.uniform(30, 60)
        pts.append((x, y))
    ld.line(pts, fill=(210, 228, 255, 230), width=3)
    img = over(img, ll.filter(ImageFilter.GaussianBlur(3)))
    img = over(img, ll)
    pl, pd = layer()
    for cx, cy, s in ((W * 0.82, H * 0.62, 1.2), (W * 0.58, H * 0.74, 0.8), (W * 0.30, H * 0.64, 0.6)):
        pd.polygon([(cx - 150 * s, cy), (cx + 150 * s, cy), (cx + 100 * s, cy + 40 * s), (cx + 40 * s, cy + 120 * s), (cx - 10 * s, cy + 60 * s), (cx - 90 * s, cy + 90 * s), (cx - 120 * s, cy + 36 * s)], fill=(20, 26, 42, 255))
        pd.line((cx - 150 * s, cy, cx + 150 * s, cy), fill=(255, 205, 110, 230), width=3)
        for k in range(6):
            gx = cx - 110 * s + k * 44 * s
            polyline(pd, [(gx, cy - 8), (gx + 8 * s, cy - 30 * s), (gx + 16 * s, cy - 10), (gx + 8 * s, cy - 18 * s)], (255, 205, 110, 230), 2, 2)
    img = over(img, pl)
    img = screen(img, blur(from_img(pl.convert("RGB")), 12) * 0.25)
    return vignette(img, 0.35)


def bg_counter_strike():
    img = vgrad([(0, (82, 148, 214)), (0.45, (170, 206, 232)), (0.55, (240, 206, 150)), (1, (200, 160, 110))])
    X, Y = grid_xy()
    img = np.clip(img + np.exp(-(np.sqrt((X - W * 0.74) ** 2 + (Y - H * 0.30) ** 2) / 160) ** 2)[..., None] * np.array([1.0, 0.82, 0.5]) * 0.55, 0, 1)
    r = np.random.default_rng(121)
    tex = fbm(122, 14, 3)
    bl, bd = layer()
    for x0, w, top, col in ((-20, 360, 300, (190, 158, 112)), (W * 0.52, 420, 240, (206, 174, 126)), (W * 0.36, 220, 340, (160, 130, 90)), (W * 0.82, 380, 330, (176, 144, 100))):
        bd.rectangle((x0, top, x0 + w, H), fill=col + (255,))
        bd.rectangle((x0 + w * 0.0, top - 18, x0 + w, top), fill=tuple(int(v * 0.8) for v in col) + (255,))
    ar = (W * 0.60, 300)
    bd.ellipse((ar[0], ar[1] - 90, ar[0] + 200, ar[1] + 90), fill=(40, 30, 22, 255))
    bd.rectangle((ar[0], ar[1], ar[0] + 200, H), fill=(40, 30, 22, 255))
    for i in range(4):
        x0 = W * 0.06 + i * 150
        bd.rectangle((x0, H - 120 - i * 10, x0 + 110, H - 20), fill=(120, 92, 58, 255), outline=(84, 62, 36, 255), width=4)
    img = over(img, bl)
    img = np.clip(img * (0.88 + 0.24 * tex[..., None]), 0, 1)
    sh, sd = layer()
    sd.polygon([(W * 0.52, 240), (W * 0.52 + 420, 240), (W * 0.52 + 420 - 120, H), (W * 0.52 - 120, H)], fill=(40, 24, 10, 60))
    img = over(img, sh)
    dust, dd = layer()
    for i in range(120):
        x, y = r.uniform(0, W), r.uniform(0, H)
        dd.ellipse((x - 2, y - 2, x + 2, y + 2), fill=(255, 235, 200, int(r.uniform(30, 120))))
    img = over(img, dust.filter(ImageFilter.GaussianBlur(1.4)))
    return vignette(img, 0.4)


def bg_rezero():
    img = vgrad([(0, (22, 14, 62)), (0.5, (108, 68, 188)), (1, (232, 172, 252))])
    gl, gd = layer()
    cx, cy = W * 0.80, H * 0.5
    for rr in (70, 120, 170, 220, 270):
        gd.ellipse((cx - rr, cy - rr, cx + rr, cy + rr), outline=(255, 255, 255, 95), width=2)
    for k in range(60):
        a = 2 * math.pi * k / 60
        l = 18 if k % 5 == 0 else 8
        gd.line((cx + math.cos(a) * 270, cy + math.sin(a) * 270, cx + math.cos(a) * (270 - l), cy + math.sin(a) * (270 - l)), fill=(255, 255, 255, 170), width=2)
    gd.line((cx, cy, cx + math.cos(-1.2) * 230, cy + math.sin(-1.2) * 230), fill=(255, 255, 255, 190), width=3)
    gd.line((cx, cy, cx + math.cos(0.5) * 160, cy + math.sin(0.5) * 160), fill=(255, 220, 250, 190), width=4)
    pts = []
    for t in np.linspace(0, 6 * math.pi, 400):
        rr = 8 + t * 11
        pts.append((cx + math.cos(t) * rr, cy + math.sin(t) * rr))
    gd.line(pts, fill=(255, 160, 220, 120), width=2)
    r = np.random.default_rng(131)
    for i in range(70):
        x, y = r.uniform(0, W), r.uniform(0, H)
        s = r.uniform(4, 9)
        gd.ellipse((x - s, y - s * 0.6, x + s, y + s * 0.6), fill=(255, 190, 230, int(r.uniform(80, 200))))
    img = over(img, gl.filter(ImageFilter.GaussianBlur(1.2)))
    img = screen(img, blur(from_img(gl.convert("RGB")), 10) * 0.7)
    return vignette(add_stars(img, 120, 132, 6), 0.35)


def bg_frieren():
    img = vgrad([(0, (58, 90, 164)), (0.5, (150, 150, 218)), (1, (190, 236, 226))])
    X, Y = grid_xy()
    img = np.clip(img + np.exp(-(np.sqrt((X - W * 0.78) ** 2 + (Y - H * 0.28) ** 2) / 220) ** 2)[..., None] * np.array([1.0, 0.95, 0.85]) * 0.5, 0, 1)
    bl, bd = layer()
    for x0 in (W * 0.45, W * 0.65, W * 0.85):
        bd.polygon([(x0, 0), (x0 + 90, 0), (x0 - 260, H), (x0 - 380, H)], fill=(255, 255, 255, 30))
    img = over(img, bl.filter(ImageFilter.GaussianBlur(14)))
    for i in range(3):
        yc = ridge(140 + i, H * (0.70 + 0.07 * i), 22, 5)
        t = i / 2
        img = fill_below(img, yc, (int(90 - 40 * t), int(160 - 60 * t), int(150 - 50 * t)), 1.4)
    r = np.random.default_rng(141)
    fl, fd = layer()
    for i in range(160):
        x, y = r.uniform(0, W), r.uniform(H * 0.74, H)
        c = [(255, 255, 255), (255, 210, 235), (210, 200, 255)][int(r.integers(3))]
        fd.ellipse((x - 3, y - 3, x + 3, y + 3), fill=c + (230,))
    orb, od = layer()
    for i in range(34):
        x, y = r.uniform(0, W), r.uniform(0, H * 0.8)
        s = r.uniform(5, 16)
        od.ellipse((x - s, y - s, x + s, y + s), fill=(255, 250, 215, int(r.uniform(90, 200))))
    img = over(img, fl)
    img = over(img, orb.filter(ImageFilter.GaussianBlur(2.5)))
    sp, sd = layer()
    for i in range(18):
        x, y = r.uniform(0, W), r.uniform(0, H * 0.7)
        s = r.uniform(7, 16)
        sd.polygon([(x, y - s), (x + s * 0.25, y - s * 0.25), (x + s, y), (x + s * 0.25, y + s * 0.25), (x, y + s), (x - s * 0.25, y + s * 0.25), (x - s, y), (x - s * 0.25, y - s * 0.25)], fill=(255, 255, 255, 230))
    img = over(img, sp)
    return vignette(img, 0.25)


def bg_fullmetal():
    img = dgrad([(0, (36, 38, 46)), (1, (10, 10, 14))], 40)
    streak = fbm(151, 2, 5)
    img = np.clip(img * (0.85 + 0.3 * np.asarray(Image.fromarray((streak * 255).astype("uint8")).resize((W // 24, H)).resize((W, H), Image.BICUBIC), dtype=np.float32)[..., None] / 255), 0, 1)
    cx, cy = W * 0.80, H * 0.5
    gl, gd = layer()
    gold = (255, 200, 80, 255)
    for rr, w in ((255, 4), (246, 2), (206, 3), (118, 3), (60, 2)):
        gd.ellipse((cx - rr, cy - rr, cx + rr, cy + rr), outline=gold, width=w)
    r = np.random.default_rng(152)
    for k in range(90):
        a = 2 * math.pi * k / 90
        r0, r1 = 212, 240
        pts = [(cx + math.cos(a + r.uniform(-0.02, 0.02)) * (r0 + (r1 - r0) * t), cy + math.sin(a + r.uniform(-0.02, 0.02)) * (r0 + (r1 - r0) * t)) for t in (0, 0.4, 0.7, 1)]
        gd.line(pts, fill=gold, width=2)
    R = 200
    tri1 = [(cx + math.cos(math.radians(-90 + k * 120)) * R, cy + math.sin(math.radians(-90 + k * 120)) * R) for k in range(3)]
    tri2 = [(cx + math.cos(math.radians(90 + k * 120)) * R, cy + math.sin(math.radians(90 + k * 120)) * R) for k in range(3)]
    gd.polygon(tri1, outline=gold, width=4) if False else gd.line(tri1 + [tri1[0]], fill=gold, width=4)
    gd.line(tri2 + [tri2[0]], fill=gold, width=4)
    for x, y in tri1 + tri2:
        gd.ellipse((x - 14, y - 14, x + 14, y + 14), outline=gold, width=3)
    pent = [(cx + math.cos(math.radians(-90 + k * 72)) * 110, cy + math.sin(math.radians(-90 + k * 72)) * 110) for k in range(5)]
    gd.line([pent[0], pent[2], pent[4], pent[1], pent[3], pent[0]], fill=(255, 120, 80, 220), width=3)
    glow = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    glow.paste(gl, (0, 0))
    red = blur(from_img(glow.convert("RGB")) * np.array([1.0, 0.25, 0.1]), 14)
    img = screen(img, red * 0.9)
    img = over(img, gl)
    for i in range(60):
        x, y = r.uniform(W * 0.45, W), r.uniform(0, H)
        gd2 = ImageDraw.Draw(glow)
    sp, sd = layer()
    for i in range(70):
        x, y = r.uniform(W * 0.4, W), r.uniform(0, H)
        sd.ellipse((x - 1.6, y - 1.6, x + 1.6, y + 1.6), fill=(255, 210, 120, int(r.uniform(80, 230))))
    img = over(img, sp.filter(ImageFilter.GaussianBlur(0.8)))
    return vignette(img, 0.5, (70, 6, 10))


def bg_tokyo_ghoul():
    img = vgrad([(0, (6, 6, 8)), (1, (24, 6, 12))])
    r = np.random.default_rng(161)
    gl, gd = layer()
    cx, cy = W * 0.80, H * 0.56
    for k in range(40):
        a = 2 * math.pi * k / 40 + r.uniform(-0.05, 0.05)
        ln = r.uniform(170, 300)
        curl = r.uniform(0.5, 1.2) * (1 if k % 2 else -1)
        pts = []
        for t in np.linspace(0, 1, 18):
            rr = ln * t
            aa = a + curl * (t ** 2) * 0.9
            pts.append((cx + math.cos(aa) * rr, cy + math.sin(aa) * rr * 0.9))
        polyline(gd, pts, (232, 22, 44, 230), 5, 1)
        gd.ellipse((pts[-1][0] - 2.5, pts[-1][1] - 2.5, pts[-1][0] + 2.5, pts[-1][1] + 2.5), fill=(255, 90, 90, 255))
    img = screen(img, blur(from_img(gl.convert("RGB")), 12) * 0.9)
    img = over(img, gl)
    gx, gy = W * 0.16, H * 0.30
    cl, cd = layer()
    for k in range(14):
        a = r.uniform(0, 6.28)
        pts = [(gx, gy)]
        for s in range(5):
            a += r.uniform(-0.35, 0.35)
            pts.append((pts[-1][0] + math.cos(a) * r.uniform(40, 120), pts[-1][1] + math.sin(a) * r.uniform(40, 120)))
        cd.line(pts, fill=(235, 235, 240, 110), width=2)
    for k in range(7):
        base = r.uniform(0, 6.28)
        pts = [(gx + math.cos(base + j * 0.9) * r.uniform(70, 200), gy + math.sin(base + j * 0.9) * r.uniform(70, 200)) for j in range(3)]
        cd.polygon(pts, fill=(255, 255, 255, 14), outline=(255, 255, 255, 90))
    img = over(img, cl)
    return grain(vignette(img, 0.6, (80, 4, 10)), 0.025, 4)


def bg_death_note():
    img = vgrad([(0, (4, 4, 8)), (1, (20, 4, 8))])
    X, Y = grid_xy()
    mx, my, mr = W * 0.915, H * 0.20, 78
    dist = np.sqrt((X - mx) ** 2 + (Y - my) ** 2)
    img = np.clip(img + np.exp(-(dist / 230) ** 2)[..., None] * np.array([0.7, 0.7, 0.8]) * 0.45, 0, 1)
    moon = np.clip((mr - dist) / 2, 0, 1)[..., None]
    cr = fbm(171, 6, 4)
    mcol = (np.array([0.92, 0.92, 0.95]) * (0.82 + 0.18 * cr[..., None]))
    img = img * (1 - moon) + mcol * moon
    r = np.random.default_rng(172)
    bl, bd = layer()

    def branch(x, y, ang, ln, depth, w):
        if depth == 0 or ln < 8:
            return
        x2, y2 = x + math.cos(ang) * ln, y + math.sin(ang) * ln
        bd.line((x, y, x2, y2), fill=(2, 2, 4, 255), width=max(1, int(w)))
        for s in (-1, 1):
            if r.random() < 0.85:
                branch(x2, y2, ang + s * r.uniform(0.25, 0.7), ln * r.uniform(0.62, 0.8), depth - 1, w * 0.7)

    branch(W * 1.02, H * 1.02, math.radians(-125), 190, 8, 11)
    branch(W * 0.62, H * 1.02, math.radians(-70), 130, 7, 8)
    img = over(img, bl)
    tl, td = layer()
    for y in range(40, H, 34):
        td.line((0, y, W * 0.62, y), fill=(255, 255, 255, 14), width=1)
    for row in range(5):
        y = 90 + row * 80
        pts = []
        x = 40
        while x < W * 0.52:
            pts.append((x, y + math.sin(x * 0.09 + row) * 6 + r.uniform(-5, 5)))
            x += 9
        td.line(pts, fill=(235, 235, 240, 70), width=2)
    img = over(img, tl)
    return grain(vignette(img, 0.65, (90, 4, 10)), 0.02, 5)


SETS_BG = {
    "set_among_us": bg_among_us, "set_cod": bg_cod, "set_minecraft": bg_minecraft, "set_roblox": bg_roblox,
    "set_fortnite": bg_fortnite, "set_valorant": bg_valorant, "set_overwatch": bg_overwatch,
    "set_brawlhalla": bg_brawlhalla, "set_counter_strike": bg_counter_strike, "set_rezero": bg_rezero,
    "set_frieren": bg_frieren, "set_fullmetal": bg_fullmetal, "set_tokyo_ghoul": bg_tokyo_ghoul,
    "set_death_note": bg_death_note,
}


def save(name, arr):
    os.makedirs(OUT, exist_ok=True)
    to_img(arr).save(os.path.join(OUT, name + ".jpg"), "JPEG", quality=82, optimize=True, progressive=True)
    print("✓", name)


def main():
    want = set(sys.argv[1:])
    for name, fn in GENERIC.items():
        if not want or name in want:
            save(name, fn())
    for name, fn in SETS_BG.items():
        if not want or name in want:
            save(name, fn())


if __name__ == "__main__":
    main()
