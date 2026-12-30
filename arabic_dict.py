"""التحقق من الكلمات العربية بمعجم Ayaspell (Hunspell) عبر spylls.
الملفات: data/ar.dic و data/ar.aff (تنزل تلقائياً أول مرة، أو بـ tools/fetch_arabic_dict.py)."""
import asyncio
import os
import urllib.request

DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data")
BASE = "https://raw.githubusercontent.com/wooorm/dictionaries/main/dictionaries/ar/index"
_STRIP = {ord(c): None for c in "\u064B\u064C\u064D\u064E\u064F\u0650\u0651\u0652\u0670\u0640"}
_dict = None
_lock = asyncio.Lock()


def download():
    os.makedirs(DIR, exist_ok=True)
    for ext in ("aff", "dic"):
        path = os.path.join(DIR, f"ar.{ext}")
        if not os.path.exists(path):
            with urllib.request.urlopen(f"{BASE}.{ext}", timeout=60) as r:
                data = r.read()
            with open(path + ".part", "wb") as f:
                f.write(data)
            os.replace(path + ".part", path)


def _load():
    from spylls.hunspell import Dictionary
    download()
    return Dictionary.from_files(os.path.join(DIR, "ar"))


async def ensure() -> bool:
    global _dict
    async with _lock:
        if _dict is None:
            try:
                _dict = await asyncio.to_thread(_load)
            except Exception as e:
                print(f"⚠️ تعذر تحميل المعجم العربي: {e!r}")
                return False
    return True


def clean(word: str) -> str:
    return (word or "").strip().translate(_STRIP)


async def is_word(word: str) -> bool:
    if not await ensure():
        return False
    w = clean(word)
    if len(w) < 2 or not all("\u0621" <= c <= "\u064A" for c in w):
        return False
    return await asyncio.to_thread(_dict.lookup, w)
