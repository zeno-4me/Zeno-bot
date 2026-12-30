"""سبب الحذف اللي ينفذه البوت نفسه (أمر إداري / حماية) عشان يظهر في السجلات."""
import time

_notes = {}


def mark(key: int, text: str, ttl: int = 60):
    """key = ID الرسالة أو ID الروم."""
    now = time.time()
    if len(_notes) > 1000:
        for k in [k for k, v in _notes.items() if v[1] < now]:
            del _notes[k]
    _notes[key] = (text, now + ttl)


def lookup(message_id: int, channel_id: int):
    for key in (message_id, channel_id):
        hit = _notes.get(key)
        if hit and hit[1] >= time.time():
            return hit[0]
    return None
