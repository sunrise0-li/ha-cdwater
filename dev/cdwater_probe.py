"""成都自来水水费探测脚本：户号 + 验证码 OCR → 查询欠费/余额/账单明细。

运行环境：Windows 本机（已装 ddddocr）或 HA 容器（需 pip install ddddocr）。
用法：
  python cdwater_probe.py                 # 交互输入户号
  CDWATER_KH=123456789 python cdwater_probe.py
不依赖第三方 HTTP 库（纯标准库），OCR 失败自动重试（最多 6 次）。
"""

import io
import json
import os
import random
import re
import sys
import time
import urllib.parse
import urllib.request
import http.cookiejar

BASE = "https://www.cdwater.com.cn"
HEADERS = {
    "User-Agent": ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                   "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"),
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/*,*/*;q=0.8",
    "Referer": f"{BASE}/htm/waterbill.html",
    "Accept-Language": "zh-CN,zh;q=0.9",
}


def new_opener():
    jar = http.cookiejar.CookieJar()
    op = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar))
    op.addheaders = [(k, v) for k, v in HEADERS.items()]
    return op


def fetch(op, url, retries=3):
    for i in range(retries):
        try:
            return op.open(url, timeout=30).read()
        except Exception as e:  # noqa: BLE001
            print(f"  请求失败({i+1}/{retries}): {e}")
            time.sleep(5)
    raise RuntimeError("网络请求连续失败（可能被 CloudWAF 拦截）")


def ocr_factory():
    try:
        import ddddocr
        o = ddddocr.DdddOcr(show_ad=False, beta=True)
        return lambda img: o.classification(img)
    except ImportError:
        print("!! 本机未装 ddddocr，将退化为手动输入验证码")
        return None


def main():
    kh = os.environ.get("CDWATER_KH", "").strip() or input("9位用户号: ").strip()
    if not re.fullmatch(r"\d{9}", kh):
        print("!! 用户号必须是 9 位数字")
        sys.exit(1)

    ocr = ocr_factory()
    op = new_opener()

    img = fetch(op, f"{BASE}/record_{random.random()}.html")
    if not img.startswith(b"BM"):
        print(f"!! 验证码不是 BMP，可能被 WAF 拦截: {img[:80]}")
        sys.exit(2)
    with open("captcha_last.bmp", "wb") as f:
        f.write(img)

    result = None
    for attempt in range(6):
        if ocr:
            code = ocr(img)
        else:
            code = input(f"请打开 captcha_last.bmp 输入验证码: ").strip()
        print(f"[尝试{attempt+1}] 验证码识别 = {code!r}")
        time.sleep(2)
        qs = urllib.parse.urlencode({"method": "getwaterbillsign", "kh": kh, "yzm": code})
        resp = fetch(op, f"{BASE}/htm/getdbsign_{random.random()}.html?{qs}").decode("utf-8", "replace")
        parts = resp.split("w|f")
        if parts[0] == "0":
            print(f"  服务器拒绝: {parts[1] if len(parts) > 1 else resp[:60]}")
            img = fetch(op, f"{BASE}/record_{random.random()}.html")
            with open("captcha_last.bmp", "wb") as f:
                f.write(img)
            continue
        result = parts
        break

    if not result:
        print("!! 6 次尝试全部失败（OCR 精度问题或服务异常）")
        sys.exit(3)

    fields = {
        "欠缴水费": result[1] if len(result) > 1 else "",
        "违约金": result[2] if len(result) > 2 else "",
        "欠缴垃圾处理费": result[3] if len(result) > 3 else "",
        "共计欠费": result[4] if len(result) > 4 else "",
        "未缴零头": result[5] if len(result) > 5 else "",
        "预付费余额": result[6] if len(result) > 6 else "",
    }
    print("\n=== 查询成功 ===")
    print(f"用户号: {kh}")
    for k, v in fields.items():
        print(f"  {k}: {v}")

    if len(result) > 7:
        table_html = result[7]
        text = re.sub(r"<[^>]+>", " ", table_html)
        text = re.sub(r"\s+", " ", text).strip()
        print("\n=== 账单明细（表格文本） ===")
        print(text[:2000])
        with open("bill_table_raw.html", "w", encoding="utf-8") as f:
            f.write(table_html)
        print("\n(原始表格 HTML 已存 bill_table_raw.html)")

    print("\n请把以上全部输出贴回，用于开发 HA 集成。")


if __name__ == "__main__":
    main()
