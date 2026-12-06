"""Kanalga avtomatik e'lon: botdagi yangi sovg'alar (sotuvga qo'yilganda) kanalga rasm/GIF bilan tashlanadi,
sotilganda «SOTILDI» deb belgilanadi. Admin /ch buyrug'i bilan yoqadi/o'chiradi."""
import asyncio
import html
import io
import logging
import re

import httpx
from aiogram import F, Router
from aiogram.filters import Command, StateFilter
from aiogram.types import BufferedInputFile, InlineKeyboardButton, InlineKeyboardMarkup, Message
from sqlalchemy import select

import config
from admins import is_admin
from bot import bot, dp, fmt, fmt_ton
from db import Nft, Session, get_setting, get_str_setting, off_currencies, set_setting
from nft_fetch import parse_link
from tonin import coll_key

log = logging.getLogger(__name__)
router = Router()
dp.include_router(router)
_me = None


async def bot_username() -> str:
    global _me
    if _me is None:
        _me = (await bot.get_me()).username
    return _me


async def on() -> bool:
    return (await get_str_setting("ch_on", "0")) == "1" and bool(await get_str_setting("ch_id", ""))


def chat_id(v: str):
    return int(v) if re.fullmatch(r"-?\d+", v) else v


# ------------------------------------------------------------------ matn va rasm
async def caption(n: Nft, sold: str = "") -> str:
    owner = await get_str_setting("ch_owner", "")
    cid = await get_str_setting(f"cemoji:{coll_key(n.title)}", "") or await get_str_setting("cemoji:default", "")
    emo = f'<tg-emoji emoji-id="{cid}">🎁</tg-emoji>' if cid else "🎁"
    off = await off_currencies()
    price = []
    if n.price_uzs > 0:
        price.append(f"{fmt(n.price_uzs)} so'm")
        rate = await get_setting("ton_uzs")
        if "ton" not in off and rate:
            price.append(f"≈ {fmt_ton(n.price_uzs / float(rate))} TON")
    if n.price_stars > 0 and "stars" not in off:
        price.append(f"{n.price_stars} ⭐")
    lines = [f"{emo} <b>{html.escape(n.title)}</b>", ""]
    for label, name in (("Model", n.model), ("Orqa fon", n.backdrop), ("Belgi", n.symbol)):
        if name:
            lines.append(f"▫️ {label}: <b>{html.escape(name)}</b>")
    if sold:
        lines += ["", f"<b>{sold}</b>"]
        if price:
            lines.append(f"<s>💰 {'  |  '.join(price)}</s>")
    elif price:
        lines += ["", "💰 " + "  |  ".join(price)]
    if owner:
        lines += ["", f"👤 Egasi: {html.escape(owner)}"]
    return "\n".join(lines)


async def media_for(n: Nft):
    """(bytes, 'gif'|'png') — Fragment rasmi (animatsiyali bo'lsa GIF)."""
    g = parse_link(n.link or "")
    if not g:
        return None
    try:
        async with httpx.AsyncClient(timeout=20, follow_redirects=True) as cl:
            r = await cl.get(f"https://nft.fragment.com/gift/{g[0].lower()}-{g[1]}.webp")
        if r.status_code != 200 or len(r.content) < 100:
            return None
        from PIL import Image
        im = Image.open(io.BytesIO(r.content))
        out = io.BytesIO()
        if getattr(im, "n_frames", 1) > 1:
            frames, durs = [], []
            for i in range(im.n_frames):
                im.seek(i)
                frames.append(im.convert("RGBA").convert("P", palette=Image.ADAPTIVE))
                durs.append(im.info.get("duration", 60))
            frames[0].save(out, "GIF", save_all=True, append_images=frames[1:], duration=durs, loop=0, disposal=2)
            return out.getvalue(), "gif"
        im.convert("RGBA").save(out, "PNG")
        return out.getvalue(), "png"
    except Exception:
        log.exception("kanal rasmi tayyorlanmadi")
        return None


async def kb(n: Nft, closed: bool) -> InlineKeyboardMarkup | None:
    if closed:
        return None
    url = f"https://t.me/{await bot_username()}?start=nft_{n.id}"
    return InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="🛒 Botda ko'rish va sotib olish", url=url)]])


# ------------------------------------------------------------------ e'lon / yangilash
async def publish(n: Nft):
    cid = chat_id(await get_str_setting("ch_id", ""))
    text = await caption(n)
    markup = await kb(n, False)
    m = await media_for(n)
    if m:
        data, kind = m
        f = BufferedInputFile(data, filename=f"gift.{kind}")
        if kind == "gif":
            msg = await bot.send_animation(cid, f, caption=text, reply_markup=markup)
        else:
            msg = await bot.send_photo(cid, f, caption=text, reply_markup=markup)
        has_media = "1"
    elif n.photo_file_id:
        try:
            msg = await bot.send_photo(cid, n.photo_file_id, caption=text, reply_markup=markup)
            has_media = "1"
        except Exception:
            msg = await bot.send_message(cid, text, reply_markup=markup)
            has_media = "0"
    else:
        msg = await bot.send_message(cid, text, reply_markup=markup)
        has_media = "0"
    await set_setting(f"chpost:{n.id}", f"{msg.message_id}:{has_media}")


async def mark(n: Nft, mid: int, has_media: str, label: str):
    cid = chat_id(await get_str_setting("ch_id", ""))
    text = await caption(n, sold=label)
    if has_media == "1":
        await bot.edit_message_caption(chat_id=cid, message_id=mid, caption=text, reply_markup=None)
    else:
        await bot.edit_message_text(text, chat_id=cid, message_id=mid, reply_markup=None)


async def sync_once():
    if not await on():
        return
    async with Session() as s:
        nfts = (await s.execute(select(Nft))).scalars().all()
    for n in nfts:
        key = f"chpost:{n.id}"
        st = await get_str_setting(key, "")
        live = n.active and n.stock > 0
        try:
            if live and not st:
                await publish(n)
            elif live and st.endswith(":closed"):
                # sotuvdan olinib qayta qo'yilgan — yangi e'lon
                await set_setting(key, "")
                await publish(n)
            elif not live and st and st.count(":") == 1:
                mid, hm = st.split(":")
                label = "❌ SOTILDI" if n.stock <= 0 else "⛔ Sotuvdan olindi"
                await mark(n, int(mid), hm, label)
                await set_setting(key, f"{st}:closed")
        except Exception as e:
            log.warning("kanal e'loni (nft %s) bajarilmadi: %s", n.id, e)
            await asyncio.sleep(1)
        await asyncio.sleep(0.4)   # Telegram limitiga tegmaslik uchun


async def watcher():
    while True:
        try:
            await sync_once()
        except Exception:
            log.exception("kanal kuzatuvchisi")
        await asyncio.sleep(20)


# ------------------------------------------------------------------ admin buyruqlari
HELP = ("📢 <b>Kanal e'lonlari</b>\n\n"
        "<code>/ch on</code> — yoqish · <code>/ch off</code> — o'chirish\n"
        "<code>/ch kanal @kanal_nomi</code> (yoki -100… id) — kanalni belgilash (bot kanalda admin bo'lsin)\n"
        "<code>/ch egasi @username</code> — «Egasi» qatorida chiqadigan nom\n"
        "<code>/ch emoji Xmas Stocking 5368324170671202286</code> — kolleksiya emojisi (<code>/ch emoji hamma ID</code> — umumiy)\n"
        "<code>/ch test</code> — sinov xabari\n\n"
        "Emoji ID olish: botga Premium emojini yozib yuboring — bot ID ni qaytaradi.")


@router.message(Command("ch"))
async def cmd_ch(m: Message):
    if not await is_admin(m.from_user):
        return
    p = (m.text or "").split()[1:]
    if not p:
        st = "✅ yoqiq" if await on() else "⛔ o'chiq"
        return await m.answer(f"{HELP}\n\nHolat: {st}\nKanal: <code>{await get_str_setting('ch_id', '—')}</code>\n"
                              f"Egasi: {await get_str_setting('ch_owner', '—')}")
    cmd = p[0].lower()
    if cmd in ("on", "off"):
        if cmd == "on" and not await get_str_setting("ch_id", ""):
            return await m.answer("Avval kanalni belgilang: <code>/ch kanal @kanal_nomi</code>")
        if cmd == "on" and not await get_str_setting("ch_owner", ""):
            await set_setting("ch_owner", f"@{m.from_user.username}" if m.from_user.username else "")
        await set_setting("ch_on", "1" if cmd == "on" else "0")
        return await m.answer("✅ Kanal e'lonlari yoqildi." if cmd == "on" else "⛔ Kanal e'lonlari o'chirildi.")
    if cmd in ("kanal", "channel") and len(p) > 1:
        await set_setting("ch_id", p[1])
        try:
            chat = await bot.get_chat(chat_id(p[1]))
            await set_setting("ch_id", str(chat.id))
            return await m.answer(f"✅ Kanal: <b>{html.escape(chat.title or p[1])}</b> (<code>{chat.id}</code>)\n"
                                  "Bot kanalda «Xabar yuborish» huquqli admin bo'lishi shart.")
        except Exception as e:
            return await m.answer(f"⚠️ Saqlandi, lekin kanal topilmadi: {html.escape(str(e))}")
    if cmd in ("egasi", "owner") and len(p) > 1:
        await set_setting("ch_owner", p[1])
        return await m.answer(f"✅ Egasi: {html.escape(p[1])}")
    if cmd == "emoji" and len(p) >= 3 and p[-1].isdigit():
        name = " ".join(p[1:-1])
        key = "default" if name.lower() in ("hamma", "default", "all") else coll_key(name)
        await set_setting(f"cemoji:{key}", p[-1])
        return await m.answer(f"✅ Emoji saqlandi: {html.escape(name)}")
    if cmd == "test":
        if not await get_str_setting("ch_id", ""):
            return await m.answer("Avval kanalni belgilang.")
        try:
            await bot.send_message(chat_id(await get_str_setting("ch_id", "")), "✅ Sinov: bot kanalga yoza oladi.")
            return await m.answer("✅ Yuborildi.")
        except Exception as e:
            return await m.answer(f"❌ Yuborilmadi: {html.escape(str(e))}")
    await m.answer(HELP)


@router.message(StateFilter(None), F.entities, F.func(lambda m: m.from_user is not None and any(e.type == "custom_emoji" for e in (m.entities or []))))
async def emoji_ids(m: Message):
    """Admin Premium emoji yozsa — uning ID sini qaytaradi."""
    if not await is_admin(m.from_user):
        return
    ids = [e.custom_emoji_id for e in m.entities if e.type == "custom_emoji"]
    await m.answer("🆔 Emoji ID:\n" + "\n".join(f"<code>{i}</code>" for i in ids))
