"""أدوات مشتركة: ملفات JSON، شبكة، اخفاء التوكنات."""
import json
import os
import urllib.error
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
UA = "Mozilla/5.0 (Linux; Android 13) AppleWebKit/537.36 Chrome/120 Mobile Safari/537.36"
SECRET_ENVS = ("TG_TOKEN", "RB_TOKEN", "AI_KEY", "IG_SESSION")


def path(name):
    return os.path.join(HERE, name)


def load_json(name, default):
    try:
        with open(path(name), encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return default


def save_json(name, obj):
    tmp = path(name) + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=2, sort_keys=True)
        f.write("\n")
    os.replace(tmp, path(name))


def mask(s):
    """يخفي اي توكن او مفتاح من النص قبل ما ينكتب بسجل او تقرير."""
    s = str(s)
    for k in SECRET_ENVS:
        v = os.environ.get(k, "").strip()
        if len(v) >= 6:
            s = s.replace(v, "***")
    return s


class Resp:
    def __init__(self, code, text, headers):
        self.code, self.text, self.headers = code, text, headers


def http(url, body=None, ctype="application/x-www-form-urlencoded", timeout=30, headers=None):
    h = {"User-Agent": UA}
    if headers:
        h.update(headers)
    if body is not None:
        h["Content-Type"] = ctype
    req = urllib.request.Request(url, data=body, headers=h)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return Resp(r.status, r.read(3_000_000).decode("utf-8", "replace"), r.headers)
    except urllib.error.HTTPError as e:
        return Resp(e.code, e.read(3_000_000).decode("utf-8", "replace"), e.headers)


def clean_channel(c):
    """يقبل: اسم، @اسم، رابط t.me/..."""
    import re
    c = re.sub(r"(?i)^https?://", "", str(c).strip())
    c = re.sub(r"(?i)^(www\.)?t\.me/(s/)?", "", c).replace("@", "")
    c = re.sub(r"[/?#].*$", "", c).strip()
    return c if re.fullmatch(r"[A-Za-z0-9_]{4,}", c) else ""
