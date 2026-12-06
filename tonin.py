"""NFT ni TON hamyon orqali qabul qilish + «oxirgi narx» va botning sotib olish taklifi.

Foydalanuvchi o'z TON hamyon manzilini botga yozadi, keyin NFT ni bot hamyoni (TON_WALLET) ga yuboradi.
Bot tonapi.io orqali kelgan NFT o'tkazmalarini kuzatadi, yuboruvchi hamyon bo'yicha egasini topadi va
«Mening buyumlarim» ga qo'shadi. (TONAPI_KEY ixtiyoriy — limitni oshiradi.)"""
import asyncio
import base64
import html
import json
import logging
import os
import re

import aiohttp
from aiogram import F, Router
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, Message
from sqlalchemy import select

import config
from admins import is_admin
from bot import back_kb, bot, dp, edit_or_send, fmt_ton, guard
from db import CUR_NAMES, Session, User, VaultGift, off_currencies, get_setting, get_str_setting, get_user, set_setting
from vault import _b, _kb, card_text, give_item, notify_admins, pretty

log = logging.getLogger(__name__)
router = Router()
dp.include_router(router)
TONAPI = "https://tonapi.io/v2"
SCAN_EVERY = 30


# ------------------------------------------------------------------ manzil
def to_raw(addr: str) -> str | None:
    """Do'st (EQ../UQ..) yoki raw (0:abc..) manzilni raw ko'rinishga o'tkazadi; noto'g'ri bo'lsa None."""
    a = (addr or "").strip()
    if re.fullmatch(r"-?\d+:[0-9a-fA-F]{64}", a):
        return a.lower()
    try:
        b = base64.urlsafe_b64decode(a + "=" * (-len(a) % 4))
    except Exception:
        return None
    if len(b) != 36:
        return None
    wc = b[1] if b[1] < 128 else b[1] - 256
    return f"{wc}:{b[2:34].hex()}"


async def user_wallet(tg_id: int) -> str:
    return await get_str_setting(f"tonw:{tg_id}", "")


async def save_wallet(tg_id: int, raw: str):
    old = await user_wallet(tg_id)
    if old:
        await set_setting(f"tonwr:{old}", "")
    await set_setting(f"tonw:{tg_id}", raw)
    await set_setting(f"tonwr:{raw}", str(tg_id))


# ------------------------------------------------------------------ «oxirgi narx» va taklif
def coll_key(title: str) -> str:
    base = (title or "").split("#")[0]
    return re.sub(r"[^a-z0-9]", "", base.lower())


async def offer_for(title: str) -> tuple[float, float, int] | None:
    """(oxirgi narx TON, botning taklifi TON, foiz) yoki None (admin bu kolleksiya narxini kiritmagan)."""
    raw = await get_str_setting(f"floor:{coll_key(title)}", "")
    try:
        floor = float(raw)
    except ValueError:
        return None
    if floor <= 0:
        return None
    pct = int(await get_setting("buy_offer_pct"))
    return floor, round(floor * pct / 100, 2), pct


@router.message(Command("floor"))
async def cmd_floor(m: Message):
    """/floor Xmas Stocking 12.5 — kolleksiyaning oxirgi narxi (TON). /floor — ro'yxat."""
    if not await is_admin(m.from_user):
        return
    p = (m.text or "").split()[1:]
    if not p:
        async with Session() as s:
            from db import Setting
            rows = (await s.execute(select(Setting).where(Setting.key.like("floor:%")))).scalars().all()
        pct = int(await get_setting("buy_offer_pct"))
        body = "\n".join(f"• {r.key[6:]} — {r.value} TON" for r in rows if r.value) or "Hali kiritilmagan."
        return await m.answer(f"📈 <b>Oxirgi narxlar</b> (botning taklifi: {pct}%)\n\n{body}\n\n"
                              "Qo'shish: <code>/floor Xmas Stocking 12.5</code>\nFoiz: <code>/set buy_offer_pct 70</code>")
    try:
        price = float(p[-1].replace(",", "."))
    except ValueError:
        return await m.answer("Format: <code>/floor Kolleksiya nomi 12.5</code>")
    name = " ".join(p[:-1])
    if not coll_key(name):
        return await m.answer("Kolleksiya nomini yozing.")
    await set_setting(f"floor:{coll_key(name)}", str(price) if price > 0 else "")
    await m.answer(f"✅ {html.escape(name)}: {price:g} TON")


# ------------------------------------------------------------------ bot: «NFT qo'shish» yo'l tanlash
class Tw(StatesGroup):
    addr = State()


def choose_text() -> str:
    return ("🎁 <b>NFT qo'shish</b>\n\nNFT ni botga qanday yuborasiz? Tanlang:\n\n"
            "👤 <b>Telegram orqali</b> — sovg'ani ombor akkauntiga oddiy sovg'a qilib yuborasiz (3 soniya).\n"
            "💎 <b>TON hamyon orqali</b> — NFT hamyoningizdan bot hamyoniga o'tkaziladi (blokcheyndagi NFT lar uchun).")


def choose_kb() -> InlineKeyboardMarkup:
    return _kb([[_b("👤 Telegram orqali", "nftadd:tg")], [_b("💎 TON hamyon orqali", "nftadd:ton")],
                [_b("⬅️ Orqaga", "m:main")]])


@router.callback_query(F.data == "nftadd:ton")
async def nftadd_ton(c: CallbackQuery, state: FSMContext):
    u = await guard(c)
    if not u:
        return
    await state.clear()
    await c.answer()
    mine = await user_wallet(u.tg_id)
    if not config.TON_WALLET:
        return await edit_or_send(c, "⏳ TON qabul qilish hali sozlanmagan.", back_kb())
    if mine:
        text = ("💎 <b>TON hamyon orqali qo'shish</b>\n\n"
                f"Sizning hamyoningiz: <code>{mine}</code>\n\n"
                f"NFT ni shu hamyondan <b>bot hamyoniga</b> yuboring:\n<code>{config.TON_WALLET}</code>\n\n"
                "Izoh (comment) shart emas. 1–2 daqiqada NFT «📦 Mening buyumlarim» da paydo bo'ladi.\n"
                "⚠️ Faqat shu hamyondan yuborilgan NFT sizga yoziladi.")
        kb = _kb([[_b("✏️ Hamyonni almashtirish", "nftadd:w")], [_b("📦 Mening buyumlarim", "m:items")],
                  [_b("⬅️ Orqaga", "m:nftadd")]])
        return await edit_or_send(c, text, kb)
    await state.set_state(Tw.addr)
    await edit_or_send(c, "💎 <b>TON hamyon orqali qo'shish</b>\n\nAvval NFT yuboradigan <b>TON hamyoningiz manzilini</b> "
                          "yozing (UQ… yoki EQ… bilan boshlanadi). Bot NFT egasini shu manzil bo'yicha taniydi.",
                       _kb([[_b("⬅️ Orqaga", "m:nftadd")]]))


@router.callback_query(F.data == "nftadd:w")
async def nftadd_w(c: CallbackQuery, state: FSMContext):
    if not await guard(c):
        return
    await state.set_state(Tw.addr)
    await c.answer()
    await edit_or_send(c, "Yangi TON hamyon manzilingizni yozing:", _kb([[_b("⬅️ Orqaga", "m:nftadd")]]))


@router.message(Tw.addr)
async def tw_addr(m: Message, state: FSMContext):
    u = await get_user(m.from_user.id)
    if not u or not u.phone or u.banned or u.frozen:
        await state.clear()
        return await m.answer("Avval /start bosing.")
    raw = to_raw(m.text or "")
    if not raw:
        return await m.answer("❌ Manzil noto'g'ri. UQ… yoki EQ… bilan boshlanadigan to'liq manzilni yozing.")
    owner = await get_str_setting(f"tonwr:{raw}", "")
    if owner and owner != str(u.tg_id):
        return await m.answer("❌ Bu hamyon boshqa foydalanuvchiga biriktirilgan.")
    await state.clear()
    await save_wallet(u.tg_id, raw)
    await m.answer("✅ Hamyon saqlandi.\n\n"
                   f"Endi NFT ni shu hamyondan bot hamyoniga yuboring:\n<code>{config.TON_WALLET}</code>",
                   reply_markup=_kb([[_b("📦 Mening buyumlarim", "m:items")], [_b("🏠 Bosh menyu", "m:main")]]))


# ------------------------------------------------------------------ TON kuzatuvchi
def _hdr() -> dict:
    k = os.getenv("TONAPI_KEY", "")
    return {"Authorization": f"Bearer {k}"} if k else {}


def slug_of(name: str) -> str | None:
    m = re.match(r"^(.*?)\s*#\s*(\d+)$", (name or "").strip())
    return f"{re.sub(r'[^A-Za-z0-9]', '', m.group(1))}-{m.group(2)}" if m else None


def attrs_of(meta: dict) -> dict:
    out = {}
    for a in meta.get("attributes") or []:
        key = {"model": "model", "backdrop": "backdrop", "symbol": "symbol"}.get(str(a.get("trait_type", "")).lower())
        if key:
            out[key], out[key + "_pct"] = str(a.get("value")), None
    return out


async def handle_nft(http, nft_addr: str, sender_raw: str):
    async with http.get(f"{TONAPI}/nfts/{nft_addr}") as r:
        if r.status != 200:
            return False
        item = await r.json()
    meta = item.get("metadata") or {}
    name = meta.get("name") or ""
    slug = slug_of(name)
    if not slug:
        return True   # Telegram sovg'asi emas — e'tibor bermaymiz
    title = f"{pretty(re.sub(r'[^A-Za-z0-9 ]', '', name.split('#')[0]).replace(' ', ''))} #{name.split('#')[-1].strip()}"
    owner = await get_str_setting(f"tonwr:{sender_raw}", "")
    note = None
    async with Session() as s:
        vg = await s.get(VaultGift, slug, with_for_update=True)
        if vg and vg.status in ("in", "system", "unknown"):
            return True   # allaqachon bor
        if not vg:
            vg = VaultGift(slug=slug)
            s.add(vg)
        vg.ogid, vg.tstars, vg.title, vg.sender_id, vg.item_id = "", 0, title, None, None
        vg.attrs = json.dumps(attrs_of(meta), ensure_ascii=False)
        u = (await s.execute(select(User).where(User.tg_id == int(owner)))).scalar_one_or_none() if owner else None
        if u:
            vg.sender_id = u.tg_id
            import profsell
            sold = await profsell.settle(s, u, vg, title)
            if sold is not None:
                note = "sold"
                from types import SimpleNamespace as _NS
                su = _NS(tg_id=u.tg_id, username=u.username)
            else:
                await give_item(s, u, vg)
                note = "ok"
        else:
            vg.status, note = "unknown", "unknown"
        await s.commit()
    if note == "sold":
        await profsell.notify_sold(su, title, slug, sold)
    elif note == "ok":
        try:
            await bot.send_message(int(owner), f"✅ TON orqali NFT qabul qilindi: <b>{html.escape(title)}</b>\n\n"
                                               "U «📦 Mening buyumlarim» bo'limida.",
                                   reply_markup=_kb([[_b("📦 Mening buyumlarim", "m:items")]]))
        except Exception:
            pass
        await notify_admins(f"📥 TON orqali NFT keldi: <b>{html.escape(title)}</b>\nEgasi: {owner}\nhttps://t.me/nft/{slug}")
    else:
        await notify_admins(f"⚠️ TON hamyonga NFT keldi, egasi noma'lum: <b>{html.escape(title)}</b>\n"
                            f"Yuboruvchi: <code>{sender_raw}</code>\nhttps://t.me/nft/{slug}\n"
                            f"Biriktirish: <code>/nftassign {slug} TG_ID</code>")
    return True


async def scan_once():
    if not config.TON_WALLET:
        return
    mine = to_raw(config.TON_WALLET)
    done = set((await get_str_setting("tonin_done", "")).split(",")) - {""}
    async with aiohttp.ClientSession(headers=_hdr(), timeout=aiohttp.ClientTimeout(total=20)) as http:
        async with http.get(f"{TONAPI}/accounts/{config.TON_WALLET}/events",
                            params={"limit": 30, "subject_only": "true"}) as r:
            if r.status != 200:
                raise RuntimeError(f"tonapi {r.status}")
            events = (await r.json()).get("events", [])
        for ev in reversed(events):
            eid = ev.get("event_id", "")
            if eid in done:
                continue
            ok = True
            for a in ev.get("actions", []):
                t = a.get("NftItemTransfer")
                if a.get("type") != "NftItemTransfer" or not t or a.get("status") != "ok":
                    continue
                if to_raw((t.get("recipient") or {}).get("address", "")) != mine:
                    continue
                try:
                    ok &= bool(await handle_nft(http, t.get("nft", ""), (t.get("sender") or {}).get("address", "")))
                except Exception:
                    log.exception("TON NFT qayta ishlanmadi")
                    ok = False
            if ok:
                done.add(eid)
    await set_setting("tonin_done", ",".join(list(done)[-200:]))


async def watcher():
    while True:
        try:
            await scan_once()
        except Exception as e:
            log.warning("TON hamyonni tekshirib bo'lmadi: %s", e)
        await asyncio.sleep(SCAN_EVERY)


# ------------------------------------------------------------------ valyutani o'chirish/yoqish
@router.message(Command("cur"))
async def cmd_cur(m: Message):
    """/cur — holat; /cur ton off — TON ni o'chirish; /cur ton on — yoqish (ton | stars | j)."""
    if not await is_admin(m.from_user):
        return
    p = (m.text or "").lower().split()[1:]
    if len(p) == 2 and p[0] in CUR_NAMES and p[1] in ("on", "off"):
        await set_setting(f"cur_off_{p[0]}", "1" if p[1] == "off" else "0")
    elif p:
        return await m.answer("Format: <code>/cur ton off</code> yoki <code>/cur ton on</code> (ton | stars | j)")
    off = await off_currencies()
    lines = [f"{'⛔ o\'chiq' if k in off else '✅ yoqiq'} — {name}" for k, name in CUR_NAMES.items()]
    await m.answer("💱 <b>Valyutalar</b>\n\n" + "\n".join(lines) +
                   "\n\nO'chirilgan valyuta Mini App va botda ko'rinmaydi, u bilan to'lov qabul qilinmaydi.\n"
                   "O'zgartirish: <code>/cur ton off</code> · <code>/cur ton on</code>")


@router.message(Command("links"))
async def cmd_links(m: Message):
    """/links channel https://t.me/kanal — Profil bo'limidagi «Ombor kanal»; /links chat https://t.me/chat — «Chatga kirish»."""
    if not await is_admin(m.from_user):
        return
    p = (m.text or "").split()[1:]
    if len(p) == 2 and p[0].lower() in ("channel", "kanal", "chat") and p[1].startswith(("https://t.me/", "http://t.me/", "t.me/")):
        key = "link_chat" if p[0].lower() == "chat" else "link_channel"
        await set_setting(key, p[1] if p[1].startswith("http") else "https://" + p[1])
        return await m.answer("✅ Saqlandi.")
    await m.answer("Format:\n<code>/links kanal https://t.me/kanal_nomi</code>\n<code>/links chat https://t.me/chat_nomi</code>\n\n"
                   f"Hozir: kanal — {await get_str_setting('link_channel', '—')}, chat — {await get_str_setting('link_chat', '—')}")
