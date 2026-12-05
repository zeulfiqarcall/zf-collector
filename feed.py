"""جلب منشورات القنوات العامة من صفحة المعاينة t.me/s/القناة (بدون تليجرام)."""
import html
import re

from common import http

POST_ID = re.compile(r'data-post="[^"/]+/(\d+)"')
TEXT_OPEN = re.compile(r'<div class="tgme_widget_message_text js-message_text(?: [^"]*)?"[^>]*>')


def _extract_text(block):
    m = TEXT_OPEN.search(block)
    if not m:
        return ""
    i, depth = m.end(), 1
    for t in re.finditer(r"<div\b|</div>", block[i:]):
        depth += -1 if t.group() == "</div>" else 1
        if depth == 0:
            return block[i:i + t.start()]
    return block[i:]


def _to_text(h):
    h = re.sub(r"<br\s*/?>", "\n", h, flags=re.I)
    h = re.sub(r"<[^>]+>", "", h)
    return html.unescape(h)


def fetch(channel):
    """[(id, نص)] بالترتيب الزمني (الاقدم اول). يرمي استثناء اذا القناة غير عامة."""
    r = http("https://t.me/s/" + channel)
    if r.code != 200:
        raise Exception("تلغرام رجّع %d للقناة" % r.code)
    page = r.text
    starts, ids = [], []
    for m in POST_ID.finditer(page):
        i = int(m.group(1))
        if ids and ids[-1] == i:
            continue
        starts.append(m.start())
        ids.append(i)
    if not ids:
        raise Exception("القناة غير عامة او غير موجودة")
    out = []
    for n, pid in enumerate(ids):
        end = starts[n + 1] if n + 1 < len(starts) else len(page)
        out.append((pid, _to_text(_extract_text(page[starts[n]:end])).replace(" ", " ").strip()))
    return out
