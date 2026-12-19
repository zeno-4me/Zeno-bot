"""يرسم شعارات الإنجازات إلى assets/badges. شغله من مجلد المشروع: python tools/make_badges.py
لكل إنجاز {id}.png (الاكتمال) ، وللسهل والمتوسط كمان {id}_half.png (عند النصف)."""
import colorsys
import math
import os
import sys

from PIL import Image, ImageDraw, ImageFilter

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from achievements_data import ACHIEVEMENTS  # noqa: E402

OUT = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "assets", "badges")
SIZE, S = 160, 4
W = (255, 255, 255, 255)


def glyph(name, dr, col, k):
    """يرسم الرمز بإحداثيات 0..100 داخل ImageDraw بمقياس k. col لون الثقوب (لون القرص)."""
    p = lambda *v: [x * k for x in v]
    poly = lambda *v: dr.polygon(p(*v), fill=W)
    ln = lambda *v, w=7: dr.line(p(*v), fill=W, width=int(w * k), joint="curve")
    rr = lambda b, r, **kw: dr.rounded_rectangle(p(*b), r * k, **kw)
    el = lambda b, **kw: dr.ellipse(p(*b), **kw)
    hole = dict(fill=col)
    if name == "chat":
        rr((16, 22, 84, 66), 12, fill=W); poly(30, 62, 28, 82, 50, 64)
        for x in (36, 50, 64): el((x - 5, 39, x + 5, 49), **hole)
    elif name == "mic":
        rr((38, 14, 62, 56), 12, fill=W); dr.arc(p(26, 32, 74, 72), 0, 180, fill=W, width=int(6 * k)); ln(50, 72, 50, 84); ln(36, 86, 64, 86)
    elif name == "headphones":
        dr.arc(p(20, 18, 80, 78), 180, 360, fill=W, width=int(8 * k)); rr((16, 46, 34, 76), 8, fill=W); rr((66, 46, 84, 76), 8, fill=W)
    elif name == "star":
        pts = [(50 + (42 if i % 2 == 0 else 18) * math.sin(i * math.pi / 5), 52 - (42 if i % 2 == 0 else 18) * math.cos(i * math.pi / 5)) for i in range(10)]
        poly(*[c for q in pts for c in q])
    elif name == "heart":
        el((18, 22, 52, 56), fill=W); el((48, 22, 82, 56), fill=W); poly(20, 46, 80, 46, 50, 84)
    elif name == "crown":
        poly(18, 74, 12, 30, 34, 50, 50, 22, 66, 50, 88, 30, 82, 74); rr((18, 78, 82, 88), 4, fill=W)
    elif name == "trophy":
        poly(30, 18, 70, 18, 66, 52, 34, 52); el((38, 40, 62, 64), fill=W)
        dr.arc(p(12, 22, 36, 46), 90, 270, fill=W, width=int(5 * k)); dr.arc(p(64, 22, 88, 46), 270, 90, fill=W, width=int(5 * k))
        rr((44, 58, 56, 74), 2, fill=W); rr((32, 74, 68, 86), 4, fill=W)
    elif name == "flame":
        poly(50, 10, 72, 40, 82, 62, 70, 84, 50, 90, 30, 84, 18, 62, 32, 44, 40, 56, 44, 30)
        poly(50, 56, 62, 72, 56, 86, 44, 86, 38, 72)
        poly(50, 58, 58, 72, 54, 82, 46, 82, 42, 72) if False else None
    elif name == "bolt":
        poly(56, 8, 24, 54, 46, 54, 40, 92, 76, 42, 54, 42)
    elif name == "coin":
        el((16, 16, 84, 84), fill=W); el((26, 26, 74, 74), **hole); ln(50, 36, 50, 64, w=7); ln(42, 42, 58, 42, w=5); ln(42, 58, 58, 58, w=5)
    elif name == "gift":
        rr((18, 40, 82, 84), 5, fill=W); rr((14, 30, 86, 46), 4, fill=W); rr((46, 30, 54, 84), 1, **hole)
        dr.arc(p(26, 10, 52, 34), 160, 360, fill=W, width=int(6 * k)); dr.arc(p(48, 10, 74, 34), 180, 380, fill=W, width=int(6 * k))
    elif name == "sword":
        poly(82, 8, 92, 18, 84, 30, 44, 70, 30, 56, 70, 16); poly(24, 52, 48, 76, 40, 84, 16, 60)
        ln(20, 70, 10, 90, w=8)
    elif name == "flag":
        rr((20, 14, 28, 88), 3, fill=W); poly(28, 16, 82, 26, 28, 52)
    elif name == "clock":
        el((16, 16, 84, 84), outline=W, width=int(8 * k)); ln(50, 50, 50, 28, w=7); ln(50, 50, 66, 58, w=7)
    elif name == "moon":
        el((18, 14, 82, 78), fill=W); el((38, 8, 98, 64), **hole)
        poly(70, 72, 73, 80, 82, 82, 73, 85, 70, 94, 67, 85, 58, 82, 67, 80)
    elif name == "pad":
        rr((10, 32, 90, 72), 20, fill=W); ln(30, 44, 30, 62, w=6); ln(21, 53, 39, 53, w=6)
        el((62, 42, 70, 50), **hole); el((72, 52, 80, 60), **hole)
    elif name == "image":
        rr((14, 20, 86, 80), 8, fill=W); el((26, 30, 42, 46), **hole); dr.polygon(p(18, 76, 40, 52, 54, 66, 66, 54, 82, 76), fill=col)
    elif name == "camera":
        rr((12, 30, 88, 80), 8, fill=W); rr((34, 20, 66, 34), 4, fill=W); el((34, 40, 66, 72), **hole); el((42, 48, 58, 64), fill=W)
    elif name == "film":
        rr((14, 22, 86, 78), 6, fill=W)
        for y in (30, 46, 62):
            rr((18, y, 26, y + 8), 2, **hole); rr((74, y, 82, y + 8), 2, **hole)
        rr((34, 30, 66, 70), 3, **hole); poly(46, 40, 46, 60, 60, 50)
    elif name == "note":
        el((20, 60, 46, 82), fill=W); el((54, 52, 80, 74), fill=W); ln(44, 70, 44, 22, w=7); ln(78, 62, 78, 14, w=7); poly(44, 22, 78, 12, 78, 28, 44, 38)
    elif name == "smile":
        el((14, 14, 86, 86), fill=W); el((32, 36, 42, 48), **hole); el((58, 36, 68, 48), **hole); dr.arc(p(30, 38, 70, 72), 20, 160, fill=col, width=int(6 * k))
    elif name == "key":
        el((14, 30, 54, 70), outline=W, width=int(9 * k)); ln(52, 50, 88, 50, w=9); ln(76, 50, 76, 64, w=8); ln(64, 50, 64, 60, w=8)
    elif name == "book":
        poly(12, 24, 48, 30, 48, 84, 12, 78); poly(88, 24, 52, 30, 52, 84, 88, 78)
    elif name == "target":
        el((12, 12, 88, 88), outline=W, width=int(7 * k)); el((30, 30, 70, 70), outline=W, width=int(7 * k)); el((44, 44, 56, 56), fill=W)
    elif name == "medal":
        poly(30, 10, 50, 10, 58, 40, 42, 40); poly(70, 10, 50, 10, 42, 40, 58, 40); el((24, 34, 76, 86), fill=W)
        pts = [(50 + (18 if i % 2 == 0 else 8) * math.sin(i * math.pi / 5), 60 - (18 if i % 2 == 0 else 8) * math.cos(i * math.pi / 5)) for i in range(10)]
        dr.polygon([(x * k, y * k) for x, y in pts], fill=col)
    elif name == "user":
        el((32, 14, 68, 50), fill=W); dr.pieslice(p(16, 56, 84, 124), 180, 360, fill=W)
    elif name == "users":
        el((16, 24, 44, 52), fill=W); dr.pieslice(p(6, 56, 54, 112), 180, 360, fill=W)
        el((54, 18, 86, 50), fill=W); dr.pieslice(p(42, 54, 98, 118), 180, 360, fill=W)
    elif name == "house":
        poly(50, 12, 90, 46, 78, 46, 78, 84, 22, 84, 22, 46, 10, 46); rr((42, 58, 58, 84), 2, **hole)
    elif name == "castle":
        rr((18, 44, 82, 88), 3, fill=W)
        for x in (14, 42, 70): rr((x, 24, x + 16, 52), 2, fill=W)
        for x in (14, 42, 70): rr((x + 4, 24, x + 12, 32), 1, **hole)
        dr.pieslice(p(40, 62, 60, 102), 180, 360, **hole)
    elif name == "ticket":
        rr((10, 28, 90, 72), 8, fill=W); el((2, 42, 18, 58), **hole); el((82, 42, 98, 58), **hole)
        for y in (36, 46, 56): rr((60, y, 62, y + 6), 1, **hole)
        poly(32, 40, 36, 52, 48, 52, 38, 60, 42, 70, 32, 63, 22, 70, 26, 60, 16, 52, 28, 52)
    elif name == "calendar":
        rr((14, 22, 86, 86), 8, fill=W); rr((14, 22, 86, 40), 8, fill=W)
        rr((22, 46, 78, 78), 3, **hole); ln(30, 12, 30, 30, w=6); ln(70, 12, 70, 30, w=6)
        for x in (30, 46, 62):
            for y in (52, 64): rr((x, y, x + 10, y + 8), 2, fill=W)
    elif name == "at":
        el((14, 14, 86, 86), outline=W, width=int(8 * k)); el((36, 36, 64, 64), fill=W); ln(66, 40, 66, 60, w=7); dr.arc(p(60, 54, 96, 90), 300, 120, fill=W, width=int(6 * k))
    elif name == "cmd":
        rr((10, 18, 90, 82), 10, fill=W); dr.line(p(24, 36, 40, 50, 24, 64), fill=col, width=int(7 * k), joint="curve"); dr.line(p(48, 66, 72, 66), fill=col, width=int(7 * k))
    elif name == "reply":
        poly(10, 46, 44, 18, 44, 36, 62, 36, 90, 62, 90, 84, 66, 56, 44, 56, 44, 74)
    elif name == "pack":
        poly(50, 12, 88, 30, 50, 48, 12, 30); poly(12, 36, 46, 54, 46, 90, 12, 72); poly(88, 36, 54, 54, 54, 90, 88, 72)
    elif name == "thumb":
        rr((14, 46, 30, 86), 3, fill=W); poly(36, 46, 52, 14, 66, 18, 62, 42, 88, 42, 84, 80, 36, 84)
    elif name == "cup":
        poly(18, 34, 72, 34, 66, 74, 24, 74); rr((14, 76, 76, 86), 4, fill=W); dr.arc(p(60, 38, 90, 68), 270, 90, fill=W, width=int(6 * k))
        ln(34, 12, 34, 24, w=5); ln(48, 8, 48, 24, w=5); ln(60, 12, 60, 24, w=5)
    elif name == "ghost":
        el((20, 12, 80, 72), fill=W); poly(20, 42, 80, 42, 80, 88, 68, 76, 56, 88, 44, 76, 32, 88, 20, 76)
        el((34, 38, 46, 52), **hole); el((56, 38, 68, 52), **hole)
    elif name == "skull":
        el((16, 12, 84, 70), fill=W); rr((30, 58, 70, 84), 6, fill=W)
        el((26, 34, 44, 54), **hole); el((56, 34, 74, 54), **hole); poly(50, 56, 44, 66, 56, 66)
        for x in (38, 48, 58): ln(x, 70, x, 82, w=3)
        for x in (38, 48, 58): pass


def hsv(h, s, v):
    r, g, b = colorsys.hsv_to_rgb(h % 1, s, v)
    return (int(r * 255), int(g * 255), int(b * 255), 255)


def shape_mask(tier, size):
    m = Image.new("L", (size, size), 0)
    d = ImageDraw.Draw(m)
    c, r = size / 2, size * 0.47
    if tier == "easy":
        d.ellipse((c - r, c - r, c + r, c + r), fill=255)
    elif tier == "medium":
        d.polygon([(c + r * math.cos(math.radians(60 * i - 90)), c + r * math.sin(math.radians(60 * i - 90))) for i in range(6)], fill=255)
    elif tier == "hard":
        d.polygon([(c - r * .88, c - r * .78), (c + r * .88, c - r * .78), (c + r * .88, c + r * .15), (c, c + r), (c - r * .88, c + r * .15)], fill=255)
    elif tier == "extreme":
        d.polygon([(c + r * math.cos(math.radians(45 * i - 22.5)), c + r * math.sin(math.radians(45 * i - 22.5))) for i in range(8)], fill=255)
    else:
        d.ellipse((c - r, c - r, c + r, c + r), fill=255)
    return m


def inset(mask, px):
    from PIL import ImageChops
    return mask.filter(ImageFilter.MinFilter(px * 2 + 1)) if px else mask


RIM = {"easy": ((235, 165, 95), (150, 85, 35)), "medium": ((235, 240, 250), (130, 140, 160)),
       "hard": ((255, 226, 120), (200, 130, 20)), "extreme": ((255, 130, 150), (140, 20, 60)), "secret": ((210, 170, 255), (80, 30, 160))}


def make(a, half=False):
    size = SIZE * S
    tier = a["tier"]
    hue = (a["idx"] * 0.381966) % 1
    base_s = 0.62 if tier != "secret" else 0.55
    top, bot = hsv(hue, base_s - 0.1, 1.0), hsv(hue + 0.04, base_s + 0.2, 0.6)
    if tier == "secret":
        top, bot = hsv(hue, 0.5, 0.45), hsv(hue + 0.05, 0.7, 0.18)
    if half:   # شعار النصف: معدن رمادي وقرص باهت
        top, bot = (150, 156, 168, 255), (80, 86, 100, 255)
        rim_a, rim_b = (190, 196, 208), (100, 106, 120)
    else:
        rim_a, rim_b = RIM[tier]
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    outer = shape_mask(tier, size)
    # حدود خارجية متدرجة
    grad = Image.linear_gradient("L").resize((size, size))
    rim = Image.composite(Image.new("RGBA", (size, size), rim_b + (255,)), Image.new("RGBA", (size, size), rim_a + (255,)), grad)
    img.paste(rim, (0, 0), outer)
    inner = inset(outer, int(size * 0.045))
    disc = Image.composite(Image.new("RGBA", (size, size), bot), Image.new("RGBA", (size, size), top), grad)
    img.paste(disc, (0, 0), inner)
    # لمعة
    hl = Image.new("L", (size, size), 0)
    ImageDraw.Draw(hl).ellipse((size * 0.12, -size * 0.25, size * 0.88, size * 0.5), fill=70)
    from PIL import ImageChops
    img.paste(Image.new("RGBA", (size, size), (255, 255, 255, 255)), (0, 0), ImageChops.multiply(hl, inner))
    # الرمز
    g = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    gs = int(size * 0.56)
    layer = Image.new("RGBA", (gs, gs), (0, 0, 0, 0))
    glyph(a["glyph"], ImageDraw.Draw(layer), bot[:3] + (255,), gs / 100)
    sh = layer.copy().filter(ImageFilter.GaussianBlur(S * 2))
    sh = Image.merge("RGBA", (Image.new("L", sh.size, 0),) * 3 + (sh.split()[3].point(lambda v: int(v * .45)),))
    pos = ((size - gs) // 2, int(size * 0.2))
    g.paste(sh, (pos[0], pos[1] + S * 3), sh)
    g.paste(layer, pos, layer)
    if half:
        g.putalpha(g.split()[3].point(lambda v: int(v * 0.8)))
    img.alpha_composite(g)
    if tier == "secret":   # شارة غموض + توهج
        glow = outer.filter(ImageFilter.GaussianBlur(S * 4))
        back = Image.new("RGBA", (size, size), (0, 0, 0, 0))
        back.paste(Image.new("RGBA", (size, size), (190, 130, 255, 120)), (0, 0), glow)
        back.alpha_composite(img)
        img = back
    if tier == "extreme":  # جناحين
        wings = Image.new("RGBA", (size, size), (0, 0, 0, 0))
        wd = ImageDraw.Draw(wings)
        for sx in (-1, 1):
            cx = size / 2
            wd.polygon([(cx + sx * size * .44, size * .38), (cx + sx * size * .5, size * .12), (cx + sx * size * .36, size * .26),
                        (cx + sx * size * .4, size * .5), (cx + sx * size * .46, size * .58)], fill=rim_a + (255,))
        wings.alpha_composite(img)
        img = wings
    if tier == "hard":     # نجمتين
        d = ImageDraw.Draw(img)
        for sx in (0.3, 0.7):
            cx, cy, rr = size * sx, size * 0.9, size * 0.05
            d.polygon([(cx + (rr if i % 2 == 0 else rr * .45) * math.sin(i * math.pi / 5), cy - (rr if i % 2 == 0 else rr * .45) * math.cos(i * math.pi / 5)) for i in range(10)], fill=(255, 235, 150, 255))
    return img.resize((SIZE, SIZE), Image.LANCZOS)


def main():
    os.makedirs(OUT, exist_ok=True)
    for a in ACHIEVEMENTS:
        make(a).save(os.path.join(OUT, f"{a['id']}.png"), optimize=True)
        if a["two_stage"]:
            make(a, half=True).save(os.path.join(OUT, f"{a['id']}_half.png"), optimize=True)
    # الشعار المجهول للمهام السرية المقفلة
    q = Image.new("RGBA", (SIZE, SIZE), (0, 0, 0, 0))
    m = shape_mask("secret", SIZE * S)
    big = Image.new("RGBA", (SIZE * S, SIZE * S), (0, 0, 0, 0))
    big.paste(Image.new("RGBA", big.size, (40, 34, 62, 255)), (0, 0), m)
    d = ImageDraw.Draw(big)
    d.text((SIZE * S / 2, SIZE * S / 2), "?", fill=(190, 150, 255, 255), anchor="mm",
           font=__import__("PIL.ImageFont", fromlist=["x"]).truetype(os.path.join(os.path.dirname(OUT), "..", "fonts", "DejaVuSans-Bold.ttf"), SIZE * S // 2))
    big.resize((SIZE, SIZE), Image.LANCZOS).save(os.path.join(OUT, "secret_locked.png"))
    print("done", len(os.listdir(OUT)))


if __name__ == "__main__":
    main()
