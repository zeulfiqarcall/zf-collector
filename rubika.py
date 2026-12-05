"""روبيكا: نشر النص الفارسي بالقناة. الترجمة تجي من الذكاء الاصطناعي؛ ترجمة جوجل احتياط اذا ما رجعت."""
import json
import urllib.parse

from common import http


def _post(token, chat, text, qf, ql):
    b = {"chat_id": chat, "text": text}
    if qf >= 0 and ql > 0:
        b["metadata"] = {"meta_data_parts": [{"type": "Quote", "from_index": qf, "length": ql}]}
    body = json.dumps(b).encode()
    last = None
    for base in ("https://botapi.rubika.ir/v3/", "https://messengerg2b1.iranlms.ir/v3/"):
        try:
            j = json.loads(http(base + token + "/sendMessage", body, "application/json").text)
            if str(j.get("status", "")).upper() == "OK":
                return
            last = Exception(j.get("status_det") or j.get("message") or str(j))
            if "status" in j:
                break
        except Exception as e:
            last = e
    raise last or Exception("فشل الارسال")


def send(token, chat, fa_text, footer=""):
    """ينشر النص الفارسي. الطويل كله اقتباس، والقصير يجي بعده الفوتر باقتباس."""
    from tg import is_long
    out = fa_text[:3800] + "…" if len(fa_text) > 3800 else fa_text
    foot = (footer or "").strip()
    qf, ql = -1, 0
    if is_long(out):
        msg = out + "\n\n" + foot if foot else out
        qf, ql = 0, len(out)
    elif foot:
        msg = out + "\n\n" + foot
        qf, ql = len(out) + 2, len(foot)
    else:
        msg = out
    if qf >= 0 and ql > 0:
        try:
            _post(token, chat, msg, qf, ql)
            return
        except Exception:
            pass
    _post(token, chat, msg, -1, 0)


# ---------------------------------------------------------- ترجمة احتياط (اذا الذكاء الاصطناعي ما رجّع fa)
def _tr_chunk(t):
    if not t.strip():
        return t
    body = "client=gtx&sl=ar&tl=fa&dt=t&q=" + urllib.parse.quote(t)
    r = http("https://translate.googleapis.com/translate_a/single", body.encode())
    arr = json.loads(r.text)[0]
    out = "".join(seg[0] for seg in arr if seg and seg[0])
    if not out:
        raise Exception("فشلت الترجمة")
    return out


def translate_fa(text):
    res, chunk = [], ""
    for line in text.split("\n"):
        if len(chunk) + len(line) + 1 > 1500 and chunk:
            res.append(_tr_chunk(chunk))
            chunk = ""
        chunk = chunk + "\n" + line if chunk else line
    if chunk:
        res.append(_tr_chunk(chunk))
    return "\n".join(res).strip()
