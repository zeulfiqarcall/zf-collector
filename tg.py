"""تليجرام: نشر نص الخبر بالقناة (نص فقط) + رسائل خاصة (تنبيهات)."""
import json
import time
import urllib.parse

from common import http, mask

GAP = 3.0           # ثواني بين رسالتين (حتى ما يحظرنا تليجرام)
_last = [0.0]


class ParseFail(Exception):
    pass


def _esc(s):
    return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def is_long(s):
    return len(s) > 500 or s.count("\n") >= 8


def _call(token, chat, text, html):
    data = {"chat_id": chat, "text": text, "disable_web_page_preview": "true"}
    if html:
        data["parse_mode"] = "HTML"
    r = http("https://api.telegram.org/bot" + token + "/sendMessage", urllib.parse.urlencode(data).encode())
    try:
        j = json.loads(r.text)
    except ValueError:
        raise Exception("تلغرام: رد غير مفهوم (%d)" % r.code)
    if not j.get("ok"):
        d = str(j.get("description", r.text))
        if html and "parse" in d.lower():
            raise ParseFail(d)
        raise Exception("تلغرام: " + mask(d))


def post(token, chat, text, footer=""):
    """ينشر نص الخبر بالقناة: الطويل داخل اقتباس قابل للطي، والفوتر باقتباس."""
    body = text[:3800] + "…" if len(text) > 3800 else text
    foot = (footer or "").strip()
    if is_long(body):
        h = "<blockquote expandable>" + _esc(body) + "</blockquote>" + ("\n\n" + _esc(foot) if foot else "")
    else:
        h = _esc(body) + ("\n<blockquote>" + _esc(foot) + "</blockquote>" if foot else "")
    plain = body + "\n\n" + foot if foot else body
    gap = GAP - (time.time() - _last[0])
    if gap > 0:
        time.sleep(gap)
    try:
        _call(token, chat, h, True)
    except ParseFail:
        _call(token, chat, plain, False)
    _last[0] = time.time()


def dm(token, chat, text):
    """رسالة خاصة نص عادي (للتنبيهات). ما ترمي استثناء: ترجع True/False."""
    try:
        _call(token, chat, text[:3900], False)
        return True
    except Exception:
        return False
