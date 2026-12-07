"""Telegram'ning o'zidagi «Oxirgi narx» (sovg'a sahifasidagi jadval) ni o'qiydi.
Bu faqat oddiy akkaunt (MTProto) orqali mumkin — Bot API da yo'q. Shuning uchun Telethon va sizning akkauntingiz
sessiyasi ishlatiladi (make_session.py bilan bir marta yaratiladi). Sozlanmagan bo'lsa — /floor dagi qo'lda narx ishlaydi."""
import logging
import os
import time

from db import get_setting

log = logging.getLogger(__name__)
API_ID = os.getenv("TG_API_ID", "").strip()
API_HASH = os.getenv("TG_API_HASH", "").strip()
SESSION = os.getenv("TG_SESSION", "").strip()
_client = None
_cache: dict[str, tuple[float, dict]] = {}


def enabled() -> bool:
    return bool(API_ID and API_HASH and SESSION)


async def _get():
    global _client
    if _client is None:
        from telethon import TelegramClient
        from telethon.sessions import StringSession
        _client = TelegramClient(StringSession(SESSION), int(API_ID), API_HASH)
    if not _client.is_connected():
        await _client.connect()
    return _client


async def _to_uzs(cur: str, minor: int) -> int:
    amount = minor / 100.0
    cur = (cur or "").upper()
    if cur == "UZS":
        return int(amount)
    if cur == "USD":
        return int(amount * float(await get_setting("usd_uzs")))
    raise RuntimeError(f"Valyuta {cur} qo'llab-quvvatlanmaydi (akkaunt valyutasi UZS yoki USD bo'lsin)")


async def last_price(slug: str) -> dict | None:
    """slug: 'RestlessJar-22864'. Qaytaradi: {last, floor, avg} (so'mda; None bo'lishi mumkin) yoki None (sozlanmagan)."""
    if not enabled():
        return None
    hit = _cache.get(slug)
    if hit and time.time() - hit[0] < 600:
        return hit[1]
    from telethon.tl.functions.payments import GetUniqueStarGiftValueInfoRequest
    c = await _get()
    r = await c(GetUniqueStarGiftValueInfoRequest(slug=slug))
    cur = r.currency
    out = {}
    for key, v in (("last", r.last_sale_price), ("floor", r.floor_price), ("avg", r.average_price), ("value", r.value)):
        out[key] = await _to_uzs(cur, v) if v else None
    _cache[slug] = (time.time(), out)
    return out


def offer(last_uzs: int, pct: int) -> int:
    """pct% ni hisoblab, eng yaqin 1000 so'mga yaxlitlaydi: 55499→55000, 55500→56000."""
    return (int(last_uzs * pct / 100) + 500) // 1000 * 1000
