"""成都自来水网上营业厅查询客户端（纯接口，无登录，户号 + 汉字验证码 OCR）.

接口流程（与 www.cdwater.com.cn 网上营业厅一致）：
  1. GET /record_<rand>.html                          → BMP 汉字验证码（绑 cookie）
  2. GET /htm/getdbsign_<rand>.html?method=getwaterbillsign&kh=<户号>&yzm=<验证码>
     → "w|f" 分隔：标志/欠缴水费/违约金/欠缴垃圾处理费/共计欠费/未缴零头/预付费余额/账单明细HTML

验证码识别由独立 OCR sidecar 容器完成（HA 容器是 musl 环境，装不了 onnxruntime）：
  POST <ocr_url>  body=图片字节 → {"text": "西木"}
"""

from __future__ import annotations

import asyncio
import logging
import random
import re
import urllib.parse
from dataclasses import dataclass

import aiohttp

BASE = "https://www.cdwater.com.cn"
_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
    ),
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/*,*/*;q=0.8",
    "Referer": f"{BASE}/htm/waterbill.html",
    "Accept-Language": "zh-CN,zh;q=0.9",
}
OCR_ATTEMPTS = 6
OCR_DELAY = 2.0
REQUEST_TIMEOUT = 30

_LOGGER = logging.getLogger(__name__)


class CdWaterError(Exception):
    """查询失败（网络/服务/识别全部被拒）."""


class CdWaterBlocked(CdWaterError):
    """被 CloudWAF 拦截或验证码服务异常."""


@dataclass(frozen=True)
class Bill:
    """一条缴费明细（最近一年，新→旧排序）."""

    month: str          # 账单月 "2026-11"（取查表时间月份）
    meter_date: str     # 查表时间 "20261110"
    prev_reading: float  # 上周期止度 m³
    reading: float      # 本周期止度 m³
    usage_m3: float     # 用水量
    price: float        # 单价 元/m³
    charge_cny: float   # 应缴水费
    paid_cny: float     # 实缴水费
    prev_odd: float     # 上次余零头
    odd: float          # 本次余零头（≈预付费余额流水）
    penalty: float      # 应缴违约金
    pay_time: str       # 缴费时间
    status: str         # 缴费状态


@dataclass
class Snapshot:
    """一次查询得到的全部数据."""

    kh: str
    arrears_water_cny: float   # 欠缴水费
    penalty_cny: float         # 违约金
    arrears_trash_cny: float   # 欠缴垃圾处理费
    arrears_total_cny: float   # 共计欠费
    odd_cny: float             # 未缴零头
    balance_cny: float | None  # 预付费余额（预付费户才有）
    bills: list[Bill]

    @property
    def last_bill(self) -> Bill | None:
        return self.bills[0] if self.bills else None


# ---- 验证码识别：调外部 OCR sidecar（POST 图片字节 → {"text": ...}） ----


def _num(text: str) -> float:
    try:
        return float(text.strip())
    except (TypeError, ValueError):
        return 0.0


def parse_bills(table_html: str) -> list[Bill]:
    """解析账单明细表格 HTML → Bill 列表.

    表格特征：数据行 14 个 <td>，第 1 列为 9 位用户号，第 2 列为 8 位查表日期；
    垃圾处理费/累计欠费等空表列数不足且无数据行，会被自然过滤。
    """
    html = re.sub(r"<!--.*?-->", "", table_html, flags=re.S)
    bills: list[Bill] = []
    for tr in re.findall(r"<tr[^>]*>(.*?)</tr>", html, flags=re.S):
        cells = re.findall(r"<td[^>]*>(.*?)</td>", tr, flags=re.S)
        cells = [
            re.sub(r"<[^>]+>", "", c).replace("&nbsp;", " ").strip() for c in cells
        ]
        if len(cells) < 13 or not re.fullmatch(r"\d{9}", cells[0]):
            continue
        if not re.fullmatch(r"\d{8}", cells[1]):
            continue
        bills.append(
            Bill(
                month=f"{cells[1][:4]}-{cells[1][4:6]}",
                meter_date=cells[1],
                prev_reading=_num(cells[2]),
                reading=_num(cells[3]),
                usage_m3=_num(cells[4]),
                price=_num(cells[5]),
                charge_cny=_num(cells[6]),
                paid_cny=_num(cells[7]),
                prev_odd=_num(cells[8]),
                odd=_num(cells[9]),
                penalty=_num(cells[10]),
                pay_time=cells[12],
                status=cells[13] if len(cells) > 13 else "",
            )
        )
    return bills


class CdWaterClient:
    """成都自来水查询客户端（自持 aiohttp 会话，保证验证码 cookie 绑定）."""

    def __init__(self, hass, kh: str, ocr_url: str) -> None:
        self.hass = hass
        self.kh = kh
        self.ocr_url = ocr_url
        self._session: aiohttp.ClientSession | None = None

    async def _ensure_session(self) -> aiohttp.ClientSession:
        if self._session is None or self._session.closed:
            self._session = aiohttp.ClientSession(
                cookie_jar=aiohttp.CookieJar(), timeout=aiohttp.ClientTimeout(total=30)
            )
        return self._session

    async def async_close(self) -> None:
        if self._session and not self._session.closed:
            await self._session.close()

    async def _get(self, url: str) -> bytes:
        session = await self._ensure_session()
        try:
            async with session.get(url, headers=_HEADERS) as resp:
                if resp.status != 200:
                    raise CdWaterBlocked(f"HTTP {resp.status}（可能被 CloudWAF 拦截）")
                return await resp.read()
        except (aiohttp.ClientError, asyncio.TimeoutError) as err:
            raise CdWaterError(f"网络请求失败: {err}") from err

    async def _fetch_captcha(self) -> bytes:
        img = await self._get(f"{BASE}/record_{random.random()}.html")
        if not img.startswith(b"BM"):
            raise CdWaterBlocked(f"验证码不是 BMP，疑似被 WAF 拦截: {img[:80]!r}")
        return img

    async def _classify(self, img: bytes) -> str:
        """调用 OCR sidecar 识别验证码."""
        session = await self._ensure_session()
        try:
            async with session.post(
                self.ocr_url,
                data=img,
                headers={"Content-Type": "application/octet-stream"},
            ) as resp:
                if resp.status != 200:
                    raise CdWaterError(
                        f"OCR 服务返回 HTTP {resp.status}（sidecar 未就绪？）"
                    )
                payload = await resp.json()
        except (aiohttp.ClientError, asyncio.TimeoutError) as err:
            raise CdWaterError(f"OCR 服务不可达: {err}") from err
        text = payload.get("text", "")
        if not text:
            raise CdWaterError(f"OCR 服务未返回文字: {payload}")
        return str(text).strip()

    async def async_query(self) -> Snapshot:
        """完整查询：取验证码 → OCR → 查账（识别被拒自动换码重试）."""
        img = await self._fetch_captcha()
        parts: list[str] | None = None
        for attempt in range(1, OCR_ATTEMPTS + 1):
            code = await self._classify(img)
            _LOGGER.debug("cdwater 验证码识别(第%d次) = %r", attempt, code)
            await asyncio.sleep(OCR_DELAY)
            qs = urllib.parse.urlencode(
                {"method": "getwaterbillsign", "kh": self.kh, "yzm": code}
            )
            resp = (
                await self._get(f"{BASE}/htm/getdbsign_{random.random()}.html?{qs}")
            ).decode("utf-8", "replace")
            chunks = resp.split("w|f")
            if chunks[0] == "0":
                _LOGGER.info(
                    "cdwater 验证码被拒(第%d次): %s",
                    attempt,
                    chunks[1][:30] if len(chunks) > 1 else resp[:40],
                )
                img = await self._fetch_captcha()
                continue
            parts = chunks
            break
        if parts is None:
            raise CdWaterError(f"{OCR_ATTEMPTS} 次验证码识别均被拒绝")

        return Snapshot(
            kh=self.kh,
            arrears_water_cny=_num(parts[1]) if len(parts) > 1 else 0.0,
            penalty_cny=_num(parts[2]) if len(parts) > 2 else 0.0,
            arrears_trash_cny=_num(parts[3]) if len(parts) > 3 else 0.0,
            arrears_total_cny=_num(parts[4]) if len(parts) > 4 else 0.0,
            odd_cny=_num(parts[5]) if len(parts) > 5 else 0.0,
            balance_cny=_num(parts[6]) if len(parts) > 6 else None,
            bills=parse_bills(parts[7]) if len(parts) > 7 else [],
        )
