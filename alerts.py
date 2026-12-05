"""تقارير الاخطاء: كل خطأ بالمشروع يوصلك على الخاص من بوت تليجرام + يتسجل بـ log.json.

التقرير فيه: المرحلة، الملف والسطر، رسالة الخطأ، المنشور، الوقت. نفس الخطأ المتكرر يُرسل اول مرة فقط،
وبعدها (بعد ساعة) ملخص «تكرر N مرة» حتى ما تنغرق بالرسائل. التحذيرات المهمة (warn) تُرسل دايماً مميزة."""
import datetime
import os
import time
import traceback

import common
import tg

REPEAT_WINDOW = 3600     # ثواني: ما نعيد نفس الخطأ قبلها
LOG_KEEP = 300


def _where(exc):
    """الملف:السطر داخل مشروعنا (آخر اطار في الكود حقنا)."""
    if exc is None:
        return ""
    try:
        frames = [f for f in traceback.extract_tb(exc.__traceback__) if common.HERE in f.filename]
        f = frames[-1] if frames else traceback.extract_tb(exc.__traceback__)[-1]
        return "%s:%d (%s)" % (os.path.basename(f.filename), f.lineno, f.name)
    except Exception:
        return ""


class Reporter:
    def __init__(self, state, cfg, tz_hours=3.0):
        self.state = state
        self.log = common.load_json("log.json", [])
        self.token = os.environ.get("TG_TOKEN", "").strip()
        self.chat = (os.environ.get("ALERT_CHAT", "").strip() or str(cfg.get("alertChat", "")).strip())
        self.tz = datetime.timezone(datetime.timedelta(hours=tz_hours))
        self.dirty = False

    def _hm(self):
        return datetime.datetime.now(self.tz).strftime("%H:%M")

    def add(self, lvl, stage, msg, post="", where=""):
        """سطر بالسجل فقط (نُشر / تخطّى / خطأ)."""
        self.log.append({"ts": int(time.time()), "lvl": lvl, "stage": stage, "msg": common.mask(msg)[:300],
                         "post": post, "where": where})
        del self.log[:-LOG_KEEP]
        self.dirty = True

    def report(self, stage, exc=None, msg=None, post="", warn=False):
        """خطأ: يتسجل + يرسل للخاص (مع منع التكرار)."""
        text = common.mask(msg if msg is not None else (str(exc) or exc.__class__.__name__))
        where = _where(exc)
        self.add("warn" if warn else "error", stage, text, post, where)
        if not self.chat or not self.token:
            return
        alerts = self.state.setdefault("alerts", {})
        sig = "%s|%s" % (stage, text[:80])
        rec = alerts.get(sig, {"ts": 0, "n": 0})
        now = time.time()
        if not warn and rec["ts"] and now - rec["ts"] < REPEAT_WINDOW:
            rec["n"] += 1
            alerts[sig] = rec
            return
        lines = [("⚠️ تحذير — " if warn else "🔴 خطأ — ") + stage]
        if where:
            lines.append("الملف: " + where)
        lines.append("التفاصيل: " + text[:900])
        if post:
            lines.append("المنشور: " + post)
        if rec["n"]:
            lines.append("(تكرر %d مرة منذ آخر تقرير)" % rec["n"])
        lines.append("الوقت: " + self._hm())
        tg.dm(self.token, self.chat, "\n".join(lines))
        alerts[sig] = {"ts": now, "n": 0}
        for k in [k for k, v in alerts.items() if now - v["ts"] > 86400]:    # تنظيف القديم
            del alerts[k]

    def save(self):
        if self.dirty:
            common.save_json("log.json", self.log)
            self.dirty = False
