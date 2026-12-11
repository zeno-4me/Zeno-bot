"""
محرك رسم بطاقة /profile (Pillow فقط، بدون أوامر).

يحتوي: تشكيل الحروف العربية + ترتيب الاتجاه، 30 إطار (شكل الصورة + شريط اللفل + رقم اللفل) بـ5 ألوان،
كتالوج الخلفيات والأطقم، ودالة الرسم render_card_sync.
الخط: يستخدم أي خط موجود بمجلد fonts/ (Cairo-Bold.ttf أو Tajawal-Bold.ttf ...) وإلا DejaVu المرفق.
"""
import functools
import io
import math
import os
import unicodedata

from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageFont, ImageOps

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FONT_DIR = os.path.join(ROOT, "fonts")
BG_DIR = os.path.join(ROOT, "assets", "backgrounds")

W, H, S = 1000, 420, 2        # أبعاد البطاقة + معامل التكبير (يرسم بدقة x2 ثم يصغّر لنعومة الحواف)


def P(v) -> int:
    return int(round(v * S))


# ═══════════════════════════ الأسعار ═══════════════════════════
PRICE_FRAME = 1500        # إطار بلونه الأصلي
PRICE_FRAME_COLOR = 2000  # إطار مع لون
PRICE_RECOLOR = 500       # لون إضافي لإطار تملكه
PRICE_BG = 1000           # خلفية
PRICE_SET = 2200          # طقم (إطار + خلفية)

# ═══════════════════════════ الألوان ═══════════════════════════
COLORS = {
    "base":   dict(name="الأصلي",  pal=None),
    "red":    dict(name="أحمر",    pal=((255, 128, 128), (200, 16, 46))),
    "blue":   dict(name="أزرق",    pal=((128, 214, 255), (24, 84, 226))),
    "green":  dict(name="أخضر",    pal=((146, 255, 176), (10, 156, 72))),
    "purple": dict(name="بنفسجي",  pal=((226, 160, 255), (104, 36, 204))),
}

# ═══════════════════════════ الإطارات (30) ═══════════════════════════
# shape: شكل الصورة، deco: زخارف، bar: شكل شريط اللفل، num: شكل رقم اللفل، base: لونه الأصلي (تدرج)
def _f(i, name, shape, deco, bar, num, base, hidden=False):
    # hidden=True: إطار حصري يطلع بس مع طقم (ما يظهر في قائمة إطارات /store ولا ينباع لوحده)
    return dict(id=f"f{i:02d}", name=name, shape=shape, deco=tuple(deco), bar=bar, num=num, base=base, hidden=hidden)


FRAMES = [
    _f(1, "كلاسيك", "circle", [], "pill", "circle", ((255, 224, 130), (255, 150, 20))),
    _f(2, "توأم", "circle", ["double"], "double", "circle", ((200, 225, 255), (90, 130, 230))),
    _f(3, "الخلية", "hexagon", [], "notch", "hexagon", ((120, 255, 245), (0, 150, 200))),
    _f(4, "الماسة", "diamond", ["sparkle"], "bevel", "diamond", ((235, 250, 255), (90, 190, 255))),
    _f(5, "الحارس", "shield", [], "bevel", "shield", ((150, 190, 255), (40, 70, 170))),
    _f(6, "التاج", "circle", ["crown"], "glow", "circle", ((255, 230, 120), (255, 140, 0))),
    _f(7, "الملاك", "circle", ["wings"], "slant", "diamond", ((255, 255, 235), (255, 205, 100))),
    _f(8, "الهالة", "circle", ["halo"], "glow", "circle", ((235, 215, 255), (140, 110, 255))),
    _f(9, "المدار", "circle", ["orbit"], "dots", "circle", ((130, 255, 220), (0, 170, 140))),
    _f(10, "الأشعة", "circle", ["rays"], "ticks", "star8", ((255, 245, 120), (255, 120, 20))),
    _f(11, "النجم", "star8", [], "chevron", "star8", ((255, 150, 235), (190, 40, 160))),
    _f(12, "الترس", "gear", [], "blocks", "gear", ((215, 225, 235), (255, 140, 40))),
    _f(13, "الزهرة", "scallop", ["orbit"], "pill", "scallop", ((255, 205, 225), (240, 100, 150))),
    _f(14, "الثماني", "octagon", ["ticks"], "blocks", "octagon", ((140, 255, 190), (0, 150, 90))),
    _f(15, "المربع الناعم", "squircle", ["corners"], "slant", "squircle", ((170, 175, 255), (70, 60, 200))),
    _f(16, "الخماسي", "pentagon", ["dots"], "dots", "pentagon", ((255, 170, 120), (210, 50, 30))),
    _f(17, "القلب", "heart", ["sparkle"], "pill", "heart", ((255, 170, 190), (230, 40, 90))),
    _f(18, "الرباعي", "quatrefoil", [], "notch", "quatrefoil", ((220, 170, 255), (130, 50, 210))),
    _f(19, "الموجة", "wavy", ["dots"], "ticks", "wavy", ((140, 235, 255), (20, 120, 220))),
    _f(20, "النجمة السداسية", "star6", ["ticks"], "chevron", "star6", ((255, 240, 150), (230, 170, 0))),
    _f(21, "الخلية المزدوجة", "hexagon", ["double"], "double", "hexagon", ((190, 255, 225), (40, 190, 140))),
    _f(22, "الماسة الملكية", "diamond", ["crown"], "slant", "diamond", ((225, 175, 255), (255, 190, 70))),
    _f(23, "الدرع الملكي", "shield", ["crown"], "bevel", "shield", ((255, 120, 130), (240, 190, 70))),
    _f(24, "الترس الذهبي", "gear", ["double"], "ticks", "gear", ((255, 225, 140), (170, 105, 20))),
    _f(25, "الزهرة المجنحة", "scallop", ["wings"], "pill", "scallop", ((255, 190, 205), (230, 80, 120))),
    _f(26, "النجم المشع", "star8", ["rays"], "chevron", "star8", ((255, 190, 100), (230, 40, 140))),
    _f(27, "القلب المجنح", "heart", ["wings"], "slant", "heart", ((255, 150, 170), (200, 30, 70))),
    _f(28, "المربع المشع", "squircle", ["rays"], "blocks", "squircle", ((130, 225, 255), (30, 100, 230))),
    _f(29, "الثماني الملكي", "octagon", ["crown"], "notch", "octagon", ((120, 245, 215), (230, 180, 60))),
    _f(30, "الإمبراطور", "scallop", ["crown", "rays"], "glow", "star8", ((255, 235, 150), (220, 40, 50))),
    # حصري للأطقم فقط (hidden): قبعة سانتا + فرو + ثلج يتساقط + ضباب صقيع داخل الصورة + شريط بلّوري
    _f(31, "الصقيع الأول", "circle", ["frost"], "frost", "ice", ((214, 244, 255), (64, 148, 236)), hidden=True),
]
FRAME_BY_ID = {f["id"]: f for f in FRAMES}

# ═══════════════════════════ الخلفيات العامة ═══════════════════════════
BACKGROUNDS = [
    ("aurora", "الشفق القطبي"), ("sunset", "غروب الأمواج"), ("synthwave", "نيون الثمانينات"),
    ("bokeh", "بوكيه الليل"), ("lowpoly", "الزجاج الملوّن"), ("topo", "خطوط الارتفاع"),
    ("hexgrid", "الخلايا المضيئة"), ("nebula", "السديم"), ("mountains", "جبال الليل"),
    ("liquid", "السائل الملوّن"), ("rays", "الأشعة المائلة"), ("blossom", "بتلات الربيع"),
]
BG_NAME = {k: n for k, n in BACKGROUNDS}

# ═══════════════════════════ الأطقم (إطار + خلفية بطابع عمل) ═══════════════════════════
# frame: شكل الإطار من الـ30، pal: ألوان الإطار بهذا الطقم
# n: رقم ثابت للطقم (لا يتغير أبداً، الجديد ياخذ رقم جديد) • title: لقب الطقم (ينعطى معه ويتجهز معه)
def _s(n, key, name, kind, frame, pal, title="", glass=None, sale=True, price=None, event=None):
    # glass: قوة تعتيم الزجاج فوق الخلفية (افتراضي 0.6) • أقل = الصورة تبان أكثر
    # sale=False: الطقم ما ينباع في /store (حصري للحدث، ينعطى بالأمر Zc.Set) • price: سعر خاص بدل PRICE_SET
    return dict(n=n, key=key, name=name, kind=kind, frame=frame, pal=pal, title=title, glass=glass, sale=sale, price=price, event=event)


SETS = [
    _s(1, "among_us", "Among Us", "game", "f14", ((255, 96, 96), (60, 235, 225)), "امبوستر"),
    _s(2, "cod", "Call of Duty", "game", "f05", ((215, 205, 130), (92, 104, 52)), "الشبح"),
    _s(3, "minecraft", "Minecraft", "game", "f15", ((255, 172, 72), (72, 152, 52)), "البنّاء"),
    _s(4, "roblox", "Roblox", "game", "f28", ((255, 222, 92), (52, 122, 232)), "نوب أسطوري"),
    _s(5, "fortnite", "Fortnite", "game", "f10", ((124, 238, 226), (150, 62, 232)), "فائز واحد"),
    _s(6, "valorant", "Valorant", "game", "f04", ((150, 232, 244), (210, 40, 62)), "العين اللي ما تنام"),
    _s(7, "overwatch", "Overwatch", "game", "f21", ((255, 238, 190), (196, 138, 36)), "حاصد الأرواح"),
    _s(8, "brawlhalla", "Brawlhalla", "game", "f23", ((255, 220, 130), (62, 94, 146)), "بطل فالهالا"),
    _s(9, "counter_strike", "Counter-Strike", "game", "f16", ((206, 168, 255), (92, 40, 214)), "سيد السكين"),
    _s(15, "resident_evil", "Resident Evil", "game", "f03", ((196, 236, 150), (128, 22, 28)), "آخر الناجين"),
    _s(10, "rezero", "Re:Zero", "anime", "f08", ((255, 234, 124), (40, 172, 192)), "فارس إيميليا"),
    _s(11, "frieren", "Frieren", "anime", "f13", ((255, 204, 214), (128, 110, 212)), "ما بعد النهاية"),
    _s(12, "fullmetal", "Fullmetal Alchemist", "anime", "f24", ((255, 205, 90), (186, 36, 36)), "معدن لا ينكسر"),
    _s(13, "tokyo_ghoul", "Tokyo Ghoul", "anime", "f26", ((255, 70, 82), (34, 34, 46)), "جائع للأبد"),
    _s(14, "death_note", "Death Note", "anime", "f18", ((236, 236, 242), (156, 18, 36)), "الذكاء نفسه"),
    _s(16, "demon_slayer", "Demon Slayer", "anime", "f19", ((255, 206, 120), (206, 22, 34)), "صائد الشياطين"),
    _s(17, "hellsing", "Hellsing", "anime", "f29", ((255, 74, 88), (112, 0, 16)), "ملك اللاحياة"),
    # طقم الكريسمس (حدث) — خلفية assets/backgrounds/set_first_frost.jpg
    _s(18, "first_frost", "الصقيع الأول", "event", "f31", ((220, 245, 255), (70, 150, 238)), "ناجي الصقيع الأول", glass=0.42, sale=False, price=4500, event="first_frost"),
]
SET_BY_KEY = {s["key"]: s for s in SETS}

# ═══════════════════════════ الأحداث (تتفعل من /dashboard ← 🎉 الأحداث) ═══════════════════════════
# كل حدث: اسمه + وصف + أطقمه الخاصة. الطقم يظهر للأعضاء في /store ← «الأطقم الخاصة» بس والحدث مفعّل.
# ملاحظة: اللي اشترى الطقم يبقى عنده حتى بعد إيقاف الحدث (يجهّزه من /inventory).
EVENTS = {
    "first_frost": dict(key="first_frost", name="الصقيع الأول", emoji="❄️",
                        desc="حدث الكريسمس: طقم «الصقيع الأول» (إطار قبعة سانتا + خلفية + لقب ناجي الصقيع الأول)."),
}
EVENT_SETS = {}
for _st in SETS:
    if _st.get("event"):
        EVENT_SETS.setdefault(_st["event"], []).append(_st)


# ألقاب الأطقم تنحفظ في eq_title كرقم سالب = -n للطقم (ألقاب الداشبورد موجبة)
SET_BY_N = {s["n"]: s for s in SETS}


def set_price(st: dict) -> int:
    return int(st.get("price") or PRICE_SET)


def set_title_id(key: str) -> int:
    st = SET_BY_KEY.get(key)
    return -st["n"] if st else 0


def set_by_title_id(tid: int):
    if isinstance(tid, int) and tid < 0:
        return SET_BY_N.get(-tid)
    return None


def palette(frame_id, color):
    """(c1, c2) للإطار حسب اللون: base / red.. / set:<key>"""
    fr = FRAME_BY_ID.get(frame_id) or FRAMES[0]
    if color in COLORS and COLORS[color]["pal"]:
        return COLORS[color]["pal"]
    if isinstance(color, str) and color.startswith("set:") and color[4:] in SET_BY_KEY:
        return SET_BY_KEY[color[4:]]["pal"]
    return fr["base"]


# ═══════════════════════════ الحروف العربية ═══════════════════════════
_JOIN, _LIG = {}, {}


def _build_arabic():
    for lo, hi in ((0xFB50, 0xFDFF), (0xFE70, 0xFEFF)):
        for cp in range(lo, hi + 1):
            ch = chr(cp)
            dec = unicodedata.decomposition(ch)
            if not dec.startswith("<"):
                continue
            parts = dec.split()
            tag = parts[0].strip("<>")
            if tag not in ("isolated", "initial", "medial", "final"):
                continue
            cps = [int(p, 16) for p in parts[1:]]
            if len(cps) == 1:
                _JOIN.setdefault(chr(cps[0]), {})[tag] = ch
            elif len(cps) == 2 and cps[0] == 0x644 and tag in ("isolated", "final"):
                _LIG.setdefault((chr(cps[0]), chr(cps[1])), {})[tag] = ch
    _JOIN["\u0640"] = {"isolated": "\u0640", "initial": "\u0640", "medial": "\u0640", "final": "\u0640"}


_build_arabic()
_ALEF = "آأإا"


def _shape_ar(text: str) -> str:
    """يحول الحروف العربية لأشكالها المتصلة (بداية/وسط/نهاية) مع لام-ألف."""
    units, chars, i = [], list(text), 0
    while i < len(chars):
        c = chars[i]
        if unicodedata.category(c) == "Mn" and units:
            units[-1][1] += c
            i += 1
            continue
        if c == "\u0644" and i + 1 < len(chars) and chars[i + 1] in _ALEF and (c, chars[i + 1]) in _LIG:
            units.append([(c, chars[i + 1]), "", "lig"])
            i += 2
            continue
        units.append([c, "", "ch"])
        i += 1

    def jn(u):   # يتصل بالحرف اللي بعده
        return u[2] != "lig" and "initial" in _JOIN.get(u[0], {})

    def jp(u):   # يتصل بالحرف اللي قبله
        return u[2] == "lig" or "final" in _JOIN.get(u[0], {})

    out = []
    for k, u in enumerate(units):
        prev = units[k - 1] if k else None
        nxt = units[k + 1] if k + 1 < len(units) else None
        jprev = prev is not None and jn(prev) and jp(u)
        jnext = nxt is not None and jn(u) and jp(nxt)
        if u[2] == "lig":
            f = _LIG[u[0]]
            glyph = f.get("final" if jprev else "isolated") or f.get("isolated")
        else:
            forms = _JOIN.get(u[0])
            if not forms:
                glyph = u[0]
            else:
                key = "medial" if (jprev and jnext) else "final" if jprev else "initial" if jnext else "isolated"
                glyph = forms.get(key) or forms.get("isolated") or u[0]
        out.append(glyph + u[1])
    return "".join(out)


_MIRROR = str.maketrans("()[]{}<>«»", ")(][}{><»«")


def _bidi(text: str) -> str:
    """ترتيب مرئي مبسط (اتجاه الفقرة: يمين←يسار): النص العربي يتعكس، والأرقام واللاتيني يبقون."""
    cl = []
    for c in text:
        if unicodedata.category(c) == "Mn" and cl:
            cl[-1] += c
        else:
            cl.append(c)
    n = len(cl)
    cls = [unicodedata.bidirectional(c[0]) for c in cl]
    for i in range(n):
        if cls[i] in ("ET", "ES") and ((i > 0 and cls[i - 1] == "EN") or (i + 1 < n and cls[i + 1] == "EN")):
            cls[i] = "EN"
    for i in range(1, n - 1):
        if cls[i] in ("CS", "ES") and cls[i - 1] == "EN" and cls[i + 1] == "EN":
            cls[i] = "EN"
    dirs = ["R" if b in ("R", "AL") else "L" if b in ("L", "EN", "AN") else "N" for b in cls]
    i = 0
    while i < n:
        if dirs[i] != "N":
            i += 1
            continue
        j = i
        while j < n and dirs[j] == "N":
            j += 1
        left = dirs[i - 1] if i > 0 else "R"
        right = dirs[j] if j < n else "R"
        d = left if left == right else "R"
        for k in range(i, j):
            dirs[k] = d
        i = j
    runs, i = [], 0
    while i < n:
        j = i
        while j < n and dirs[j] == dirs[i]:
            j += 1
        runs.append((dirs[i], cl[i:j]))
        i = j
    out = []
    for d, seg in reversed(runs):
        if d == "R":
            out.extend(c.translate(_MIRROR) if len(c) == 1 else c[0].translate(_MIRROR) + c[1:] for c in reversed(seg))
        else:
            out.extend(seg)
    return "".join(out)


def _has_arabic(s: str) -> bool:
    return any("\u0600" <= c <= "\u06ff" or "\ufb50" <= c <= "\ufeff" for c in s)


def rtl(text: str) -> str:
    text = unicodedata.normalize("NFKC", text or "")
    return _bidi(_shape_ar(text)) if _has_arabic(text) else text


# ═══════════════════════════ الخطوط ═══════════════════════════
_BASIC = getattr(getattr(ImageFont, "Layout", None), "BASIC", getattr(ImageFont, "LAYOUT_BASIC", 0))
_BOLD = ("Cairo-Bold.ttf", "Tajawal-Bold.ttf", "NotoSansArabic-Bold.ttf", "DejaVuSans-Bold.ttf")
_REG = ("Cairo-Regular.ttf", "Tajawal-Regular.ttf", "NotoSansArabic-Regular.ttf", "DejaVuSans.ttf")
_SYS = ("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf")


@functools.lru_cache(maxsize=128)
def _font(px: int, bold: bool = True):
    names = _BOLD if bold else _REG
    cands = [os.path.join(FONT_DIR, n) for n in names] + [_SYS[0 if bold else 1]]
    for p in cands:
        if os.path.exists(p):
            try:
                # BASIC: التشكيل والاتجاه نسويه بنفسنا (RAQM كان يعكس النص مرة ثانية)
                return ImageFont.truetype(p, px, layout_engine=_BASIC)
            except Exception:
                continue
    return ImageFont.load_default()


@functools.lru_cache(maxsize=4096)
def _has_glyph(ch: str) -> bool:
    f = _font(40, True)
    try:
        return f.getmask(ch).tobytes() != f.getmask("\uffff").tobytes()
    except Exception:
        return True


def clean(text: str, fallback: str = "عضو") -> str:
    """يشيل الإيموجي والرموز اللي ما يدعمها الخط (بدل المربعات)."""
    text = unicodedata.normalize("NFKC", text or "")
    out = []
    for ch in text:
        cat = unicodedata.category(ch)
        if cat in ("Cs", "Cn", "Co", "Cf") or ord(ch) >= 0x1F000 or ch in "\ufe0f\u200d":
            continue
        if cat == "So" and not _has_glyph(ch):
            continue
        if cat[0] in "LNPS" and ch != " " and not _has_glyph(ch):
            continue
        out.append(" " if ch in "\n\t" else ch)
    r = " ".join("".join(out).split())
    return r or fallback


# ═══════════════════════════ أدوات الرسم ═══════════════════════════
@functools.lru_cache(maxsize=512)
def _grad_l(w: int, h: int, mode: str):
    base = Image.linear_gradient("L")
    gv = base.resize((w, h), Image.BILINEAR)
    if mode == "v":
        return gv
    gh = base.rotate(90).resize((w, h), Image.BILINEAR)
    if mode == "h":
        return gh
    return ImageChops.add(gv, gh, scale=2)


def gradient(size, c1, c2, mode="d"):
    g = _grad_l(size[0], size[1], mode)
    return Image.composite(Image.new("RGB", size, tuple(c2)), Image.new("RGB", size, tuple(c1)), g)


def paint(cv, pos, mask, fill, alpha=1.0, mode="d"):
    """يلصق لون/تدرج على الكانفس بقناع."""
    if alpha < 1:
        mask = mask.point(lambda v: int(v * alpha))
    if isinstance(fill[0], (tuple, list)):
        img = gradient(mask.size, fill[0], fill[1], mode)
    else:
        img = Image.new("RGB", mask.size, tuple(fill))
    cv.paste(img, pos, mask)


def lighten(c, t):
    return tuple(int(v + (255 - v) * t) for v in c[:3])


def darken(c, t):
    return tuple(int(v * (1 - t)) for v in c[:3])


def text(cv, xy, s, size, fill=(255, 255, 255), anchor="mm", bold=True, maxw=None, shadow=True, min_size=11):
    s = rtl(s)
    px = P(size)
    f = _font(px, bold)
    if maxw:
        while f.getlength(s) > P(maxw) and px > P(min_size):
            px -= 2
            f = _font(px, bold)
    d = ImageDraw.Draw(cv, "RGBA")
    x, y = P(xy[0]), P(xy[1])
    if shadow:
        d.text((x + P(1.2), y + P(1.8)), s, font=f, fill=(0, 0, 0, 150), anchor=anchor)
    d.text((x, y), s, font=f, fill=tuple(fill) + (255,), anchor=anchor)
    return f.getlength(s) / S


def fmt_num(n) -> str:
    n = int(n or 0)
    if abs(n) >= 10_000_000_000:
        return f"{n / 1e9:.1f}B"
    if abs(n) >= 100_000_000:
        return f"{n / 1e6:.0f}M"
    return f"{n:,}"


# ═══════════════════════════ الأشكال ═══════════════════════════
def _chaikin(pts, it=3):
    for _ in range(it):
        new, n = [], len(pts)
        for i in range(n):
            p, q = pts[i], pts[(i + 1) % n]
            new.append((0.75 * p[0] + 0.25 * q[0], 0.75 * p[1] + 0.25 * q[1]))
            new.append((0.25 * p[0] + 0.75 * q[0], 0.25 * p[1] + 0.75 * q[1]))
        pts = new
    return pts


def _smooth(vals, k):
    n = len(vals)
    return [sum(vals[(i + j) % n] for j in range(-k, k + 1)) / (2 * k + 1) for i in range(n)]


def _ngon(n, phi):
    def f(t):
        a = (t - phi) % (2 * math.pi / n)
        return math.cos(math.pi / n) / math.cos(a - math.pi / n)
    return f


def _recenter(pts):
    xs, ys = [p[0] for p in pts], [p[1] for p in pts]
    cx, cy = (max(xs) + min(xs)) / 2, (max(ys) + min(ys)) / 2
    return [(x - cx, y - cy) for x, y in pts]


@functools.lru_cache(maxsize=None)
def unit_shape(kind: str):
    N = 720
    ts = [2 * math.pi * i / N for i in range(N)]

    def polar(fn, k=0, scale=1.0):
        rs = [fn(t) for t in ts]
        if k:
            rs = _smooth(rs, k)
        return [(scale * r * math.cos(t), scale * r * math.sin(t)) for r, t in zip(rs, ts)]

    if kind == "circle":
        pts = polar(lambda t: 1.0)
    elif kind == "wavy":
        pts = polar(lambda t: 1 + 0.045 * math.sin(14 * t), scale=1 / 1.045)
    elif kind == "scallop":
        pts = polar(lambda t: 0.88 + 0.12 * math.cos(10 * t))
    elif kind == "quatrefoil":
        pts = polar(lambda t: 0.88 + 0.12 * math.cos(4 * t), scale=1.04)
    elif kind == "gear":
        pts = polar(lambda t: 0.86 + 0.14 * (0.5 + 0.5 * math.tanh(5 * math.cos(12 * t))))
    elif kind == "squircle":
        pts = polar(lambda t: (abs(math.cos(t)) ** 4 + abs(math.sin(t)) ** 4) ** -0.25, scale=0.9)
    elif kind == "hexagon":
        pts = polar(_ngon(6, 0.0), k=6)
    elif kind == "octagon":
        pts = polar(_ngon(8, math.pi / 8), k=5, scale=1.03)
    elif kind == "pentagon":
        pts = _recenter(polar(_ngon(5, -math.pi / 2), k=8, scale=1.06))
    elif kind == "diamond":
        pts = polar(_ngon(4, 0.0), k=16, scale=1.1)
    elif kind in ("star8", "star6"):
        n = 8 if kind == "star8" else 6
        inner = 0.74 if n == 8 else 0.66
        v = []
        for i in range(2 * n):
            a = math.pi * i / n - math.pi / 2
            r = 1.0 if i % 2 == 0 else inner
            v.append((r * math.cos(a), r * math.sin(a)))
        pts = _chaikin(v, 3)
    elif kind == "ice":
        # بلور جليد: 6 بلورات كبيرة + 6 صغيرة بحواف حادة (بدون تنعيم)
        pts = []
        for k in range(6):
            a0 = math.radians(60 * k - 90)
            for da, r in ((0, 1.0), (15, 0.855), (30, 0.93), (45, 0.855)):
                a = a0 + math.radians(da)
                pts.append((r * math.cos(a), r * math.sin(a)))
    elif kind == "shield":
        v = [(-0.92, -0.80), (0.92, -0.80), (0.92, 0.02), (0.60, 0.62), (0.0, 1.0), (-0.60, 0.62), (-0.92, 0.02)]
        pts = _recenter(_chaikin(v, 4))
    elif kind == "heart":
        pts = []
        for i in range(N):
            t = 2 * math.pi * i / N
            x = 16 * math.sin(t) ** 3
            y = -(13 * math.cos(t) - 5 * math.cos(2 * t) - 2 * math.cos(3 * t) - math.cos(4 * t))
            pts.append((x / 17.0, y / 17.0))
        pts = _recenter(pts)
    else:
        pts = polar(lambda t: 1.0)
    return tuple(pts)


def shape_mask(kind, size, cx, cy, r):
    m = Image.new("L", size, 0)
    ImageDraw.Draw(m).polygon([(cx + x * r, cy + y * r) for x, y in unit_shape(kind)], fill=255)
    return m


# ═══════════════════════════ الزخارف ═══════════════════════════
def _star4(d, x, y, r):
    pts = []
    for i in range(8):
        a = math.pi * i / 4 - math.pi / 2
        rr = r if i % 2 == 0 else r * 0.28
        pts.append((x + rr * math.cos(a), y + rr * math.sin(a)))
    d.polygon(pts, fill=255)


def _deco(name, m, d, c, R, kind):
    """يرسم زخرفة على القناع m (قناع التدرج). c = مركز الزون، R = نصف قطر الإطار."""
    size = m.size
    pts = unit_shape(kind)
    N = len(pts)

    def edge(i):                       # نقطة على حافة الشكل + اتجاه الخروج
        x, y = pts[i % N]
        L = math.hypot(x, y) or 1
        return c + x * R, c + y * R, x / L, y / L

    if name == "double":
        ring = ImageChops.subtract(shape_mask(kind, size, c, c, R + P(11)), shape_mask(kind, size, c, c, R + P(7.5)))
        m.paste(ImageChops.lighter(m, ring))
    elif name == "halo":
        ring = ImageChops.subtract(shape_mask(kind, size, c, c, R + P(17)), shape_mask(kind, size, c, c, R + P(14.5)))
        m.paste(ImageChops.lighter(m, ring))
    elif name == "dots":
        for i in range(30):
            x, y, ux, uy = edge(int(i * N / 30))
            r = P(3.4)
            d.ellipse((x + ux * P(15) - r, y + uy * P(15) - r, x + ux * P(15) + r, y + uy * P(15) + r), fill=255)
    elif name == "ticks":
        for i in range(48):
            x, y, ux, uy = edge(int(i * N / 48))
            d.line((x + ux * P(7), y + uy * P(7), x + ux * P(16), y + uy * P(16)), fill=255, width=P(3))
    elif name == "orbit":
        for ang, rad in ((-40, 9), (140, 6.5), (215, 4.5)):
            a = math.radians(ang)
            x, y = c + math.cos(a) * (R + P(21)), c + math.sin(a) * (R + P(21))
            r = P(rad)
            d.ellipse((x - r, y - r, x + r, y + r), fill=255)
    elif name == "sparkle":
        for ang, sz in ((-38, 17), (150, 12), (18, 8)):
            a = math.radians(ang)
            _star4(d, c + math.cos(a) * (R + P(14)), c + math.sin(a) * (R + P(14)), P(sz))
    elif name == "rays":
        for i in range(28):
            a = 2 * math.pi * i / 28
            ln = P(24) if i % 2 == 0 else P(13)
            r0, r1 = R + P(5), R + P(5) + ln
            w = 0.045
            d.polygon([(c + math.cos(a - w) * r0, c + math.sin(a - w) * r0), (c + math.cos(a) * r1, c + math.sin(a) * r1),
                       (c + math.cos(a + w) * r0, c + math.sin(a + w) * r0)], fill=255)
    elif name == "corners":
        h, ln = R * 1.12, R * 0.36
        for sx in (-1, 1):
            for sy in (-1, 1):
                x, y = c + sx * h, c + sy * h
                d.line((x, y, x - sx * ln, y), fill=255, width=P(5))
                d.line((x, y, x, y - sy * ln), fill=255, width=P(5))
    elif name == "crown":
        yb, w, h = c - R + P(10), R * 1.12, R * 0.68
        poly = [(c - w / 2, yb), (c - w / 2, yb - h * 0.55), (c - w * 0.26, yb - h * 0.26), (c, yb - h * 0.88),
                (c + w * 0.26, yb - h * 0.26), (c + w / 2, yb - h * 0.55), (c + w / 2, yb)]
        d.polygon(poly, fill=255)
        for x, y in ((c - w / 2, yb - h * 0.55), (c, yb - h * 0.88), (c + w / 2, yb - h * 0.55)):
            d.ellipse((x - P(6), y - P(14), x + P(6), y - P(2)), fill=255)
    elif name == "wings":
        for s in (-1, 1):
            rx = c + s * (R - P(6))
            for k, (ln, y0, tip) in enumerate(((0.44, -0.12, -0.78), (0.50, 0.10, -0.34), (0.38, 0.32, 0.06))):
                blade = [(0, y0 * R), (s * ln * R, tip * R), (s * ln * R * 0.80, (tip + 0.20) * R), (0, (y0 + 0.24) * R)]
                blade = _chaikin(blade, 3)
                d.polygon([(rx + x, c + y) for x, y in blade], fill=255)


# ═══════════════════════════ شريط اللفل ═══════════════════════════
def _bar_shapes(style, bw, bh):
    """يرجع (track, outline|None): track = المنطقة اللي ينملي فيها التقدم."""
    track = Image.new("L", (bw, bh), 0)
    d = ImageDraw.Draw(track)
    outline = None
    if style == "pill":
        d.rounded_rectangle((0, 0, bw - 1, bh - 1), radius=bh // 2, fill=255)
    elif style == "blocks":
        n, gap = 18, P(4)
        sw = (bw - gap * (n - 1)) / n
        for i in range(n):
            x = i * (sw + gap)
            d.rounded_rectangle((x, 0, x + sw, bh - 1), radius=P(4), fill=255)
    elif style == "slant":
        sk = int(bh * 0.7)
        d.polygon([(sk, 0), (bw - 1, 0), (bw - 1 - sk, bh - 1), (0, bh - 1)], fill=255)
    elif style == "double":
        outline = Image.new("L", (bw, bh), 0)
        ImageDraw.Draw(outline).rounded_rectangle((0, 0, bw - 1, bh - 1), radius=bh // 2, outline=255, width=P(3))
        t = P(7)
        d.rounded_rectangle((t, t, bw - 1 - t, bh - 1 - t), radius=max(1, bh // 2 - t), fill=255)
    elif style == "notch":
        c = int(bh * 0.38)
        d.polygon([(c, 0), (bw - 1 - c, 0), (bw - 1, c), (bw - 1, bh - 1 - c), (bw - 1 - c, bh - 1), (c, bh - 1),
                   (0, bh - 1 - c), (0, c)], fill=255)
    elif style == "dots":
        n = 27
        step = bw / n
        r = bh * 0.40
        for i in range(n):
            x = step * (i + 0.5)
            d.ellipse((x - r, bh / 2 - r, x + r, bh / 2 + r), fill=255)
    elif style == "chevron":
        n = 15
        step = bw / n
        tip = bh * 0.5
        for i in range(n):
            x0 = i * step
            w = step - P(3)
            d.polygon([(x0, bh / 2), (x0 + tip, 0), (x0 + w, 0), (x0 + w - tip, bh / 2), (x0 + w, bh - 1), (x0 + tip, bh - 1)],
                      fill=255)
    elif style == "bevel":
        d.polygon([(0, bh / 2), (bh * 0.75, 0), (bw - 1, 0), (bw - 1, bh - 1), (bh * 0.75, bh - 1)], fill=255)
    elif style == "ticks":
        n = 46
        step = bw / n
        for i in range(n):
            x = step * (i + 0.5)
            hh = bh if i % 4 == 0 else bh * 0.66
            d.rectangle((x - step * 0.2, (bh - hh) / 2, x + step * 0.2, (bh + hh) / 2), fill=255)
    elif style == "frost":
        # أعمدة بلّورية مدببة من فوق وتحت بارتفاعات متبادلة
        n = 24
        step = bw / n
        gap = P(2.5)
        for i in range(n):
            x0 = i * step
            w = step - gap
            hh = bh if i % 2 == 0 else bh * 0.72
            top, bot = (bh - hh) / 2, (bh + hh) / 2
            sh = hh * 0.24
            d.polygon([(x0 + w / 2, top), (x0 + w, top + sh), (x0 + w, bot - sh), (x0 + w / 2, bot),
                       (x0, bot - sh), (x0, top + sh)], fill=255)
    elif style == "glow":
        t = int(bh * 0.30)
        d.rounded_rectangle((0, (bh - t) // 2, bw - 1, (bh + t) // 2), radius=t // 2, fill=255)
    else:
        d.rounded_rectangle((0, 0, bw - 1, bh - 1), radius=bh // 2, fill=255)
    return track, outline


def draw_bar(cv, box, style, pct, pal):
    x0, y0, x1, y1 = [P(v) for v in box]
    bw, bh = x1 - x0, y1 - y0
    track, outline = _bar_shapes(style, bw, bh)
    # الفراغ (القسم غير المملوء)
    paint(cv, (x0, y0), track, (255, 255, 255), alpha=0.16)
    # التقدم من اليمين لليسار (اتجاه عربي)
    pct = max(0.0, min(1.0, pct))
    rect = Image.new("L", (bw, bh), 0)
    ImageDraw.Draw(rect).rectangle((int(bw * (1 - pct)), 0, bw, bh), fill=255)
    fill = ImageChops.multiply(track, rect)
    if style == "glow" or pct > 0:
        gl = Image.new("L", (bw + P(40), bh + P(40)), 0)
        gl.paste(fill, (P(20), P(20)))
        gl = gl.filter(ImageFilter.GaussianBlur(P(7 if style == "glow" else 4)))
        paint(cv, (x0 - P(20), y0 - P(20)), gl, pal[1], alpha=0.75 if style == "glow" else 0.35)
    paint(cv, (x0, y0), fill, pal, mode="h")
    if outline is not None:
        paint(cv, (x0, y0), outline, pal, mode="h")
    if style == "glow" and pct > 0:      # رأس مضيء
        hx = x0 + int(bw * (1 - pct))
        hd = Image.new("L", (P(30), P(30)), 0)
        ImageDraw.Draw(hd).ellipse((P(5), P(5), P(25), P(25)), fill=255)
        paint(cv, (hx - P(15), y0 + bh // 2 - P(15)), hd, (255, 255, 255))


# ═══════════════════════════ الصورة + الإطار + الشارة ═══════════════════════════
AV_CX, AV_CY, AV_R = 836, 204, 108       # مركز ونصف قطر الإطار (بوحدات البطاقة)
RING_T = 11


def _placeholder_avatar(size, accent):
    im = gradient((size, size), lighten(accent, 0.2), darken(accent, 0.4), "d")
    return im



# ═══════════════════════════ فن إطار «الصقيع الأول» (f31) ═══════════════════════════
def _snowflake(d, x, y, r, w):
    """ندفة ثلج سداسية بفروع (خطوط على قناع L)."""
    for i in range(6):
        a = math.pi * i / 3 + math.pi / 6
        d.line((x, y, x + math.cos(a) * r, y + math.sin(a) * r), fill=255, width=w)
        for t, bl in ((0.52, 0.40), (0.80, 0.26)):
            bx, by = x + math.cos(a) * r * t, y + math.sin(a) * r * t
            for sg in (-1, 1):
                b = a + sg * math.radians(55)
                d.line((bx, by, bx + math.cos(b) * r * bl, by + math.sin(b) * r * bl), fill=255, width=w)
    d.ellipse((x - w, y - w, x + w, y + w), fill=255)


def _frost_layer(cv, pos, mask, top, bottom, edge=(16, 38, 92), grow=1.6):
    """يلصق عنصر جليدي: حد داكن + تدرج عمودي."""
    k = P(grow) * 2 + 1
    paint(cv, pos, mask.filter(ImageFilter.MaxFilter(k)), edge, alpha=0.6)
    paint(cv, pos, mask, (top, bottom), mode="v")


def _bez(p0, p1, p2, n=28):
    return [((1 - t) ** 2 * p0[0] + 2 * (1 - t) * t * p1[0] + t * t * p2[0],
             (1 - t) ** 2 * p0[1] + 2 * (1 - t) * t * p1[1] + t * t * p2[1]) for t in (i / n for i in range(n + 1))]


def _frost_back(cv, ox, oy, Z, c, R):
    pass


def _frost_art(cv, ox, oy, Z, c, R, T):
    """قبعة سانتا فوق الإطار + ثلج يتساقط حوله وفوقه."""
    import random
    rng = random.Random(12)
    circ = lambda r: shape_mask("circle", (Z, Z), c, c, r)
    u = lambda v: P(v)

    # 1) ضباب صقيع ناعم على حواف الصورة + خط لمعة داخلي
    fog = ImageChops.subtract(circ(R - T + P(1)), circ(R - T - P(16)).filter(ImageFilter.GaussianBlur(P(8))))
    paint(cv, (ox, oy), fog, (226, 243, 255), alpha=0.55)
    line = ImageChops.subtract(circ(R - T - P(3)), circ(R - T - P(5)))
    paint(cv, (ox, oy), line, (255, 255, 255), alpha=0.7)

    # 2) جسم القبعة الأحمر (مائل ومتدلي للجهة اليمنى)
    pt = lambda x, y: (c + u(x), c + u(y))
    L, M, D, Rb = (-82, -70), (4, -176), (92, -112), (86, -62)
    path = (_bez(pt(*L), pt(-84, -170), pt(*M)) + _bez(pt(*M), pt(88, -190), pt(*D))[1:]
            + _bez(pt(*D), pt(70, -120), pt(*Rb))[1:]
            + [(c + math.cos(a) * (R - P(2)), c + math.sin(a) * (R - P(2)))
               for a in (math.radians(-36 - 124 * i / 24) for i in range(25))])
    hat = Image.new("L", (Z, Z), 0)
    ImageDraw.Draw(hat).polygon(path, fill=255)
    hat = hat.filter(ImageFilter.GaussianBlur(P(1.2))).point(lambda v: 255 if v > 120 else 0)
    _frost_layer(cv, (ox, oy), hat, (240, 70, 74), (158, 18, 36), edge=(70, 8, 20), grow=1.8)
    # ظل وثنية على القبعة
    fold = Image.new("L", (Z, Z), 0)
    fd = ImageDraw.Draw(fold)
    fd.line(_bez(pt(-34, -86), pt(-22, -140), pt(-2, -168)), fill=255, width=P(3))
    fd.line(_bez(pt(30, -78), pt(54, -112), pt(70, -140)), fill=255, width=P(2.4))
    paint(cv, (ox, oy), ImageChops.multiply(fold, hat), (110, 8, 24), alpha=0.55)
    hl = Image.new("L", (Z, Z), 0)
    ImageDraw.Draw(hl).line(_bez(pt(-62, -100), pt(-60, -146), pt(-30, -168)), fill=255, width=P(3.2))
    paint(cv, (ox, oy), ImageChops.multiply(hl, hat), (255, 150, 150), alpha=0.7)

    # 3) الفرو الأبيض (شريط مموّج فوق الحلقة) + بومبوم
    fur = Image.new("L", (Z, Z), 0)
    a0, a1, n = math.radians(-160), math.radians(-22), 260
    out_, in_ = [], []
    for i in range(n + 1):
        t = i / n
        th = a0 + (a1 - a0) * t
        env = math.sin(math.pi * t) ** 0.35
        bump = abs(math.sin(t * math.pi * 9)) ** 0.7
        ro = R + P(5) + P(11) * env + P(2.5) * bump
        ri = R - P(6) - P(10) * env - P(3) * (1 - bump)
        out_.append((c + math.cos(th) * ro, c + math.sin(th) * ro))
        in_.append((c + math.cos(th) * ri, c + math.sin(th) * ri))
    ImageDraw.Draw(fur).polygon(out_ + in_[::-1], fill=255)
    fur = fur.filter(ImageFilter.GaussianBlur(P(1.6))).point(lambda v: 255 if v > 115 else 0)
    _frost_layer(cv, (ox, oy), fur, (255, 255, 255), (204, 224, 246), edge=(40, 60, 110), grow=1.8)
    tex = Image.new("L", (Z, Z), 0)
    td = ImageDraw.Draw(tex)
    for _ in range(46):
        th = rng.uniform(a0, a1)
        rr = R + P(rng.uniform(-8, 12))
        x, y = c + math.cos(th) * rr, c + math.sin(th) * rr
        td.ellipse((x - P(1.5), y - P(1.5), x + P(1.5), y + P(1.5)), fill=255)
    paint(cv, (ox, oy), ImageChops.multiply(tex, fur), (150, 190, 236), alpha=0.8)
    pom = Image.new("L", (Z, Z), 0)
    pd = ImageDraw.Draw(pom)
    px, py = c + u(D[0]), c + u(D[1])
    for k in range(9):
        a = 2 * math.pi * k / 9
        pd.ellipse((px + math.cos(a) * P(8) - P(8.5), py + math.sin(a) * P(8) - P(8.5),
                    px + math.cos(a) * P(8) + P(8.5), py + math.sin(a) * P(8) + P(8.5)), fill=255)
    pd.ellipse((px - P(12), py - P(12), px + P(12), py + P(12)), fill=255)
    _frost_layer(cv, (ox, oy), pom, (255, 255, 255), (206, 226, 248), edge=(40, 60, 110), grow=1.8)

    # 4) ثلج يتساقط: نقاط بأحجام مختلفة + كم ندفة + ثلج متراكم على القبعة
    sn = Image.new("L", (Z, Z), 0)
    sd = ImageDraw.Draw(sn)
    big = Image.new("L", (Z, Z), 0)
    bd = ImageDraw.Draw(big)
    for _ in range(70):
        ang = rng.uniform(0, 2 * math.pi)
        rad = R + P(rng.uniform(-70, 62)) * rng.random() ** 0.5
        x, y = c + math.cos(ang) * rad * 1.05, c + math.sin(ang) * rad
        if y > c + R + P(22):
            continue
        r = P(rng.choice((1.3, 1.6, 2.0, 2.4, 3.0, 3.8)))
        (bd if r > P(2.7) else sd).ellipse((x - r, y - r, x + r, y + r), fill=255)
    paint(cv, (ox, oy), big.filter(ImageFilter.MaxFilter(P(1.2) * 2 + 1)), (30, 56, 110), alpha=0.5)
    paint(cv, (ox, oy), sn, (255, 255, 255), alpha=0.9)
    paint(cv, (ox, oy), big, (255, 255, 255))
    fl = Image.new("L", (Z, Z), 0)
    fdd = ImageDraw.Draw(fl)
    for ang, rad, sz in ((195, 34, 13), (-8, 38, 11), (150, 40, 9), (-176, 60, 7)):
        a = math.radians(ang)
        _snowflake(fdd, c + math.cos(a) * (R + P(rad)), c + math.sin(a) * (R + P(rad)), P(sz), P(1.7))
    _frost_layer(cv, (ox, oy), fl, (255, 255, 255), (186, 222, 255), grow=1.4)
    sp = Image.new("L", (Z, Z), 0)
    spd = ImageDraw.Draw(sp)
    for ang, rad, sz in ((20, 10, 9), (205, 16, 7), (130, 26, 6)):
        a = math.radians(ang)
        _star4(spd, c + math.cos(a) * (R + P(rad)), c + math.sin(a) * (R + P(rad)), P(sz))
    paint(cv, (ox, oy), sp, (255, 255, 255))


def draw_avatar_frame(cv, avatar_img, fr, pal):
    kind = fr["shape"]
    Z = P(2 * 190)
    c = Z // 2
    ox, oy = P(AV_CX) - c, P(AV_CY) - c
    R, T = P(AV_R), P(RING_T)
    outer = shape_mask(kind, (Z, Z), c, c, R)
    inner = shape_mask(kind, (Z, Z), c, c, R - T)
    ring = ImageChops.subtract(outer, inner)

    deco = Image.new("L", (Z, Z), 0)
    dd = ImageDraw.Draw(deco)
    for name in fr["deco"]:
        _deco(name, deco, dd, c, R, kind)

    # 1) خلفية داكنة ناعمة تبرز الإطار
    back = shape_mask(kind, (Z, Z), c, c, R + P(6)).filter(ImageFilter.GaussianBlur(P(16)))
    paint(cv, (ox, oy), back, (0, 0, 0), alpha=0.55)
    # 2) توهج ملون
    halo = "halo" in fr["deco"]
    glow = ImageChops.lighter(ring, deco).filter(ImageFilter.GaussianBlur(P(10 if halo else 7)))
    paint(cv, (ox, oy), glow, pal[1], alpha=0.95 if halo else 0.6)
    if "frost" in fr["deco"]:
        _frost_back(cv, ox, oy, Z, c, R)
    # 3) الصورة بقص شكل الإطار
    D = 2 * (R - T) + P(2)
    av = ImageOps.fit(avatar_img.convert("RGB"), (D, D), Image.LANCZOS)
    patch = Image.new("RGB", (Z, Z), (14, 16, 26))
    patch.paste(av, (c - D // 2, c - D // 2))
    cv.paste(patch, (ox, oy), shape_mask(kind, (Z, Z), c, c, R - T + P(1)))
    # 4) الزخارف + الحلقة
    if deco.getbbox():
        stroke = deco.filter(ImageFilter.MaxFilter(P(1.5) * 2 + 1))
        paint(cv, (ox, oy), stroke, (0, 0, 0), alpha=0.45)
        paint(cv, (ox, oy), deco, pal)
    paint(cv, (ox, oy), ring, pal)
    # لمعة خفيفة
    sheen = ImageChops.multiply(ring, _grad_l(Z, Z, "d").point(lambda v: max(0, 200 - v * 2)))
    paint(cv, (ox, oy), sheen, (255, 255, 255), alpha=0.5)
    if "frost" in fr["deco"]:
        _frost_art(cv, ox, oy, Z, c, R, T)


def draw_badge(cv, cx, cy, r, kind, pal, label):
    Z = P(2 * (r + 16))
    c = Z // 2
    ox, oy = P(cx) - c, P(cy) - c
    R, T = P(r), P(6)
    outer = shape_mask(kind, (Z, Z), c, c, R)
    inner = shape_mask(kind, (Z, Z), c, c, R - T)
    ring = ImageChops.subtract(outer, inner)
    paint(cv, (ox, oy), outer.filter(ImageFilter.GaussianBlur(P(9))), pal[1], alpha=0.65)
    paint(cv, (ox, oy), inner, (12, 14, 24), alpha=0.92)
    paint(cv, (ox, oy), ring, pal)
    sheen = ImageChops.multiply(ring, _grad_l(Z, Z, "d").point(lambda v: max(0, 200 - v * 2)))
    paint(cv, (ox, oy), sheen, (255, 255, 255), alpha=0.45)
    text(cv, (cx, cy + 1), str(label), r * 0.95, (255, 255, 255), "mm", maxw=r * 1.25, min_size=16)


def chip(cv, box, pal, label, value):
    x0, y0, x1, y1 = [P(v) for v in box]
    m = Image.new("L", (x1 - x0, y1 - y0), 0)
    ImageDraw.Draw(m).rounded_rectangle((0, 0, m.width - 1, m.height - 1), radius=P(14), fill=255)
    paint(cv, (x0, y0), m, (6, 8, 16), alpha=0.5)
    d = ImageDraw.Draw(cv, "RGBA")
    d.rounded_rectangle((x0, y0, x1, y1), radius=P(14), outline=tuple(pal[1]) + (120,), width=P(1.5))
    bx = box[2] - 16
    text(cv, (bx, (box[1] + box[3]) / 2), label, 17, (186, 192, 212), "rm", bold=False, shadow=False)
    text(cv, (box[0] + 16, (box[1] + box[3]) / 2), value, 24, (255, 255, 255), "lm", maxw=(box[2] - box[0]) - 100)


# ═══════════════════════════ الخلفية ═══════════════════════════
@functools.lru_cache(maxsize=10)
def _asset(name):
    p = os.path.join(BG_DIR, name + ".jpg")
    if not os.path.exists(p):
        return None
    try:
        return Image.open(p).convert("RGB")
    except Exception:
        return None


def bg_file_for(bg_key):
    """'bg:aurora' → aurora ، 'set:minecraft' → set_minecraft"""
    if not bg_key:
        return None
    kind, _, name = bg_key.partition(":")
    return name if kind == "bg" else f"set_{name}" if kind == "set" else None


def _default_bg(accent):
    w, h = W * S, H * S
    cv = gradient((w, h), darken(accent, 0.62), (9, 11, 20), "d")
    blobs = Image.new("RGB", (w // 4, h // 4), (0, 0, 0))
    d = ImageDraw.Draw(blobs)
    for x, y, r, k in ((0.86, 0.45, 0.30, 0.55), (0.12, 0.10, 0.22, 0.35), (0.55, 1.0, 0.28, 0.3)):
        col = tuple(int(v * k) for v in accent)
        d.ellipse(((x - r) * blobs.width, (y - r * 1.6) * blobs.height, (x + r) * blobs.width, (y + r * 1.6) * blobs.height), fill=col)
    blobs = blobs.filter(ImageFilter.GaussianBlur(P(10))).resize((w, h), Image.BILINEAR)
    return ImageChops.screen(cv, blobs)


def make_background(bg_key, banner_bytes, accent):
    w, h = W * S, H * S
    name = bg_file_for(bg_key)
    img = _asset(name) if name else None
    if img is None and banner_bytes:
        try:
            img = Image.open(io.BytesIO(banner_bytes)).convert("RGB")
        except Exception:
            img = None
    if img is not None:
        return ImageOps.fit(img, (w, h), Image.LANCZOS)
    return _default_bg(accent)


def glass(cv, box, radius, tint=(8, 10, 20), strength=0.52, blur=12):
    x0, y0, x1, y1 = [P(v) for v in box]
    region = cv.crop((x0, y0, x1, y1)).filter(ImageFilter.GaussianBlur(P(blur)))
    region = Image.blend(region, Image.new("RGB", region.size, tint), strength)
    m = Image.new("L", region.size, 0)
    ImageDraw.Draw(m).rounded_rectangle((0, 0, region.width - 1, region.height - 1), radius=P(radius), fill=255)
    cv.paste(region, (x0, y0), m)
    ImageDraw.Draw(cv, "RGBA").rounded_rectangle((x0, y0, x1, y1), radius=P(radius), outline=(255, 255, 255, 50), width=P(1.5))


# ═══════════════════════════ رسم البطاقة ═══════════════════════════
def render_card_sync(info: dict, frame=None, color="base", bg=None, title=None) -> bytes:
    """
    info: name, avatar(bytes|None), banner(bytes|None), level, into, need, rank, rank_total, credits, rep,
          messages, voice_hours, total_xp, role(str|None), guild(str), accent((r,g,b))
    frame: id مثل 'f07' أو None (افتراضي بلون السيرفر) • color: base/red/blue/green/purple/set:<key>
    bg: 'bg:aurora' / 'set:minecraft' / None • title: نص اللقب
    """
    accent = tuple(info.get("accent") or (241, 196, 15))
    if frame and frame in FRAME_BY_ID:
        fr = FRAME_BY_ID[frame]
        pal = palette(frame, color)
    else:
        fr = FRAME_BY_ID["f01"]
        pal = (lighten(accent, 0.35), accent)

    cv = make_background(bg, info.get("banner"), accent)
    # تظليل خفيف من اليسار لتبرز المعلومات
    shade = _grad_l(cv.width, cv.height, "h").point(lambda v: int((255 - v) * 0.30))
    paint(cv, (0, 0), shade, (0, 0, 0))

    # الأطقم خلفيتها صورة عمل: زجاج أخف ضبابية عشان الرسمة تبان من وراه، مع تعتيم أقوى للقراءة
    if bg and str(bg).startswith("set:"):
        _st = SET_BY_KEY.get(str(bg)[4:]) or {}
        glass(cv, (24, 24, 686, 396), 30, strength=_st.get("glass") or 0.6, blur=4)
    else:
        glass(cv, (24, 24, 686, 396), 30)

    # ── العمود الأيسر: شارة اللفل + المركز
    draw_badge(cv, 124, 124, 52, fr["num"], pal, info.get("level", 0))
    text(cv, (124, 192), "المستوى", 20, (205, 210, 228), "mm", bold=False)
    text(cv, (124, 246), "المركز", 19, (186, 192, 212), "mm", bold=False)
    text(cv, (124, 286), f"#{info.get('rank', 0)}", 44, (255, 255, 255), "mm", maxw=120)
    text(cv, (124, 326), f"من {info.get('rank_total', 0)}", 18, (186, 192, 212), "mm", bold=False, maxw=120)

    # ── الاسم واللقب
    text(cv, (666, 74), clean(info.get("name", "")), 50, (255, 255, 255), "rm", maxw=440, min_size=24)
    t = clean(title, "") if title else ""
    if t:
        f = _font(P(22))
        tw = min(f.getlength(rtl(t)) / S + 40, 440)
        d = ImageDraw.Draw(cv, "RGBA")
        d.rounded_rectangle((P(666 - tw), P(110), P(666), P(146)), radius=P(18), fill=tuple(pal[1]) + (70,),
                            outline=tuple(pal[0]) + (190,), width=P(1.5))
        text(cv, (666 - tw / 2, 128), t, 22, (255, 255, 255), "mm", maxw=tw - 24, shadow=False)

    # ── شريط اللفل
    need = max(1, int(info.get("need", 1)))
    into = int(info.get("into", 0))
    pct = into / need
    draw_bar(cv, (230, 168, 666, 198), fr["bar"], pct, pal)
    text(cv, (666, 224), f"{int(pct * 100)}%", 21, lighten(pal[0], 0.2), "rm")
    text(cv, (230, 224), f"{fmt_num(into)} / {fmt_num(need)} XP", 19, (205, 210, 228), "lm", bold=False)

    # ── الإحصائيات (شبكة 2×2)
    chip(cv, (454, 250, 666, 302), pal, "الرصيد", f"${fmt_num(info.get('credits', 0))}")
    chip(cv, (230, 250, 442, 302), pal, "السمعة", f"+{fmt_num(info.get('rep', 0))}")
    chip(cv, (454, 312, 666, 364), pal, "الرسائل", fmt_num(info.get("messages", 0)))
    chip(cv, (230, 312, 442, 364), pal, "الصوت", f"{fmt_num(info.get('voice_hours', 0))} س")
    if info.get("guild"):
        text(cv, (666, 382), clean(info["guild"], ""), 15, (150, 156, 178), "rm", bold=False, shadow=False, maxw=420)

    # ── الصورة + الإطار
    try:
        av = Image.open(io.BytesIO(info["avatar"])).convert("RGBA") if info.get("avatar") else None
        if av is not None:
            base = Image.new("RGB", av.size, (20, 22, 34))
            base.paste(av, mask=av.split()[3])
            av = base
    except Exception:
        av = None
    if av is None:
        av = _placeholder_avatar(256, accent)
    draw_avatar_frame(cv, av, fr, pal)

    role = clean(info.get("role") or "", "")
    if role:
        f = _font(P(20))
        rw = min(f.getlength(rtl(role)) / S + 34, 230)
        d = ImageDraw.Draw(cv, "RGBA")
        d.rounded_rectangle((P(AV_CX - rw / 2), P(346), P(AV_CX + rw / 2), P(382)), radius=P(18), fill=(6, 8, 16, 150),
                            outline=tuple(pal[0]) + (170,), width=P(1.5))
        text(cv, (AV_CX, 364), role, 20, (255, 255, 255), "mm", maxw=rw - 20, shadow=False)

    out = cv.resize((W, H), Image.LANCZOS)
    buf = io.BytesIO()
    out.save(buf, "PNG", compress_level=4)
    return buf.getvalue()


async def setup(bot):
    """ملف مساعد للرسم فقط، لا يضيف أوامر."""
    pass
