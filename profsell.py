"""Profildagi sovg'alarni botga sotish: bot foydalanuvchi profilidagi NFT larni ko'radi (getUserGifts),
«oxirgi narx» ning admin belgilagan foizini taklif qiladi. Foydalanuvchi ularni ombor akkauntiga yuborsa va bot
sovg'ani HAQIQATDAN qabul qilsa — taklif qilingan summa so'm balansiga tushadi (va adminga xabar boradi).
Yubormasa — hech narsa bo'lmaydi (taklif 72 soatdan keyin o'z-o'zidan bekor bo'ladi)."""
import html
import json
import logging
import time
from decimal import Decimal

from db import Setting, Session, change_balance, get_setting, get_str_setting, set_setting
from sqlalchemy import select

log = logging.getLogger(__name__)
TTL = 72 * 3600


def _vault():
    import vault
    return vault


async def profile_quotes(tg_id: int) -> list[dict]:
    """Foydalanuvchi profilida ko'rsatilgan noyob sovg'alar va ularning taklif narxi (so'mda)."""
    import tonin
    from bot import bot
    v = _vault()
    rate = float(await get_setting("ton_uzs"))
    out, offset = [], ""
    for _ in range(5):   # ko'pi bilan 5 sahifa
        try:
            res = await bot.get_user_gifts(tg_id, exclude_unlimited=True, exclude_limited_upgradable=True,
                                           exclude_limited_non_upgradable=True, exclude_from_blockchain=True,
                                           offset=offset or None, limit=100)
        except Exception as e:
            log.info("get_user_gifts %s: %s", tg_id, e)
            break
        for g in res.gifts:
            if getattr(g, "type", "") != "unique" or not getattr(g, "can_be_transferred", True):
                continue
            gift = g.gift
            title = " ".join(f"{v.pretty(gift.base_name)} #{gift.number}".split())
            off = await tonin.offer_for(title)
            row = {"slug": gift.name, "title": title, "ok": bool(off)}
            if off:
                row.update(floor_uzs=int(off[0] * rate), uzs=int(off[1] * rate), pct=off[2], ton=off[1])
            out.append(row)
        offset = getattr(res, "next_offset", "") or ""
        if not offset:
            break
    return out


async def create_offers(user, slugs: list[str]) -> dict:
    quotes = {q["slug"]: q for q in await profile_quotes(user.tg_id)}
    chosen = [quotes[s] for s in dict.fromkeys(slugs) if s in quotes and quotes[s]["ok"]]
    if not chosen:
        raise ValueError("Tanlangan sovg'alar topilmadi yoki narxi belgilanmagan")
    now = int(time.time())
    for q in chosen:
        await set_setting(f"psoffer:{q['slug']}", json.dumps({"uid": user.tg_id, "uzs": q["uzs"], "ts": now}))
    return {"gifts": chosen, "total": sum(q["uzs"] for q in chosen)}


async def settle(s, u, vg, title: str):
    """Sovg'a omborga HAQIQATDAN kelganda chaqiriladi (sessiya ichida). Taklif bo'lsa — summani so'm balansga
    o'tkazadi va (summa) qaytaradi; aks holda None."""
    row = await s.get(Setting, f"psoffer:{vg.slug}")
    if not row or not row.value:
        return None
    try:
        o = json.loads(row.value)
    except ValueError:
        return None
    if o.get("uid") != u.tg_id or time.time() - o.get("ts", 0) > TTL:
        return None
    amount = Decimal(int(o["uzs"]))
    await change_balance(s, u.id, "UZS", amount, "nft_sell_bot", note=f"{title} → bot")
    vg.status, vg.item_id, vg.sender_id = "system", None, u.tg_id
    row.value = ""
    return int(amount)


async def notify_sold(u, title: str, slug: str, amount: int):
    from bot import bot, fmt
    v = _vault()
    try:
        await bot.send_message(u.tg_id, f"✅ <b>{html.escape(title)}</b> qabul qilindi.\n💰 Hisobingizga <b>{fmt(amount)} so'm</b> tushdi.\n\n"
                                        "Pulni «Hamyon → Yechish» orqali kartangizga olishingiz yoki boshqa NFT sotib olishingiz mumkin.")
    except Exception:
        pass
    await v.notify_admins(f"🤝 Profildan sotuv: <b>{html.escape(title)}</b> — <b>{fmt(amount)} so'm</b>\n"
                          f"Sotuvchi: {u.tg_id} @{u.username or '-'}\nhttps://t.me/nft/{slug}\n\n"
                          f"💳 Foydalanuvchi «Yechish» orqali karta yozadi — shu summani tayyorlab qo'ying.")
