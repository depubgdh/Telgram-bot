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
from aiogram.types import BufferedInputFile, LinkPreviewOptions, InlineKeyboardButton, InlineKeyboardMarkup, Message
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
SLOTS = ["nom", "nom2", "bolib", "bolib2", "ijara", "ijara2", "sotib", "sotib2", "shop", "kanal"]
DEFAULT_EMO = {"nom": "🍦", "nom2": "🎁", "bolib": "🗓", "bolib2": "🔹", "ijara": "⏱", "ijara2": "🔹",
               "sotib": "🛒", "sotib2": "🎁", "shop": "🛒", "kanal": "📢"}


async def emo(slot: str) -> str:
    """Premium emoji (agar admin ID kiritgan bo'lsa), aks holda oddiy emoji."""
    cid = await get_str_setting(f"cemoji:slot:{slot}", "")
    ch = DEFAULT_EMO[slot]
    return f'<tg-emoji emoji-id="{cid}">{ch}</tg-emoji>' if cid else ch


def split_title(title: str):
    m = re.match(r"^(.*?)\s*#\s*(\d+)\s*$", title.strip())
    return (m.group(1), m.group(2)) if m else (title.strip(), "")


async def links():
    owner = (await get_str_setting("ch_owner", "")).lstrip("@")
    label = await get_str_setting("ch_owner_label", "SAVOL BERISH")
    chan = await get_str_setting("ch_link", "")
    return owner, label, chan


async def caption(n: Nft, sold: str = "") -> str:
    owner, label, chan = await links()
    off = await off_currencies()
    price = [f"{fmt(n.price_uzs)} so'm"] if n.price_uzs > 0 else []
    ptxt = price[0] if price else "—"
    if sold:
        ptxt = f"<s>{ptxt}</s>  <b>{sold}</b>"
    name, num = split_title(n.title)
    g = parse_link(n.link or "")
    nlink = f"https://t.me/nft/{g[0]}-{g[1]}" if g else ""
    numtxt = (f' <a href="{nlink}">#{num}</a>' if nlink else f" #{num}") if num else ""
    bolib = await get_str_setting("ch_bolib", "Tez orada")
    ijara = await get_str_setting("ch_ijara", "Tez orada")
    me = await bot_username()
    lines = [
        f"{await emo('nom')} Nomi : <b>{html.escape(name)}</b>{numtxt} {await emo('nom2')}",
        f"{await emo('bolib')} Bo'lib to'lashga : {html.escape(bolib)} {await emo('bolib2')}",
        f"{await emo('ijara')} Ijaraga olish : {html.escape(ijara)} {await emo('ijara2')}",
        f"{await emo('sotib')} Sotib olish : {ptxt} {await emo('sotib2')}",
    ]
    if owner:
        lines.append(f'Egasi : <a href="https://t.me/{owner}">{html.escape(label)}</a>')
    foot = f'{await emo("shop")} <a href="https://t.me/{me}?start=nft_{n.id}">SOTIB OLISH</a>'
    if chan:
        foot += f' | {await emo("kanal")} <a href="{chan}">KANAL</a>'
    return "\n".join(lines) + "\n\n" + foot


BG = (17, 20, 26, 255)   # GIF foni (gift animatsiyalari shaffof bo'ladi)


def lottie_to_gif(data: str, size: int = 384, max_frames: int = 90) -> bytes:
    from PIL import Image
    from rlottie_python import LottieAnimation
    anim = LottieAnimation.from_data(data)
    total = anim.lottie_animation_get_totalframe()
    fps = anim.lottie_animation_get_framerate() or 30
    step = max(1, round(total / max_frames))
    frames = []
    for i in range(0, total, step):
        fr = anim.render_pillow_frame(frame_num=i, width=size, height=size).convert("RGBA")
        bg = Image.new("RGBA", fr.size, BG)
        bg.alpha_composite(fr)
        frames.append(bg.convert("P", palette=Image.ADAPTIVE, colors=128))
    out = io.BytesIO()
    frames[0].save(out, "GIF", save_all=True, append_images=frames[1:], duration=max(20, int(1000 * step / fps)),
                   loop=0, disposal=2, optimize=False)
    return out.getvalue()


async def media_for(n: Nft):
    """(bytes, 'gif'|'png') — sovg'aning O'ZI (Fragment animatsiyasi → GIF); bo'lmasa statik rasm."""
    g = parse_link(n.link or "")
    if not g:
        return None
    slug = f"{g[0].lower()}-{g[1]}"
    try:
        async with httpx.AsyncClient(timeout=25, follow_redirects=True) as cl:
            r = await cl.get(f"https://nft.fragment.com/gift/{slug}.lottie.json")
            if r.status_code == 200 and len(r.content) > 100:
                try:
                    gif = await asyncio.to_thread(lottie_to_gif, r.text)
                    if gif and len(gif) < 45_000_000:
                        return gif, "gif"
                except Exception:
                    log.exception("lottie GIF ga o'tmadi")
            r = await cl.get(f"https://nft.fragment.com/gift/{slug}.webp")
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
    """Post tagidagi tugmalar: Mini App, Egasi, Kanal."""
    if closed:
        return None
    me = await bot_username()
    owner, label, chan = await links()
    short = await get_str_setting("ch_app", "")           # BotFather'dagi Mini App qisqa nomi (ixtiyoriy)
    app = f"https://t.me/{me}/{short}?startapp=nft_{n.id}" if short else f"https://t.me/{me}?start=nft_{n.id}"
    rows = [[InlineKeyboardButton(text="📱 Mini App'da ochish", url=app, style="primary")]]
    row = []
    if owner:
        row.append(InlineKeyboardButton(text="👤 Egasi", url=f"https://t.me/{owner}", style="success"))
    if chan:
        row.append(InlineKeyboardButton(text="📢 Kanal", url=chan, style="danger"))
    if row:
        rows.append(row)
    return InlineKeyboardMarkup(inline_keyboard=rows)


# ------------------------------------------------------------------ e'lon / yangilash
async def claim(key: str) -> bool:
    """Bir NFT ni ikki marta e'lon qilmaslik: kalit bazaga ATOMIK yoziladi (ikkinchi nusxa/jarayon yozolmaydi)."""
    from sqlalchemy.exc import IntegrityError
    from db import Setting
    try:
        async with Session() as s:
            s.add(Setting(key=key, value="pending"))
            await s.commit()
        return True
    except IntegrityError:
        return False


async def publish(n: Nft, track: bool = True):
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
            msg = await bot.send_message(cid, text, reply_markup=markup, link_preview_options=LinkPreviewOptions(is_disabled=True))
            has_media = "0"
    else:
        msg = await bot.send_message(cid, text, reply_markup=markup, link_preview_options=LinkPreviewOptions(is_disabled=True))
        has_media = "0"
    if track:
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
                if not await claim(key):
                    continue
                try:
                    await publish(n)
                except Exception:
                    await set_setting(key, "")   # xato bo'lsa keyingi safar qayta urinadi
                    raise
            elif live and st.endswith(":closed"):
                # sotuvdan olinib qayta qo'yilgan — yangi e'lon
                await set_setting(key, "pending")
                try:
                    await publish(n)
                except Exception:
                    await set_setting(key, st)
                    raise
            elif st == "pending":
                continue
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
    # qayta ishga tushganda yarim qolgan "pending" belgilarni tozalaymiz
    try:
        from db import Setting
        async with Session() as s:
            for r in (await s.execute(select(Setting).where(Setting.key.like("chpost:%"), Setting.value == "pending"))).scalars():
                r.value = ""
            await s.commit()
    except Exception:
        log.exception("pending tozalanmadi")
    while True:
        try:
            await sync_once()
        except Exception:
            log.exception("kanal kuzatuvchisi")
        await asyncio.sleep(20)


# ------------------------------------------------------------------ admin buyruqlari
HELP = ("📢 <b>Kanal e'lonlari</b>\n\n"
        "<code>/ch on</code> / <code>/ch off</code> — yoqish / o'chirish\n"
        "<code>/ch kanal @kanal_nomi</code> — kanal (bot kanalda admin bo'lsin)\n"
        "<code>/ch egasi @username SAVOL BERISH</code> — «Egasi» havolasi va yozuvi\n"
        "<code>/ch bolib Mavjud</code> · <code>/ch ijara Mavjud</code> — shu qatorlardagi yozuv (hozir: «Tez orada»)\n"
        "<code>/ch app qisqa_nom</code> — Mini App qisqa nomi (BotFather → Main App / Direct link), ixtiyoriy\n"
        "<code>/ch link https://t.me/+xxxx</code> — yopiq kanal havolasi (ochiq kanalda o'zi olinadi)\n"
        "<code>/ch test</code> — sinov e'loni\n\n"
        "💎 <b>Premium emoji</b>: o'z namunangizdagi postni (10 ta Premium emoji bilan) botga yuboring — bot "
        "emojilarni tartib bo'yicha o'rniga qo'yadi: Nomi (2), Bo'lib to'lash (2), Ijara (2), Sotib olish (2), "
        "SOTIB OLISH (1), KANAL (1).")


@router.message(Command("ch"))
async def cmd_ch(m: Message):
    if not await is_admin(m.from_user):
        return
    p = (m.text or "").split()[1:]
    if not p:
        st = "✅ yoqiq" if await on() else "⛔ o'chiq"
        return await m.answer(f"{HELP}\n\nHolat: {st}\nKanal: <code>{await get_str_setting('ch_id', '—')}</code>\n"
                              f"Egasi: {await get_str_setting('ch_owner', '—')}\n"
                              f"Premium emoji: {sum([1 for k in SLOTS if await get_str_setting(f'cemoji:slot:{k}', '')])}/{len(SLOTS)} o'rnatilgan")
    cmd = p[0].lower()
    rest = " ".join(p[1:])
    if cmd in ("on", "off"):
        if cmd == "on" and not await get_str_setting("ch_id", ""):
            return await m.answer("Avval kanalni belgilang: <code>/ch kanal @kanal_nomi</code>")
        if cmd == "on" and not await get_str_setting("ch_owner", "") and m.from_user.username:
            await set_setting("ch_owner", f"@{m.from_user.username}")
        await set_setting("ch_on", "1" if cmd == "on" else "0")
        return await m.answer("✅ Kanal e'lonlari yoqildi." if cmd == "on" else "⛔ Kanal e'lonlari o'chirildi.")
    if cmd in ("kanal", "channel") and rest:
        await set_setting("ch_id", p[1])
        try:
            chat = await bot.get_chat(chat_id(p[1]))
            await set_setting("ch_id", str(chat.id))
            if chat.username:
                await set_setting("ch_link", f"https://t.me/{chat.username}")
            return await m.answer(f"✅ Kanal: <b>{html.escape(chat.title or p[1])}</b> (<code>{chat.id}</code>)\n"
                                  "Bot kanalda «Xabar yuborish» huquqli admin bo'lishi shart.")
        except Exception as e:
            return await m.answer(f"⚠️ Saqlandi, lekin kanal topilmadi: {html.escape(str(e))}")
    if cmd in ("egasi", "owner") and rest:
        await set_setting("ch_owner", p[1])
        if len(p) > 2:
            await set_setting("ch_owner_label", " ".join(p[2:]))
        return await m.answer(f"✅ Egasi: {html.escape(p[1])}")
    for key, name in (("bolib", "ch_bolib"), ("ijara", "ch_ijara"), ("link", "ch_link"), ("app", "ch_app")):
        if cmd == key and rest:
            await set_setting(name, rest)
            return await m.answer("✅ Saqlandi.")
    if cmd == "test":
        if not await get_str_setting("ch_id", ""):
            return await m.answer("Avval kanalni belgilang.")
        async with Session() as s:
            n = (await s.execute(select(Nft).where(Nft.active.is_(True), Nft.stock > 0).limit(1))).scalars().first()
        if not n:
            return await m.answer("Sotuvda NFT yo'q — sinash uchun avval bitta qo'ying.")
        try:
            await publish(n, track=False)
            return await m.answer("✅ Sinov e'loni yuborildi.")
        except Exception as e:
            return await m.answer(f"❌ Yuborilmadi: {html.escape(str(e))}")
    await m.answer(HELP)


@router.message(StateFilter(None), F.entities, F.func(lambda m: m.from_user is not None and any(e.type == "custom_emoji" for e in (m.entities or []))))
async def emoji_ids(m: Message):
    """Admin Premium emojili xabar yuborsa: 10 ta bo'lsa — shablon emojilari, aks holda ID lar qaytariladi."""
    if not await is_admin(m.from_user):
        return
    ids = [e.custom_emoji_id for e in m.entities if e.type == "custom_emoji"]
    if len(ids) == len(SLOTS):
        for slot, i in zip(SLOTS, ids):
            await set_setting(f"cemoji:slot:{slot}", i)
        return await m.answer("✅ 10 ta Premium emoji shablonga o'rnatildi. Endi e'lonlar shu emojilar bilan chiqadi.")
    await m.answer(f"🆔 Emoji ID ({len(ids)} ta, shablon uchun {len(SLOTS)} ta kerak):\n" +
                   "\n".join(f"<code>{i}</code>" for i in ids))
