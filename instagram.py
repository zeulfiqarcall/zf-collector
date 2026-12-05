#!/usr/bin/env python3
"""نشر طابور انستغرام بمتصفح كروم (نسخة الجوال) وبجلسة محفوظة: ما فيه تسجيل دخول متكرر.

  python3 instagram.py            ينشر اللي بالطابور (state.json -> ig_queue)
  python3 instagram.py --pending  يكتب has=true/false لـ GITHUB_OUTPUT (هل فيه شي ينتظر؟)

اذا ظهر تحذير او تقييد او انتهت الجلسة: يوقف انستغرام فوراً (state.ig.blocked) ويبلّغك على الخاص،
وتليجرام وروبيكا يكملون. ما يرجع ينشر على انستغرام لين تستأنف من التطبيق (igClear).
الجلسة: Secret باسم IG_SESSION (كوكيز انستغرام). الاصل نسخة من جلسة جوالك."""
import json
import os
import random
import re
import sys
import tempfile
import time

import common
import igstate
from alerts import Reporter

BUDGET = 420          # ثواني: بعدها نوقف ونكمل بالتشغيل الجاي
PER_RUN = 3           # اقصى منشورات انستغرام بالتشغيل الواحد
T0 = time.time()

NEXT_RX = r"^(Next|التالي)$"
SHARE_RX = r"^(Share|مشاركة)$"
NOTNOW_RX = r"^(Not now|Not Now|ليس الآن|ليس الان)$"
SELECT_RX = r"^(Select from computer|Select From Computer|Select from device|اختيار من الكمبيوتر|تحديد من الكمبيوتر|اختيار من الجهاز|تحديد من الجهاز)$"
POST_ITEM_RX = r"^(Post|منشور)$"
DONE_RX = re.compile(r"(Your post has been shared|Post shared|تمت مشاركة منشورك|تم نشر|تمت المشاركة)", re.I)
BLOCKED_RX = re.compile(
    r"(Action Blocked|Try Again Later|We restrict certain activity|suspicious activity|unusual activity|"
    r"Confirm it.?s you|Help us confirm|account (has been|was) (disabled|suspended)|temporarily (blocked|locked)|"
    r"We suspended your account|الإجراء محظور|تم حظر|حاول مرة أخرى لاحق|نقيّد بعض الأنشطة|نشاط غير معتاد|"
    r"ساعدنا في تأكيد|تم تعطيل حسابك|تم تعليق حسابك|تأكيد هويتك|أكّد أنّه أنت|أكد أنه أنت)", re.I)
BLOCKED_URL_RX = re.compile(r"/(challenge|checkpoint|suspended|disabled)(/|\?|$)|accounts/(suspended|disabled)")
CAPTION_SEL = "textarea, div[role='textbox'], [contenteditable='true']"
UNSURE = "unsure"
HOME = "https://www.instagram.com/"      # يتغير بالاختبار فقط


class IGBlocked(Exception):
    def __init__(self, kind, reason):
        Exception.__init__(self, reason)
        self.kind, self.reason = kind, reason


# ------------------------------------------------------------ الجلسة
def load_session(raw):
    """يقبل: storage_state JSON، او قائمة كوكيز JSON، او نص كوكيز مفصول بـ ; (من جوالك)."""
    raw = (raw or "").strip()
    if not raw:
        raise Exception("IG_SESSION فاضي")
    if raw[0] in "{[":
        d = json.loads(raw)
        if isinstance(d, list):
            d = {"cookies": d, "origins": []}
        if not d.get("cookies"):
            raise Exception("IG_SESSION بدون كوكيز")
        return d
    cookies = []
    for part in raw.split(";"):
        if "=" not in part:
            continue
        n, v = part.strip().split("=", 1)
        if n:
            cookies.append({"name": n, "value": v, "domain": ".instagram.com", "path": "/", "secure": True,
                            "httpOnly": n in ("sessionid", "ds_user_id"), "sameSite": "Lax"})
    if not any(c["name"] == "sessionid" for c in cookies):
        raise Exception("الكوكيز ما فيها sessionid. سجّل دخول وانسخ الجلسة من جديد")
    return {"cookies": cookies, "origins": []}


# ------------------------------------------------------------ مساعدات الصفحة
def pause(a, b):
    time.sleep(random.uniform(a, b))


def body_text(page):
    try:
        return page.inner_text("body", timeout=5000)
    except Exception:
        return ""


def check(page):
    """يرمي IGBlocked اذا الصفحة تطلب دخول او تحقق او فيها تحذير/تقييد."""
    url = page.url
    if "/accounts/login" in url:
        raise IGBlocked("expired", "انتهت جلسة انستغرام (طلب تسجيل دخول)")
    if BLOCKED_URL_RX.search(url):
        raise IGBlocked("restricted", "انستغرام حوّل لصفحة تحقق/تقييد: " + url[:120])
    m = BLOCKED_RX.search(body_text(page))
    if m:
        raise IGBlocked("restricted", "ظهر تحذير من انستغرام: «%s»" % m.group(0))


FIND_JS = """(rx) => {
  const re = new RegExp(rx, 'i');
  let best = null;
  for (const e of document.querySelectorAll("button,[role=button],a,div[tabindex],span")) {
    const r = e.getBoundingClientRect();
    if (r.width <= 1 || r.height <= 1 || r.bottom <= 0 || r.top >= innerHeight) continue;
    const t = (e.innerText || e.getAttribute('aria-label') || '').replace(/\\s+/g, ' ').trim();
    if (!t || t.length > 40 || !re.test(t)) continue;
    const a = r.width * r.height;
    if (!best || a < best.a) best = {x: r.left + r.width / 2, y: r.top + r.height / 2, a: a};
  }
  return best ? [best.x, best.y] : null;
}"""

CREATE_JS = """() => {
  const re = /^(New post|Create|منشور جديد|إنشاء)$/i;
  for (const s of document.querySelectorAll('svg[aria-label]')) {
    if (!re.test(s.getAttribute('aria-label'))) continue;
    const t = s.closest('a,button,[role=button]') || s;
    const r = t.getBoundingClientRect();
    if (r.width > 1 && r.height > 1 && r.bottom > 0 && r.top < innerHeight) return [r.left + r.width / 2, r.top + r.height / 2];
  }
  const a = document.querySelector('a[href*="/create"]');
  if (a) { const r = a.getBoundingClientRect(); if (r.width > 1) return [r.left + r.width / 2, r.top + r.height / 2]; }
  return null;
}"""


def find(page, rx):
    return page.evaluate(FIND_JS, rx)


def tap(page, pos):
    page.touchscreen.tap(pos[0] + random.uniform(-2, 2), pos[1] + random.uniform(-2, 2))


def dismiss(page):
    """يغلق نوافذ «ليس الآن» (الاشعارات، حفظ الدخول...)."""
    for _ in range(3):
        pos = find(page, NOTNOW_RX)
        if not pos:
            return
        tap(page, pos)
        pause(1, 2)


def caption_box(page):
    loc = page.locator(CAPTION_SEL)
    for i in range(loc.count()):
        el = loc.nth(i)
        try:
            if el.is_visible():
                return el
        except Exception:
            pass
    return None


def open_chooser(page):
    """يضغط «+» وينتظر نافذة اختيار الصورة. يرجع كائن file chooser."""
    from playwright.sync_api import TimeoutError as PWTimeout
    pos = page.evaluate(CREATE_JS)
    if not pos:
        raise Exception("ما لقيت زر «منشور جديد» (ممكن تغيّر شكل انستغرام)")
    try:
        with page.expect_file_chooser(timeout=12000) as info:
            tap(page, pos)
        return info.value
    except PWTimeout:
        pass
    pause(1, 2)
    for rx in (SELECT_RX, POST_ITEM_RX):            # قائمة وسيطة: «منشور» ثم «اختيار من الجهاز»
        p2 = find(page, rx)
        if not p2:
            continue
        try:
            with page.expect_file_chooser(timeout=12000) as info:
                tap(page, p2)
            return info.value
        except PWTimeout:
            pause(1, 2)
    raise Exception("ما انفتحت نافذة اختيار الصورة")


def post_one(page, img, caption):
    """ينشر صورة وكابشن. يرجع 'ok' او 'unsure'. يرمي IGBlocked او Exception."""
    page.goto(HOME, wait_until="domcontentloaded", timeout=45000)
    pause(4, 7)
    check(page)
    dismiss(page)
    fc = open_chooser(page)
    fc.set_files(img)
    pause(3, 5)
    check(page)
    for _ in range(4):                               # قص -> فلاتر -> كابشن
        if caption_box(page):
            break
        pos = find(page, NEXT_RX)
        if not pos:
            pause(1.5, 2.5)
            continue
        tap(page, pos)
        pause(2, 4)
    box = caption_box(page)
    if not box:
        raise Exception("ما ظهر مربع الكابشن")
    box.click()
    pause(0.5, 1.2)
    try:
        box.fill(caption)
    except Exception:
        page.keyboard.insert_text(caption)
    pause(1.5, 3)
    pos = find(page, SHARE_RX)
    if not pos:
        raise Exception("ما لقيت زر المشاركة")
    tap(page, pos)
    end = time.time() + 90
    while time.time() < end:
        pause(2.5, 3.5)
        check(page)
        if DONE_RX.search(body_text(page)):
            return "ok"
    if caption_box(page):
        raise Exception("ما تأكد النشر وكابشن لسه ظاهر")
    return UNSURE


def dump(page, tag):
    """لقطة شاشة + نص الصفحة لمجلد ig_debug (يرفعه الـworkflow كـartifact عند الفشل) عشان نعرف وين وقف."""
    try:
        d = common.path("ig_debug")
        os.makedirs(d, exist_ok=True)
        stamp = "%s_%d" % (tag, int(time.time()))
        page.screenshot(path=os.path.join(d, stamp + ".png"))
        with open(os.path.join(d, stamp + ".txt"), "w", encoding="utf-8") as f:
            f.write(page.url + "\n\n" + body_text(page)[:4000])
    except Exception:
        pass


# ------------------------------------------------------------ الحلقة
def pending(cfg, state):
    return igstate.mode(cfg, state) == "on" and bool(igstate.fresh(state)) \
        and bool(os.environ.get("IG_SESSION", "").strip())


def run():
    import render
    from playwright.sync_api import sync_playwright
    cfg = common.load_json("config.json", {})
    state = common.load_json("state.json", {})
    rep = Reporter(state, cfg, float(cfg.get("tzOffset", 3)))
    igstate.apply_clear(cfg, state)
    if not pending(cfg, state):
        return
    q = igstate.fresh(state)
    try:
        session = load_session(os.environ.get("IG_SESSION", ""))
    except Exception as e:
        igstate.block(state, "expired", str(e))
        rep.report("انستغرام", msg="جلسة انستغرام غير صالحة: %s. انستغرام موقوف" % e, warn=True)
        common.save_json("state.json", state)
        rep.save()
        return
    tmp = tempfile.mkdtemp()
    posted = 0
    with sync_playwright() as pw:
        browser = pw.chromium.launch(headless=True, args=["--disable-blink-features=AutomationControlled"])
        ctx = browser.new_context(**pw.devices["Pixel 7"], storage_state=session,
                                  locale=str(cfg.get("igLocale", "ar-IQ")),
                                  timezone_id=str(cfg.get("igTz", "Asia/Baghdad")))
        page = ctx.new_page()
        for item in list(q):
            if time.time() - T0 > BUDGET or posted >= PER_RUN:
                break
            img = os.path.join(tmp, "post.png")
            try:
                render.render(browser, item["text"], img)
                res = post_one(page, img, item["caption"])
            except IGBlocked as b:
                dump(page, "blocked")
                igstate.block(state, b.kind, b.reason)
                what = "انتهت جلسة انستغرام. حدّث IG_SESSION ثم استأنف من التطبيق" if b.kind == "expired" \
                    else "انستغرام وقّف النشر عندك. افتح التطبيق: استئناف أو إيقاف"
                rep.report("انستغرام موقوف", msg="%s\nالسبب: %s\nتليجرام وروبيكا شغّالين." % (what, b.reason),
                           post=item["id"], warn=True)
                break
            except Exception as e:
                dump(page, "fail")
                item["tries"] = item.get("tries", 0) + 1
                rep.report("نشر انستغرام", e, post=item["id"])
                if item["tries"] >= igstate.MAX_TRIES:
                    rep.report("تخطي منشور انستغرام", msg="تخطيت المنشور بعد %d محاولات" % item["tries"],
                               post=item["id"], warn=True)
                break                                  # ما نكمل بعد فشل: نعيد بالتشغيل الجاي
            else:
                q.remove(item)
                posted += 1
                rep.add("warn" if res == UNSURE else "sent", "انستغرام",
                        ("نُشر (غير متأكد من التأكيد) | " if res == UNSURE else "نُشر | ") + item["text"][:60].replace("\n", " "),
                        item["id"])
                common.save_json("state.json", state)
                pause(20, 45)
        ctx.close()
        browser.close()
    common.save_json("state.json", state)
    rep.save()


if __name__ == "__main__":
    if "--pending" in sys.argv:
        has = pending(common.load_json("config.json", {}), common.load_json("state.json", {}))
        out = os.environ.get("GITHUB_OUTPUT")
        line = "has=%s\n" % ("true" if has else "false")
        if out:
            with open(out, "a") as f:
                f.write(line)
        print(line.strip())
    else:
        run()
