"""حالة انستغرام: طابور النشر، والايقاف (حظر / تحذير / انتهاء الجلسة) والاستئناف من التطبيق.

التطبيق يتحكم عبر config.json فقط (ما يلمس state.json حتى ما يصير تعارض مع الـworkflow):
  "instagram": true/false   مفتاح التشغيل
  "igClear": 1796460000     وقت (ثواني يونكس): اذا اكبر من وقت الايقاف، يرجع انستغرام يشتغل."""
import time

MAX_AGE = 12 * 3600      # خبر اقدم من 12 ساعة ما ننشره (ما عاد خبر)
MAX_TRIES = 3
QUEUE_MAX = 30


def apply_clear(cfg, state):
    """اذا المستخدم ضغط «استئناف» بالتطبيق (igClear احدث من الايقاف) نفك الايقاف. يرجع True اذا انفك."""
    ig = state.get("ig") or {}
    try:
        clear = float(cfg.get("igClear", 0) or 0)
    except (TypeError, ValueError):
        clear = 0.0
    if ig.get("blocked") and clear > float(ig.get("at", 0)):
        state["ig"] = {}
        return True
    return False


def mode(cfg, state):
    """'off' (مطفي من التطبيق) | 'blocked' (موقوف بسبب تحذير) | 'on'."""
    if not cfg.get("instagram", True):
        return "off"
    if (state.get("ig") or {}).get("blocked"):
        return "blocked"
    return "on"


def block(state, kind, reason):
    state["ig"] = {"blocked": True, "kind": kind, "reason": reason[:300], "at": int(time.time())}


def fresh(state):
    """الطابور بعد حذف القديم والمحاولات المنتهية."""
    now = time.time()
    q = state.setdefault("ig_queue", [])
    q[:] = [i for i in q if now - i.get("ts", 0) < MAX_AGE and i.get("tries", 0) < MAX_TRIES]
    return q
