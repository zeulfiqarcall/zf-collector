#!/usr/bin/env python3
"""ZF Server — فحص القنوات + الذكاء الاصطناعي + نشر تليجرام (نص) وروبيكا (فارسي) + طابور انستغرام.

المسار لكل منشور جديد:  جلب -> ذكاء اصطناعي (برومت واحد: تخطّي او تحرير وترجمة) -> تليجرام -> روبيكا -> طابور انستغرام.
نشر انستغرام ينفّذه instagram.py بخطوة منفصلة بالـworkflow (فاذا فشل او انحظر، تليجرام وروبيكا ما يتأثرون).
الاعدادات: config.json (يعدّلها التطبيق). التوكنات: GitHub Secrets. الحالة: state.json / status.json / log.json."""
import datetime
import hashlib
import os
import re
import sys
import time

import ai
import common
import feed
import igstate
import rubika
import tg
from alerts import Reporter

MAX_PER_CHANNEL = 10     # اقصى منشورات تنعالج من القناة بالتشغيل الواحد
KEEP_HASHES = 300
MAX_TRIES = 3            # بعدها نتخطى المنشور ونبلغك
BUDGET = 240             # ثواني: بعدها نوقف ونحفظ (الباقي بالتشغيل الجاي)
T0 = time.time()


class StopChannel(Exception):
    """منشور فشل: نوقف هالقناة (ما نتخطى المنشور) ونعيد بالتشغيل الجاي."""


class StopRun(Exception):
    """حد الطلبات من الذكاء الاصطناعي: نوقف كل الفحص ونكمل بالتشغيل الجاي."""


def norm_hash(s):
    return hashlib.sha1(re.sub(r"[^\w]+|_", "", s.lower()).encode()).hexdigest()[:12]


def over_budget():
    return time.time() - T0 > BUDGET


class Run:
    def __init__(self, cfg, state, rep):
        self.cfg, self.state, self.rep = cfg, state, rep
        self.tg = os.environ.get("TG_TOKEN", "").strip()
        self.rb = os.environ.get("RB_TOKEN", "").strip()
        self.ai_key = os.environ.get("AI_KEY", "").strip()
        self.sent = self.skipped = self.errors = 0
        self.cut = False

    # ------------------------------------------------------------ منشور واحد
    def fail(self, stage, exc, pk):
        """فشل: نبلّغ. بعد MAX_TRIES نتخطى المنشور، قبلها نوقف القناة ونعيد."""
        st = self.state
        n = st["fails"].get(pk, 0) + 1
        self.errors += 1
        self.rep.report(stage, exc, post=pk)
        if n >= MAX_TRIES:
            st["fails"].pop(pk, None)
            self.rep.report("تخطي منشور", msg="تخطيت المنشور بعد %d محاولات فاشلة (%s)" % (n, stage), post=pk, warn=True)
            self.skipped += 1
            return "skip"
        st["fails"][pk] = n
        raise StopChannel()

    def handle(self, ch, pid, text):
        pk = "%s/%d" % (ch.lower(), pid)
        st, cfg = self.state, self.cfg
        if not text:
            return "skip"
        try:
            v = ai.judge(cfg, self.ai_key, text)
        except ai.Throttled as e:
            self.rep.report("الذكاء الاصطناعي", e, post=pk, warn=True)
            raise StopRun()
        except Exception as e:
            return self.fail("الذكاء الاصطناعي", e, pk)
        st["fails"].pop(pk, None)

        if not v["publish"]:
            self.rep.add("skip", "تخطي", "%s | %s" % (v["reason"] or "-", text[:60].replace("\n", " ")), pk)
            self.skipped += 1
            return "skip"
        ar, fa = v["ar"], v["fa"]
        sent_hashes = st["sent"]
        if norm_hash(ar) in sent_hashes:
            self.rep.add("skip", "تخطي", "نفس الخبر انرسل قبل | " + ar[:60], pk)
            self.skipped += 1
            return "skip"

        try:
            tg.post(self.tg, str(cfg.get("tgChat", "")).strip(), ar, str(cfg.get("footer", "")))
        except Exception as e:
            return self.fail("نشر تليجرام", e, pk)
        sent_hashes.append(norm_hash(ar))
        del sent_hashes[:-KEEP_HASHES]
        self.sent += 1
        self.rep.add("sent", "نشر", ar[:80].replace("\n", " "), pk)

        self.to_rubika(pk, ar, fa)
        self.to_instagram(pk, ar, v["tags"])
        return "sent"

    # ------------------------------------------------------------ روبيكا (فارسي)
    def rb_ready(self):
        return bool(self.cfg.get("rubika", False) and self.rb and str(self.cfg.get("rbChat", "")).strip())

    def to_rubika(self, pk, ar, fa):
        cfg = self.cfg
        if not cfg.get("rubika", False):
            return
        if not self.rb_ready():
            self.rep.report("روبيكا", msg="عبّي RB_TOKEN في Secrets ومعرّف قناة روبيكا (rbChat) في الاعدادات", post=pk)
            return
        try:
            self._rb_send(fa, ar)
        except Exception as e:
            q = self.state["rb_pending"]
            q.append({"fa": fa, "ar": ar, "n": 0})
            del q[:-30]
            self.rep.report("نشر روبيكا", e, post=pk)

    def _rb_send(self, fa, ar):
        fa = fa or rubika.translate_fa(ar)
        rubika.send(self.rb, str(self.cfg.get("rbChat", "")).strip(), fa, str(self.cfg.get("rbFooter", "")))

    def retry_rubika(self):
        """يعيد ارسال رسائل روبيكا الفاشلة (اقصى 12 محاولة للرسالة)."""
        q = self.state["rb_pending"]
        if not self.cfg.get("rubika", False):
            del q[:]
            return 0
        if not self.rb_ready():
            return 0
        done = 0
        for item in list(q):
            try:
                self._rb_send(item.get("fa", ""), item.get("ar") or item.get("t", ""))
                q.remove(item)
                done += 1
            except Exception as e:
                item["n"] = item.get("n", 0) + 1
                if item["n"] >= 12:
                    q.remove(item)
                    self.rep.report("روبيكا", msg="تركت رسالة بعد 12 محاولة: " + str(e)[:150])
                break                # غالبا مشكلة عامة: نجرب بالتشغيل الجاي
        return done

    # ------------------------------------------------------------ انستغرام (طابور فقط)
    def to_instagram(self, pk, ar, tags):
        if igstate.mode(self.cfg, self.state) != "on":
            return
        if not os.environ.get("IG_SESSION", "").strip():
            self.rep.report("انستغرام", msg="IG_SESSION غير مضبوط في Secrets. النشر على انستغرام متوقف", post=pk)
            return
        caption = ar
        if tags:
            caption += "\n\n" + " ".join("#" + t for t in tags)
        q = igstate.fresh(self.state)
        q.append({"id": pk, "text": ar, "caption": caption[:2200], "ts": int(time.time()), "tries": 0})
        del q[:-igstate.QUEUE_MAX]

    # ------------------------------------------------------------ قناة
    def poll(self, ch, paused):
        posts = sorted(feed.fetch(ch))
        key = ch.lower()
        last_map = self.state["last"]
        max_id = max(i for i, _ in posts)
        last = last_map.get(key)
        if last is None or paused:          # اول مرة او ايقاف مؤقت: نبدأ من الجديد فقط
            last_map[key] = max_id
            return
        handled = 0
        for pid, text in posts:
            if pid <= last:
                continue
            if handled >= MAX_PER_CHANNEL:
                break
            if over_budget():
                self.cut = True
                break
            try:
                self.handle(ch, pid, text)
            except StopChannel:
                break
            last_map[key] = pid
            handled += 1
            common.save_json("state.json", self.state)


def main():
    cfg = common.load_json("config.json", {})
    state = common.load_json("state.json", {})
    for k, d in (("last", {}), ("sent", []), ("rb_pending", []), ("fails", {})):
        state.setdefault(k, d)
    for k in ("rbn_queue", "rbn_profile"):          # بقايا روبينو (انلغى)
        state.pop(k, None)
    tz_h = float(cfg.get("tzOffset", 3))
    tz = datetime.timezone(datetime.timedelta(hours=tz_h))
    rep = Reporter(state, cfg, tz_h)
    if igstate.apply_clear(cfg, state):
        rep.add("info", "انستغرام", "رجع انستغرام يشتغل (استئناف من التطبيق)")

    paused = bool(cfg.get("paused", False))
    channels = []
    for c in cfg.get("channels", []):
        c = common.clean_channel(c)
        if c and c.lower() not in [x.lower() for x in channels]:
            channels.append(c)
    keep = {c.lower() for c in channels}        # قناة انحذفت من الاعدادات: ننسى حالتها
    for k in list(state["last"]):
        if k not in keep:
            del state["last"][k]

    run = Run(cfg, state, rep)
    status, fatal = "", None
    try:
        if not run.tg or not str(cfg.get("tgChat", "")).strip():
            status = "عبّي TG_TOKEN في Secrets وقناتك في الاعدادات"
        elif not channels:
            status = "ما فيه قنوات مضافة"
        elif not run.ai_key and not paused:
            status = "عبّي AI_KEY في Secrets"
            rep.report("الاعدادات", msg="AI_KEY غير مضبوط في Secrets. ما أقدر أفحص المنشورات")
        else:
            retried = run.retry_rubika()
            for ch in channels:
                if over_budget():
                    run.cut = True
                    break
                try:
                    run.poll(ch, paused)
                except StopRun:
                    break
                except Exception as e:
                    run.errors += 1
                    rep.report("جلب القناة @" + ch, e)
                common.save_json("state.json", state)
            status = ("متوقف مؤقتا • " if paused else "") + "أُرسل %d • تخطّى %d" % (run.sent, run.skipped)
            if run.cut:
                status += " • انتهى الوقت وكمّل بالتشغيل الجاي"
            if retried:
                status += " • روبيكا أُعيد %d" % retried
            if run.errors:
                status += " • أخطاء %d (شوف الخاص)" % run.errors
    except Exception as e:
        fatal = e
        rep.report("السكربت (خطأ غير متوقع)", e)
        status = "خطأ غير متوقع"
    finally:
        igm = igstate.mode(cfg, state)
        status = datetime.datetime.now(tz).strftime("%H:%M") + " — " + status
        print(status)
        common.save_json("state.json", state)
        rep.save()
        old = common.load_json("status.json", {})
        ig = state.get("ig") or {}
        new = {"text": status, "ts": int(time.time()),
               "ig": {"mode": igm, "kind": ig.get("kind", ""), "reason": ig.get("reason", ""),
                      "at": ig.get("at", 0), "queue": len(state.get("ig_queue", []))}}
        # نكتب status.json فقط اذا صار شي، او مرّت ساعة (عشان ما نملأ الريبو بكوميتات)
        changed = run.sent or run.skipped or run.errors or old.get("ig", {}).get("mode") != igm \
            or old.get("ig", {}).get("at") != ig.get("at", 0) or old.get("ig", {}).get("queue") != new["ig"]["queue"]
        if changed or time.time() - float(old.get("ts", 0)) > 3600:
            common.save_json("status.json", new)
    if fatal:
        sys.exit(1)


if __name__ == "__main__":
    main()
