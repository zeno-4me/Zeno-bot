"""أدوات مشتركة: المدد الزمنية، فلتر الكلمات، وفحص الروابط."""
import re
from urllib.parse import urlparse

# ───────────── المدد ─────────────
_UNITS = {
    1: ("s", "sec", "ث", "ثانية", "ثواني", "ثانيه"),
    60: ("m", "min", "د", "دقيقة", "دقايق", "دقائق", "دقيقه"),
    3600: ("h", "hr", "س", "ساعة", "ساعات", "ساعه"),
    86400: ("d", "ي", "يوم", "ايام", "أيام"),
    604800: ("w", "اسبوع", "أسبوع", "اسابيع", "أسابيع"),
    2592000: ("mo", "ش", "شهر", "اشهر", "أشهر", "شهور"),
    31536000: ("y", "سنة", "سنه", "سنين", "سنوات"),
}
_UNIT = {name: sec for sec, names in _UNITS.items() for name in names}
MAX_DURATION = 5 * 31536000
DURATION_HELP = "أمثلة: `30s` `10m` `5h` `2d` `1w` `3mo` `1y` أو `1d12h` (رقم لحاله = دقايق)"


def parse_duration(text: str):
    """يرجع المدة بالثواني، أو None لو الصيغة غلط."""
    t = (text or "").strip().lower().replace(" ", "")
    if t.isdecimal():
        total = int(t) * 60
    else:
        parts = re.findall(r"(\d+)([^\d]+)", t)
        if not parts or "".join(n + u for n, u in parts) != t or any(u not in _UNIT for _, u in parts):
            return None
        total = sum(int(n) * _UNIT[u] for n, u in parts)
    return total if 0 < total <= MAX_DURATION else None


def format_duration(seconds: int) -> str:
    out = []
    for size, name in ((31536000, "سنة"), (2592000, "شهر"), (86400, "يوم"), (3600, "ساعة"), (60, "دقيقة"), (1, "ثانية")):
        n, seconds = divmod(int(seconds), size)
        if n:
            out.append(f"{n} {name}")
    return " و ".join(out) or "0 ثانية"


# ───────────── فلتر الكلمات ─────────────
DEFAULT_BADWORDS = [
    "قحبة", "قحاب", "شرموطة", "شرموط", "عاهرة", "منيوك", "منيوكة", "متناك", "متناكة", "انيك", "أنيكك", "نيك",
    "كس امك", "كسمك", "كس اختك", "زبي", "زب", "طيز", "ديوث", "لوطي", "خول", "مخنث", "سكس",
    "ابن القحبة", "ولد القحبة", "ابن الشرموطة", "ابن الكلب", "ولد الكلب", "ابن الحرام", "ولد الحرام",
    "يا كلب", "يا حمار", "يا حيوان", "يا زق", "يلعن امك", "يلعن ابوك", "يلعن اهلك",
    "fuck", "fucking", "motherfucker", "bitch", "slut", "whore", "asshole", "dick", "pussy", "porn",
]
_DIACRITICS = re.compile(r"[\u0610-\u061a\u064b-\u065f\u0670\u0640\u200b-\u200f]")


def normalize(text: str) -> str:
    t = _DIACRITICS.sub("", (text or "").lower())
    t = t.translate(str.maketrans("أإآىة", "ااايه"))
    t = re.sub(r"(.)\1{2,}", r"\1", t)          # تمطيط: كلللب -> كلب
    return " ".join(re.findall(r"[^\W_]+", t))


def find_badword(content: str, words) -> bool:
    """مطابقة كلمة كاملة (مو جزء من كلمة)، مع السوابق الشائعة (و / يا / ال)."""
    text = normalize(content)
    if not text:
        return False
    for w in words:
        n = normalize(w)
        if n and re.search(rf"(?<!\S)(?:و)?(?:يا)?(?:ال)?{re.escape(n)}(?!\S)", text):
            return True
    return False


# ───────────── الروابط ─────────────
SOCIAL_DOMAINS = (
    "youtube.com", "youtu.be", "tiktok.com", "instagram.com", "snapchat.com", "twitter.com", "x.com",
    "facebook.com", "fb.watch", "reddit.com", "twitch.tv", "kick.com", "threads.net", "threads.com",
    "pinterest.com", "pin.it",
    # صور GIF من منتقي ديسكورد ومرفقاته
    "tenor.com", "giphy.com", "cdn.discordapp.com", "media.discordapp.net",
)
_URL = re.compile(r"(?:https?://|www\.)[^\s<>()\[\]|]+", re.I)


def has_non_social_link(content: str) -> bool:
    for url in _URL.findall(content or ""):
        try:
            host = urlparse(url if "://" in url else "http://" + url).hostname or ""
        except ValueError:
            return True
        host = host.rstrip(".")
        if not any(host == d or host.endswith("." + d) for d in SOCIAL_DOMAINS):
            return True
    return False
