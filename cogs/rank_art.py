"""رسم بطاقة /rank (عمودية، 5 ثيمات) وشبكة شعارات /achievements. Pillow فقط، يستخدم أدوات profile_art."""
import functools
import io
import math
import os

from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageOps

try:
    from cogs import profile_art as pa
except ImportError:
    import profile_art as pa

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BADGES = os.path.join(ROOT, "assets", "badges")
W, H, S = 800, 1100, 2
P = lambda v: int(round(v * S))

THEMES = {   # key: (الاسم، الألوان (فاتح، غامق)، لون اللوحة، قوة الزجاج، شريط، شارة الرانك، حدود)
    "rose": dict(name="وردي ذهبي", pal=((255, 205, 196), (222, 128, 128)), tint=(88, 54, 64), strength=0.62,
                 bar="pill", badge="ribbon", border="soft", fade=False, glow=False),
    "neon": dict(name="نيون", pal=((255, 150, 232), (132, 120, 255)), tint=(14, 12, 34), strength=0.82,
                 bar="glow", badge="hex", border="neon", fade=False, glow=True),
    "gold": dict(name="ذهبي", pal=((255, 230, 160), (236, 142, 156)), tint=(70, 48, 66), strength=0.72,
                 bar="pill", badge="medal", border="gold", fade=False, glow=False),
    "dusk": dict(name="غسق", pal=((168, 156, 255), (255, 140, 200)), tint=(12, 10, 26), strength=0.9,
                 bar="glow", badge="pill", border="soft", fade=True, glow=True),
    "pink": dict(name="وردي داكن", pal=((255, 160, 180), (255, 96, 128)), tint=(26, 22, 36), strength=0.86,
                 bar="glow", badge="hex", border="soft", fade=False, glow=True),
}
DEFAULT_THEME = "rose"


def _rgba(c, a=255):
    return tuple(c[:3]) + (a,)


def compact(n) -> str:
    n = int(n or 0)
    if n >= 1_000_000:
        return f"{n / 1e6:.1f}M"
    if n >= 10_000:
        return f"{n / 1e3:.1f}K"
    return f"{n:,}"


@functools.lru_cache(maxsize=256)
def _badge_img(name: str):
    p = os.path.join(BADGES, name + ".png")
    return Image.open(p).convert("RGBA") if os.path.exists(p) else None


def badge_image(ach_id: str, stage: int, locked: bool, secret: bool = False, size: int = 110):
    """stage: 0 مقفل، 1 نصف، 2 كامل"""
    if locked and secret:
        img = _badge_img("secret_locked")
    else:
        img = _badge_img(f"{ach_id}_half" if stage == 1 and _badge_img(f"{ach_id}_half") else ach_id)
    if img is None:
        return None
    img = img.resize((size, size), Image.LANCZOS)
    if locked and not secret:
        a = img.split()[3]
        g = ImageOps.grayscale(img.convert("RGB")).point(lambda v: int(v * 0.55 + 25)).convert("RGBA")
        g.putalpha(a.point(lambda v: int(v * 0.7)))
        img = g
    return img


# ═══════════════════════════ أيقونات صغيرة للمربعات ═══════════════════════════
def _icon_mask(kind: str, size: int) -> Image.Image:
    k = size / 100
    m = Image.new("L", (size, size), 0)
    d = ImageDraw.Draw(m)
    p = lambda *v: [x * k for x in v]
    if kind == "voice":
        d.rounded_rectangle(p(38, 8, 62, 56), 12 * k, fill=255)
        d.arc(p(24, 30, 76, 74), 0, 180, fill=255, width=int(7 * k))
        d.line(p(50, 74, 50, 90), fill=255, width=int(7 * k)); d.line(p(34, 90, 66, 90), fill=255, width=int(7 * k))
    elif kind == "rank":
        d.polygon(p(28, 4, 46, 4, 54, 40, 36, 40), fill=255); d.polygon(p(72, 4, 54, 4, 46, 40, 64, 40), fill=255)
        d.ellipse(p(20, 30, 80, 90), fill=255)
        pts = [(50 + (20 if i % 2 == 0 else 9) * math.sin(i * math.pi / 5), 60 - (20 if i % 2 == 0 else 9) * math.cos(i * math.pi / 5)) for i in range(10)]
        d.polygon([(x * k, y * k) for x, y in pts], fill=0)
    elif kind == "chat":
        d.rounded_rectangle(p(10, 14, 90, 70), 16 * k, fill=255); d.polygon(p(26, 66, 22, 92, 52, 68), fill=255)
        for x in (32, 50, 68):
            d.ellipse(p(x - 5, 36, x + 5, 46), fill=0)
    else:  # trophy
        d.polygon(p(28, 8, 72, 8, 66, 50, 34, 50), fill=255); d.ellipse(p(36, 36, 64, 66), fill=255)
        d.arc(p(8, 12, 36, 42), 90, 270, fill=255, width=int(6 * k)); d.arc(p(64, 12, 92, 42), 270, 90, fill=255, width=int(6 * k))
        d.rectangle(p(44, 60, 56, 78), fill=255); d.rounded_rectangle(p(30, 78, 70, 92), 4 * k, fill=255)
    return m


def draw_icon(cv, kind, cx, cy, size, pal):
    m = _icon_mask(kind, P(size))
    pa.paint(cv, (P(cx) - m.width // 2, P(cy) - m.height // 2), m, pal, mode="v")


# ═══════════════════════════ البطاقة ═══════════════════════════
def _wave(x: float, theme: str) -> float:
    return 700 + (24 if theme != "gold" else 18) * math.sin(x / W * math.pi * 2.4 + 0.7)


def _wave_mask(theme: str) -> Image.Image:
    m = Image.new("L", (P(W), P(H)), 0)
    pts = [(P(x), P(_wave(x, theme))) for x in range(0, W + 1, 4)] + [(P(W), P(H)), (0, P(H))]
    ImageDraw.Draw(m).polygon(pts, fill=255)
    return m


def _rounded_alpha(radius=36) -> Image.Image:
    m = Image.new("L", (P(W), P(H)), 0)
    ImageDraw.Draw(m).rounded_rectangle((0, 0, P(W) - 1, P(H) - 1), radius=P(radius), fill=255)
    return m


def _hex_pts(cx, cy, r, rot=-90):
    return [(P(cx + r * math.cos(math.radians(rot + 60 * i))), P(cy + r * math.sin(math.radians(rot + 60 * i)))) for i in range(6)]


def draw_rank_badge(cv, theme, cx, cy, tier, pal):
    """الشارة العلوية: RANK + رقم المستوى (بدل LVL)."""
    d = ImageDraw.Draw(cv, "RGBA")
    kind = theme["badge"]
    glow = Image.new("L", (P(W), P(H)), 0)
    gd = ImageDraw.Draw(glow)
    if kind == "pill":
        box = (cx - 84, cy - 24, cx + 84, cy + 24)
        d.rounded_rectangle([P(v) for v in box], radius=P(24), fill=(18, 16, 34, 215), outline=_rgba(pal[0], 220), width=P(2.5))
        pa.text(cv, (cx - 44, cy), "RANK", 24, (235, 235, 245), "mm", shadow=False)
        pa.text(cv, (cx + 46, cy), str(tier), 28, pal[0], "mm", shadow=False)
        return
    if kind == "hex":
        gd.polygon(_hex_pts(cx, cy, 70), fill=255)
        glow = glow.filter(ImageFilter.GaussianBlur(P(10)))
        pa.paint(cv, (0, 0), glow, pal[1], alpha=0.6)
        d = ImageDraw.Draw(cv, "RGBA")
        d.polygon(_hex_pts(cx, cy, 68), fill=pal[0] + (255,))
        d.polygon(_hex_pts(cx, cy, 60), fill=(22, 20, 48, 255))
        d.polygon(_hex_pts(cx, cy, 52), outline=pal[1] + (255,), width=P(2.5))
    else:   # ribbon / medal
        for sx in (-1, 1):   # الشريط
            d.polygon([(P(cx + sx * 18), P(cy + 40)), (P(cx + sx * 56), P(cy + 40)), (P(cx + sx * 40), P(cy + 112)),
                       (P(cx + sx * 30), P(cy + 92)), (P(cx + sx * 14), P(cy + 108))], fill=_rgba(pal[1], 255))
        r = 62
        gd.ellipse([P(cx - r), P(cy - r), P(cx + r), P(cy + r)], fill=255)
        glow = glow.filter(ImageFilter.GaussianBlur(P(8)))
        pa.paint(cv, (0, 0), glow, pal[0], alpha=0.5)
        d = ImageDraw.Draw(cv, "RGBA")
        d.ellipse([P(cx - r), P(cy - r), P(cx + r), P(cy + r)], fill=_rgba(pal[0]))
        d.ellipse([P(cx - r + 7), P(cy - r + 7), P(cx + r - 7), P(cy + r - 7)], fill=_rgba(pal[1]))
        d.ellipse([P(cx - r + 13), P(cy - r + 13), P(cx + r - 13), P(cy + r - 13)], outline=_rgba(pal[0], 230), width=P(2))
    pa.text(cv, (cx, cy - 26), "RANK", 20, (255, 255, 255), "mm")
    pa.text(cv, (cx, cy + 14), str(tier), 54, (255, 255, 255), "mm")


def draw_avatar(cv, avatar, cx, cy, r, pal, level, glow):
    D = P(2 * (r - 10))
    if avatar is not None:
        av = ImageOps.fit(avatar.convert("RGB"), (D, D), Image.LANCZOS)
    else:
        av = pa._placeholder_avatar(D, pal[1])
    Z = P(2 * r + 60)
    c = Z // 2
    ox, oy = P(cx) - c, P(cy) - c
    outer = Image.new("L", (Z, Z), 0)
    ImageDraw.Draw(outer).ellipse((c - P(r), c - P(r), c + P(r), c + P(r)), fill=255)
    inner = Image.new("L", (Z, Z), 0)
    ImageDraw.Draw(inner).ellipse((c - P(r - 10), c - P(r - 10), c + P(r - 10), c + P(r - 10)), fill=255)
    ring = ImageChops.subtract(outer, inner)
    pa.paint(cv, (ox, oy), outer.filter(ImageFilter.GaussianBlur(P(14 if glow else 8))), pal[1], alpha=0.8 if glow else 0.4)
    pa.paint(cv, (ox, oy), Image.new("L", (Z, Z), 0).point(lambda v: 0), (0, 0, 0), alpha=0)
    patch = Image.new("RGB", (Z, Z), (14, 16, 26))
    patch.paste(av, (c - D // 2, c - D // 2))
    cv.paste(patch, (ox, oy), inner)
    pa.paint(cv, (ox, oy), ring, pal, mode="d")
    # شارة اللفل الصغيرة
    bx, by = cx + r * 0.72, cy + r * 0.72
    d = ImageDraw.Draw(cv, "RGBA")
    d.polygon(_hex_pts(bx, by, 27), fill=_rgba(pal[0]))
    d.polygon(_hex_pts(bx, by, 22), fill=(26, 22, 50, 255))
    pa.text(cv, (bx, by + 1), str(level), 24, (255, 255, 255), "mm", maxw=34, shadow=False)


def draw_box(cv, theme, box, pal):
    x0, y0, x1, y1 = [P(v) for v in box]
    m = Image.new("L", (x1 - x0, y1 - y0), 0)
    ImageDraw.Draw(m).rounded_rectangle((0, 0, m.width - 1, m.height - 1), radius=P(18), fill=255)
    pa.paint(cv, (x0, y0), m, (255, 255, 255), alpha=0.10)
    pa.paint(cv, (x0, y0), m, (8, 8, 18), alpha=0.22)
    d = ImageDraw.Draw(cv, "RGBA")
    d.rounded_rectangle((x0, y0, x1, y1), radius=P(18), outline=_rgba(pal[0], 150 if theme["border"] != "neon" else 230), width=P(1.8))
    if theme["border"] == "neon":   # زوايا مضيئة
        for sx, sy in ((x0, y0), (x1, y1)):
            d.arc((sx - P(18), sy - P(18), sx + P(18), sy + P(18)), 0, 360, fill=_rgba(pal[1], 0), width=1)


def draw_pill_badges(cv, theme, items, pal, x=38, y=648):
    """مكان لوحة (الإنجازات): شعارات أهم الإنجازات."""
    n = max(1, len(items))
    width = n * 64 + 22
    d = ImageDraw.Draw(cv, "RGBA")
    box = (P(x), P(y), P(x + width), P(y + 76))
    m = Image.new("L", (box[2] - box[0], box[3] - box[1]), 0)
    ImageDraw.Draw(m).rounded_rectangle((0, 0, m.width - 1, m.height - 1), radius=P(38), fill=255)
    pa.paint(cv, (box[0], box[1]), m, (14, 12, 26), alpha=0.72)
    d.rounded_rectangle(box, radius=P(38), outline=_rgba(pal[0], 200), width=P(2))
    if not items:
        pa.text(cv, (x + width / 2, y + 38), "الإنجازات", 26, (240, 236, 244), "mm", shadow=False)
        return
    for i, img in enumerate(items):
        b = img.resize((P(58), P(58)), Image.LANCZOS)
        cv.paste(b, (P(x + 11 + i * 64), P(y + 9)), b)


def render_rank_sync(info: dict, theme_key: str = DEFAULT_THEME, showcase=()) -> bytes:
    """info: name, avatar(bytes|None), level, into, need, rank_tier, rank_pos, voice_hours, messages,
    ach_count, ach_total, bg (مفتاح الخلفية) ، accent. showcase: قائمة صور شعارات PIL."""
    th = THEMES.get(theme_key) or THEMES[DEFAULT_THEME]
    pal = th["pal"]
    # الخلفية
    name = pa.bg_file_for(info.get("bg"))
    img = pa._asset(name) if name else None
    if img is None:
        img = pa._default_bg(tuple(info.get("accent") or pal[1])).resize((P(W), P(H)))
    cv = ImageOps.fit(img.convert("RGB"), (P(W), P(H)), Image.LANCZOS)
    if th["fade"]:     # غسق: تلاشي طويل لسواد اللوحة
        fade = Image.linear_gradient("L").resize((P(W), P(520))).point(lambda v: int(v * 0.97))
        pa.paint(cv, (0, P(300)), fade, (10, 8, 22))
    # اللوحة السفلية الزجاجية بحافة موجية
    mask = _wave_mask(theme_key)
    blur = cv.filter(ImageFilter.GaussianBlur(P(14)))
    panel = Image.blend(blur, Image.new("RGB", blur.size, th["tint"]), th["strength"])
    cv.paste(panel, (0, 0), mask)
    edge = ImageDraw.Draw(cv, "RGBA")
    line = [(P(x), P(_wave(x, theme_key))) for x in range(0, W + 1, 4)]
    if th["glow"]:
        gl = Image.new("L", cv.size, 0)
        ImageDraw.Draw(gl).line(line, fill=255, width=P(7))
        pa.paint(cv, (0, 0), gl.filter(ImageFilter.GaussianBlur(P(8))), pal[1], alpha=0.9)
    edge.line(line, fill=_rgba(pal[0], 245), width=P(3.2))
    # شبكة نيون خفيفة بالأعلى
    if theme_key == "neon":
        g = ImageDraw.Draw(cv, "RGBA")
        for x in range(0, W, 50):
            g.line((P(x), 0, P(x), P(660)), fill=(190, 140, 255, 26), width=1)
        for y in range(0, 660, 50):
            g.line((0, P(y), P(W), P(y)), fill=(190, 140, 255, 26), width=1)
        g.line([(P(560), P(46)), (P(640), P(46)), (P(660), P(70))], fill=_rgba(pal[0], 200), width=P(2))
    # الشارة العلوية + الأفاتار
    draw_rank_badge(cv, th, 700, 112, info.get("rank_tier", 1), pal)
    avatar = None
    if info.get("avatar"):
        try:
            avatar = Image.open(io.BytesIO(info["avatar"])).convert("RGBA")
            base = Image.new("RGB", avatar.size, (20, 22, 34))
            base.paste(avatar, mask=avatar.split()[3])
            avatar = base
        except Exception:
            avatar = None
    draw_avatar(cv, avatar, 655, 712, 100, pal, info.get("level", 1), th["glow"])
    draw_pill_badges(cv, th, list(showcase)[:5], pal)
    # الاسم والمستوى والشريط
    pa.text(cv, (40, 806), pa.clean(info.get("name", "")), 54, (255, 244, 240), "lm", maxw=520, min_size=26)
    pa.text(cv, (762, 866), f"المستوى {info.get('level', 1)}", 28, (240, 232, 238), "rm", shadow=False)
    need = max(1, int(info.get("need", 1)))
    into = int(info.get("into", 0))
    pa.draw_bar(cv, (38, 884, 762, 904), th["bar"], into / need, pal)
    pa.text(cv, (38, 930), f"{into:,} / {need:,} XP", 19, (206, 196, 204), "lm", bold=False, shadow=False)
    # المربعات الأربعة (من اليسار): الصوت، الترتيب، الرسائل، الإنجازات
    cells = [
        ("voice", f"{info.get('voice_hours', 0):.1f}h", "الصوت"),
        ("rank", "#" + compact(info.get("rank_pos", 0)), "الترتيب"),
        ("chat", compact(info.get("messages", 0)), "الرسائل"),
        ("trophy", f"{info.get('ach_count', 0)}/{info.get('ach_total', 110)}", "الإنجازات"),
    ]
    xs = [38, 224, 411, 597]
    for (kind, value, label), x in zip(cells, xs):
        box = (x, 956, x + 165, 1076)
        draw_box(cv, th, box, pal)
        draw_icon(cv, kind, x + 82, 984, 30, pal)
        if kind == "trophy":   # كتابة الإنجازات وتحتها العدد
            pa.text(cv, (x + 82, 1023), label, 22, (238, 230, 238), "mm", shadow=False)
            pa.text(cv, (x + 82, 1054), value, 28, (255, 255, 255), "mm", maxw=140)
        else:
            pa.text(cv, (x + 82, 1027), value, 30, (255, 255, 255), "mm", maxw=140)
            pa.text(cv, (x + 82, 1058), label, 21, (206, 196, 204), "mm", bold=False, shadow=False)
    # الإطار الخارجي
    fd = ImageDraw.Draw(cv, "RGBA")
    fd.rounded_rectangle((P(3), P(3), P(W - 3), P(H - 3)), radius=P(36), outline=_rgba(pal[0], 210), width=P(3))
    if th["border"] == "gold":
        for sx, sy, dx, dy in ((22, 22, 1, 1), (W - 22, 22, -1, 1), (22, H - 22, 1, -1), (W - 22, H - 22, -1, -1)):
            fd.line((P(sx), P(sy + dy * 40), P(sx), P(sy), P(sx + dx * 40), P(sy)), fill=_rgba(pal[0], 220), width=P(2))
    out = cv.resize((W, H), Image.LANCZOS).convert("RGBA")
    out.putalpha(_rounded_alpha(36).resize((W, H), Image.LANCZOS))
    buf = io.BytesIO()
    out.save(buf, "PNG", compress_level=4)
    return buf.getvalue()


# ═══════════════════════════ شبكة الإنجازات ═══════════════════════════
def render_grid_sync(title: str, subtitle: str, cells: list, cols: int = 5) -> bytes:
    """cells: dict(img=PIL|None, name, line, frac(0..1), done(bool), color)"""
    cw, ch, head, pad = 160, 200, 92, 14
    rows = max(1, math.ceil(len(cells) / cols))
    w, h = cols * cw + pad * 2, head + rows * ch + pad
    cv = Image.new("RGB", (w * S, h * S), (22, 22, 32))
    d = ImageDraw.Draw(cv, "RGBA")
    d.rectangle((0, 0, P(w), P(head - 14)), fill=(32, 30, 48, 255))
    pa.text(cv, (w - pad - 8, 34), title, 32, (255, 255, 255), "rm", shadow=False)
    pa.text(cv, (w - pad - 8, 68), subtitle, 20, (186, 182, 206), "rm", bold=False, shadow=False)
    for i, c in enumerate(cells):
        col, row = i % cols, i // cols
        x = w - pad - (col + 1) * cw        # من اليمين لليسار
        y = head + row * ch
        color = tuple(c.get("color") or (120, 120, 140))
        d.rounded_rectangle((P(x + 6), P(y + 4), P(x + cw - 6), P(y + ch - 8)), radius=P(16),
                            fill=(36, 34, 52, 255), outline=_rgba(color, 150 if c.get("done") else 60), width=P(1.6))
        if c.get("img") is not None:
            b = c["img"].resize((P(104), P(104)), Image.LANCZOS)
            cv.paste(b, (P(x + (cw - 104) / 2), P(y + 12)), b)
        pa.text(cv, (x + cw / 2, y + 138), c["name"], 18, (255, 255, 255) if c.get("done") else (176, 172, 196), "mm",
                maxw=cw - 24, shadow=False, min_size=12)
        bx0, bx1, by = x + 22, x + cw - 22, y + 160
        d.rounded_rectangle((P(bx0), P(by), P(bx1), P(by + 8)), radius=P(4), fill=(255, 255, 255, 30))
        frac = max(0.0, min(1.0, c.get("frac", 0)))
        if frac > 0:   # التعبئة من اليمين لليسار
            d.rounded_rectangle((P(bx1 - (bx1 - bx0) * frac), P(by), P(bx1), P(by + 8)), radius=P(4),
                                fill=_rgba(color if not c.get("done") else (255, 214, 90)))
        pa.text(cv, (x + cw / 2, y + 182), c["line"], 15, (170, 166, 192), "mm", bold=False, shadow=False, maxw=cw - 20, min_size=10)
    out = cv.resize((w, h), Image.LANCZOS)
    buf = io.BytesIO()
    out.save(buf, "PNG", compress_level=4)
    return buf.getvalue()


async def setup(bot):
    """ملف مساعد للرسم فقط."""
