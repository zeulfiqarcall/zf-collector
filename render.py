#!/usr/bin/env python3
"""رسم صورة الخبر (نفس تصميم التطبيق) بمتصفح كروم. الاستعمال المباشر للتجربة:
    python3 render.py "نص الخبر. تتمة" out.png"""
import base64
import os
import sys
from pathlib import Path

HERE = os.path.dirname(os.path.abspath(__file__))
PAGE = Path(HERE, "design", "index.html").as_uri()
with open(os.path.join(HERE, "design", "logo.png"), "rb") as _f:
    LOGO_URI = "data:image/png;base64," + base64.b64encode(_f.read()).decode()   # data: عشان الكانفاس ما يتلوث


def render(browser, text, out_path):
    """يرسم الصورة (2160x2700) ويحفظها في out_path. browser = متصفح playwright شغّال."""
    ctx = browser.new_context(viewport={"width": 1080, "height": 1350})
    try:
        page = ctx.new_page()
        page.goto(PAGE)
        data = page.evaluate("a => window.renderPost(a[0], a[1])", [text, LOGO_URI])
    finally:
        ctx.close()
    head = "data:image/png;base64,"
    if not data.startswith(head):
        raise Exception("تعذر رسم الصورة")
    with open(out_path, "wb") as f:
        f.write(base64.b64decode(data[len(head):]))
    return out_path


if __name__ == "__main__":
    from playwright.sync_api import sync_playwright
    txt = sys.argv[1] if len(sys.argv) > 1 else "اختبار تصميم الخبر. هذه جملة ثانية"
    out = sys.argv[2] if len(sys.argv) > 2 else "out.png"
    with sync_playwright() as pw:
        b = pw.chromium.launch()
        render(b, txt, out)
        b.close()
    print("saved", out)
