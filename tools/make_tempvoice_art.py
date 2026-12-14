"""يرسم أيقونات وصورة واجهة الرومات المؤقتة (تصميم خاص بالبوت). شغله من مجلد المشروع."""
import glob
from PIL import Image, ImageDraw, ImageFont

S = 4          # نرسم بأربع أضعاف ثم نصغر للنعومة
W = "white"
COLORS = ["#0f9d8a", "#5b5bd6", "#c2577a"]   # لون لكل صف
ITEMS = [("rename", "تغيير اسم"), ("limit", "عدد الأعضاء"), ("privacy", "الخصوصية"), ("waiting", "غرفة الانتظار"), ("chat", "دردشة"),
         ("trust", "الثقة"), ("untrust", "عدم الثقة"), ("invite", "دعوة"), ("kick", "طرد"), ("region", "المنطقة"),
         ("block", "حظر"), ("unblock", "رفع الحظر"), ("claim", "أخذ الملكية"), ("transfer", "نقل الملكية"), ("delete", "حذف")]


def icon(key, color):
    im = Image.new("RGBA", (128 * S, 128 * S), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    p = lambda *v: [x * S for x in v]
    rr = lambda box, r, **k: d.rounded_rectangle(p(*box), r * S, **k)
    ln = lambda *v, w=10, c=W: d.line(p(*v), fill=c, width=w * S, joint="curve")
    el = lambda box, **k: d.ellipse(p(*box), **k)
    poly = lambda *v, c=W: d.polygon(p(*v), fill=c)
    rr((2, 2, 126, 126), 30, fill=color)

    def person(x=0):
        el((44 + x, 26, 76 + x, 58), fill=W)
        d.pieslice(p(32 + x, 66, 88 + x, 122), 180, 360, fill=W)

    def badge(kind):
        el((70, 68, 112, 110), fill=W)
        if kind == "plus":
            ln(91, 77, 91, 101, w=8, c=color); ln(79, 89, 103, 89, w=8, c=color)
        elif kind == "minus":
            ln(79, 89, 103, 89, w=8, c=color)
        elif kind == "x":
            ln(82, 80, 100, 98, w=8, c=color); ln(100, 80, 82, 98, w=8, c=color)
        else:
            ln(80, 90, 88, 98, 102, 81, w=8, c=color)

    def crown(y=0):
        poly(28, 88 + y, 22, 40 + y, 47, 60 + y, 64, 30 + y, 81, 60 + y, 106, 40 + y, 100, 88 + y)
        rr((28, 94 + y, 100, 106 + y), 5, fill=W)

    def phone():
        d.arc(p(30, 18, 118, 106), 100, 170, fill=W, width=16 * S)
        rr((34, 36, 58, 56), 8, fill=W); rr((70, 80, 92, 102), 8, fill=W)

    if key == "rename":
        poly(34, 78, 80, 32, 98, 50, 52, 96); poly(30, 84, 46, 100, 26, 104); ln(64, 104, 102, 104, w=8)
    elif key == "limit":
        for x in (-22, 22):
            el((50 + x, 34, 78 + x, 62), fill=W); d.pieslice(p(40 + x, 68, 88 + x, 116), 180, 360, fill=W)
    elif key == "privacy":
        d.arc(p(42, 24, 86, 74), 180, 360, fill=W, width=10 * S); ln(47, 48, 47, 64); ln(81, 48, 81, 64)
        rr((32, 60, 96, 104), 10, fill=W); el((57, 73, 71, 87), fill=color)
    elif key == "waiting":
        ln(40, 28, 88, 28); ln(40, 100, 88, 100)
        poly(44, 32, 84, 32, 64, 64); poly(64, 64, 84, 96, 44, 96)
    elif key == "chat":
        rr((24, 30, 104, 86), 18, fill=W); poly(40, 80, 36, 106, 66, 84)
        for x in (46, 64, 82):
            el((x - 6, 52, x + 6, 64), fill=color)
    elif key in ("trust", "untrust", "block", "unblock"):
        person(-14); badge({"trust": "plus", "untrust": "minus", "block": "x", "unblock": "check"}[key])
    elif key == "invite":
        phone(); ln(88, 26, 88, 58, w=9); ln(72, 42, 104, 42, w=9)
    elif key == "kick":
        rr((28, 24, 70, 104), 6, outline=W, width=9 * S); ln(56, 64, 104, 64); ln(88, 46, 106, 64, 88, 82)
    elif key == "region":
        el((24, 24, 104, 104), outline=W, width=8 * S); el((46, 24, 82, 104), outline=W, width=7 * S)
        ln(26, 64, 102, 64, w=7)
    elif key == "claim":
        crown()
    elif key == "transfer":
        ln(28, 46, 96, 46); ln(80, 30, 98, 46, 80, 62); ln(100, 84, 32, 84); ln(48, 68, 30, 84, 48, 100)
    elif key == "delete":
        rr((28, 34, 100, 46), 5, fill=W); rr((50, 22, 78, 36), 5, outline=W, width=7 * S)
        poly(36, 52, 92, 52, 86, 106, 42, 106)
        for x in (52, 64, 76):
            ln(x, 63, x, 94, w=6, c=color)
    return im.resize((128, 128), Image.LANCZOS)


def main():
    fonts = glob.glob("/usr/share/fonts/**/DejaVuSans-Bold.ttf", recursive=True)
    font = ImageFont.truetype(fonts[0], 30)
    banner = Image.new("RGBA", (1200, 408), "#17181c")
    d = ImageDraw.Draw(banner)
    for n, (key, label) in enumerate(ITEMS):
        row, col = divmod(n, 5)
        art = icon(key, COLORS[row])
        art.save(f"assets/tempvoice/{key}.png")
        x, y = 16 + col * 237, 16 + row * 130   # نفس ترتيب الأزرار (من اليسار)
        d.rounded_rectangle((x, y, x + 221, y + 116), 18, fill="#25272e")
        small = art.resize((54, 54), Image.LANCZOS)
        banner.paste(small, (x + 83, y + 10), small)
        d.text((x + 110, y + 92), label, font=font, fill=W, anchor="mm", direction="rtl")
    banner.convert("RGB").save("assets/tempvoice/panel.png")


if __name__ == "__main__":
    main()
