"""NFT ombori (Portals kabi): foydalanuvchi NFT sovg'asini omborga — Telegram Business orqali botga
ulangan akkauntga — yuboradi. Bot uni o'zi topadi va egasining «Mening buyumlarim» bo'limiga qo'shadi.
Shundan keyin NFT ni cheklovsiz (0% komissiya) sotuvga qo'yish yoki chiqarib olish (0.45 TON) mumkin.

Sozlash (bir marta, admin): Telegram → Sozlamalar → Telegram Business → Chatbotlar → botni ulang va
«Sovg'alar va Stars ni ko'rish», «Sovg'alarni o'tkazish», «Stars ni o'tkazish» ruxsatlarini yoqing."""
import asyncio
import html
import json
import logging
import re

from aiogram import F, Router
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import (BusinessConnection, CallbackQuery, InlineKeyboardButton,
                           InlineKeyboardMarkup, Message)
from sqlalchemy import select

import config
from admins import admin_ids, check_admin, is_admin
from bot import back_kb, bot, dp, edit_or_send, fmt, fmt_ton, guard
from db import (off_currencies, Nft, Session, User, UserItem, VaultGift, get_setting,
                get_str_setting, get_user, set_setting)

log = logging.getLogger(__name__)
router = Router()
dp.include_router(router)
SCAN_EVERY = 25   # soniya: ombor shuncha vaqtda bir tekshiriladi


def _kb(rows) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=rows)


def _b(text: str, data: str) -> InlineKeyboardButton:
    return InlineKeyboardButton(text=text, callback_data=data)


async def notify_admins(text: str, markup=None):
    for a in await admin_ids():
        try:
            await bot.send_message(a, text, reply_markup=markup)
        except Exception:
            pass


# ------------------------------------------------------------------ ombor holati
async def vault_conn() -> str:
    """Business ulanish ID si (bo'sh bo'lsa — ombor ulanmagan)."""
    return await get_str_setting("biz_conn", "")


async def vault_username() -> str:
    return config.VAULT_USERNAME or await get_str_setting("biz_user", "")


async def vault_info() -> dict:
    return {"ready": bool(await vault_conn()), "username": await vault_username(),
            "fee_ton": fmt_ton(await get_setting("nft_wd_fee_ton"))}


@router.business_connection()
async def on_business_connection(bc: BusinessConnection):
    """Admin o'z akkauntini botga Telegram Business orqali ulasa — shu akkaunt NFT omboriga aylanadi."""
    if not await check_admin(bc.user.id, bc.user.username):
        log.warning("Admin bo'lmagan akkaunt business ulanishga urindi: %s", bc.user.id)
        return
    if not bc.is_enabled:
        if await vault_conn() == bc.id:
            await set_setting("biz_conn", "")
            await notify_admins("⚠️ NFT ombori uzildi (Business ulanish o'chirildi). Yangi NFT qabul qilinmaydi.")
        return
    await set_setting("biz_conn", bc.id)
    await set_setting("biz_user", bc.user.username or "")
    await set_setting("biz_uid", str(bc.user.id))
    r = bc.rights
    missing = []
    if not (r and r.can_view_gifts_and_stars):
        missing.append("Sovg'alar va Stars ni ko'rish")
    if not (r and r.can_transfer_and_upgrade_gifts):
        missing.append("Sovg'alarni o'tkazish")
    if not (r and r.can_transfer_stars):
        missing.append("Stars ni o'tkazish (pullik o'tkazmalar uchun)")
    text = f"✅ NFT ombori ulandi: @{bc.user.username or bc.user.id}\nFoydalanuvchilar NFT ni shu akkauntga yuboradi."
    if missing:
        text += "\n\n⚠️ Quyidagi ruxsatlarni yoqing (Business → Chatbotlar → bot):\n• " + "\n• ".join(missing)
    await notify_admins(text)
    asyncio.create_task(scan_safe())


# ------------------------------------------------------------------ sovg'alarni topish
def pretty(name: str) -> str:
    return re.sub(r"(?<!^)(?=[A-Z])", " ", name or "")


def gift_attrs(g) -> dict:
    out = {}
    for key, part in (("model", g.model), ("backdrop", g.backdrop), ("symbol", g.symbol)):
        if part:
            pm = getattr(part, "rarity_per_mille", None)
            out[key] = part.name
            out[key + "_pct"] = f"{pm / 10:g}%" if pm else None
    return out


def card_text(title: str, attrs: dict) -> str:
    lines = [f"🎁 <b>{html.escape(title)}</b>", ""]
    for label, key in (("Model", "model"), ("Orqa fon", "backdrop"), ("Belgi", "symbol")):
        if attrs.get(key):
            line = f"▫️ {label}: <b>{html.escape(attrs[key])}</b>"
            if attrs.get(key + "_pct"):
                line += f"  <i>{html.escape(attrs[key + '_pct'])}</i>"
            lines.append(line)
    return "\n".join(lines)


async def give_item(s, user: User, vg: VaultGift) -> UserItem:
    """Ombordagi sovg'ani foydalanuvchining buyumiga aylantiradi (sessiya ichida)."""
    attrs = json.loads(vg.attrs or "{}")
    it = UserItem(user_id=user.id, nft_id=None, title=vg.title, card_text=card_text(vg.title, attrs),
                  photo_file_id=None, media="photo", paid="➕ Omborga qo'shilgan",
                  link=f"https://t.me/nft/{vg.slug}", slug=vg.slug, gift_status="owned")
    s.add(it)
    await s.flush()
    vg.item_id, vg.status = it.id, "in"
    return it


async def register_gift(g, first_run: bool):
    """Bitta noyob sovg'ani ro'yxatga oladi. first_run — ombor endi ulangan: avvaldan turgan sovg'alar
    hech kimga yozilmaydi (admin /nftassign bilan biriktiradi)."""
    gift = g.gift
    slug = gift.name
    title = " ".join(f"{pretty(gift.base_name)} #{gift.number}".split())
    sender = g.sender_user
    note = None
    async with Session() as s:
        vg = await s.get(VaultGift, slug, with_for_update=True)
        if vg and vg.status in ("in", "system", "unknown"):
            if vg.ogid != g.owned_gift_id or vg.tstars != (g.transfer_star_count or 0):
                vg.ogid, vg.tstars = g.owned_gift_id, g.transfer_star_count or 0
                await s.commit()
            return
        if not vg:
            vg = VaultGift(slug=slug)
            s.add(vg)
        vg.ogid, vg.tstars, vg.title = g.owned_gift_id, g.transfer_star_count or 0, title
        vg.attrs = json.dumps(gift_attrs(gift), ensure_ascii=False)
        vg.sender_id, vg.item_id = (sender.id if sender else None), None
        if first_run:
            vg.status = "system"
        elif not sender or sender.is_bot:
            vg.status = "unknown"
            note = "unknown"
        else:
            await s.flush()
            u = (await s.execute(select(User).where(User.tg_id == sender.id))).scalar_one_or_none()
            if not u:
                u = User(tg_id=sender.id, username=sender.username)
                s.add(u)
                await s.flush()
            import profsell
            sold = await profsell.settle(s, u, vg, title)
            if sold is not None:
                note = "sold"
                from types import SimpleNamespace as _NS
                su = _NS(tg_id=u.tg_id, username=u.username)
            else:
                await give_item(s, u, vg)
                note = "ok"
        await s.commit()
    if note == "sold":
        await profsell.notify_sold(su, title, slug, sold)
    if note == "ok":
        try:
            await bot.send_message(sender.id, f"✅ NFT omborga qabul qilindi: <b>{html.escape(title)}</b>\n\n"
                                              "U «📦 Mening buyumlarim» bo'limida. Endi uni sotuvga qo'yishingiz "
                                              "yoki istalgan payt chiqarib olishingiz mumkin.",
                                   reply_markup=_kb([[_b("📦 Mening buyumlarim", "m:items")]]))
        except Exception:
            pass
        await notify_admins(f"📥 Omborga NFT keldi: <b>{html.escape(title)}</b>\n"
                            f"Egasi: {sender.id} @{sender.username or '-'}\nhttps://t.me/nft/{slug}")
    elif note == "unknown":
        await notify_admins(f"⚠️ Yuboruvchisi yashirin NFT keldi: <b>{html.escape(title)}</b>\nhttps://t.me/nft/{slug}\n\n"
                            f"Egasiga biriktirish: <code>/nftassign {slug} TG_ID</code>")


_scan_lock = asyncio.Lock()


async def scan_once():
    bc = await vault_conn()
    if not bc:
        return
    async with _scan_lock:
        first = not await get_str_setting("vault_init", "")
        offset, gifts = None, []
        while True:
            res = await bot.get_business_account_gifts(bc, offset=offset, limit=100)
            gifts += [g for g in res.gifts if g.type == "unique"]
            offset = res.next_offset
            if not offset:
                break
        for g in gifts:
            try:
                await register_gift(g, first)
            except Exception:
                log.exception("sovg'a ro'yxatga olinmadi: %s", getattr(g.gift, "name", "?"))
        if first:
            await set_setting("vault_init", "1")
            if gifts:
                await notify_admins(f"ℹ️ Omborda avvaldan {len(gifts)} ta NFT bor edi — ular hech kimga yozilmadi.\n"
                                    "O'zingizga yoki boshqaga biriktirish: <code>/nftassign SLUG TG_ID</code>\n"
                                    "Ro'yxat: /vault")


async def scan_safe():
    try:
        await scan_once()
    except Exception as e:
        log.warning("NFT omborini tekshirib bo'lmadi: %s", e)


async def watcher():
    """main.py ishga tushiradi: omborni har SCAN_EVERY soniyada tekshiradi."""
    while True:
        await scan_safe()
        await asyncio.sleep(SCAN_EVERY)


# ------------------------------------------------------------------ sotuvga qo'yish (cheklovsiz, 0%)
class VaultError(Exception):
    pass


async def list_item(user: User, item_id: int, price_uzs: int) -> str:
    if price_uzs <= 0 or price_uzs > 10_000_000_000:
        raise VaultError("Narx noto'g'ri")
    async with Session() as s:
        it = await s.get(UserItem, item_id, with_for_update=True)
        if not it or it.user_id != user.id:
            raise VaultError("Buyum topilmadi")
        if it.gift_status != "owned":
            raise VaultError("Bu NFT chiqarib olinmoqda yoki yuborilgan")
        n = await s.get(Nft, it.listing_nft_id) if it.listing_nft_id else None
        if n and n.active and n.seller_item_id == it.id:
            n.price_uzs = price_uzs
            await s.commit()
            return f"✅ Narx yangilandi: {fmt(price_uzs)} so'm"
        attrs = {}
        if it.slug:
            vg = await s.get(VaultGift, it.slug)
            attrs = json.loads(vg.attrs or "{}") if vg else {}
        elif it.nft_id:
            src = await s.get(Nft, it.nft_id)
            if src:
                attrs = {k: getattr(src, k) for k in ("model", "model_pct", "backdrop", "backdrop_pct", "symbol", "symbol_pct")}
        n = Nft(title=it.title, price_uzs=price_uzs, price_stars=0, photo_file_id=it.photo_file_id,
                media=it.media or "photo", link=it.link, stock=1, active=True, seller_item_id=it.id,
                **{k: v for k, v in attrs.items() if k in ("model", "model_pct", "backdrop", "backdrop_pct", "symbol", "symbol_pct")})
        s.add(n)
        await s.flush()
        it.listing_nft_id = n.id
        await s.commit()
    return f"✅ Sotuvga qo'yildi: {fmt(price_uzs)} so'm. Sotilganda pul darhol balansingizga tushadi (0% komissiya)."


async def unlist_item(user: User, item_id: int) -> str:
    async with Session() as s:
        it = await s.get(UserItem, item_id, with_for_update=True)
        if not it or it.user_id != user.id:
            raise VaultError("Buyum topilmadi")
        if it.listing_nft_id:
            n = await s.get(Nft, it.listing_nft_id, with_for_update=True)
            if n and n.seller_item_id == it.id:
                n.active = False
            it.listing_nft_id = None
            await s.commit()
    return "✅ Sotuvdan olindi."


async def listing_price(it: UserItem) -> int | None:
    """Buyum sotuvda bo'lsa — narxi (so'm), aks holda None."""
    if not it.listing_nft_id:
        return None
    async with Session() as s:
        n = await s.get(Nft, it.listing_nft_id)
    return int(n.price_uzs) if n and n.active and n.seller_item_id == it.id else None


# ------------------------------------------------------------------ bot: «NFT qo'shish»
async def add_text() -> tuple[str, InlineKeyboardMarkup]:
    """Telegram orqali yuborish yo'riqnomasi."""
    v = await vault_info()
    if not v["ready"] or not v["username"]:
        return ("🎁 <b>NFT qo'shish</b>\n\n⏳ NFT ombori hali ulanmagan. Admin sozlab bo'lgach shu yerda ko'rinadi.",
                back_kb())
    text = ("🎁 <b>NFT qo'shish</b>\n\n"
            f"1️⃣ NFT sovg'angizni shu akkauntga yuboring: <b>@{html.escape(v['username'])}</b>\n"
            "2️⃣ Yuborishda «Ismimni yashirish» ni <b>yoqmang</b> — bot sizni shu orqali taniydi.\n"
            "3️⃣ 1 daqiqa ichida NFT «📦 Mening buyumlarim» da paydo bo'ladi.\n\n"
            "🔒 NFT ombor akkauntida xavfsiz saqlanadi — yo'qolmaydi.\n"
            "💰 Sotuvga qo'yish: cheklovsiz, 0% komissiya.\n"
            f"📤 Chiqarib olish: har bir NFT uchun {v['fee_ton']} TON.")
    kb = _kb([[InlineKeyboardButton(text=f"🎁 @{v['username']} ga yuborish", url=f"https://t.me/{v['username']}")],
              [_b("📦 Mening buyumlarim", "m:items")], [_b("⬅️ Orqaga", "m:nftadd")]])
    return text, kb


@router.callback_query(F.data == "m:nftadd")
async def m_nftadd(c: CallbackQuery, state: FSMContext):
    """«NFT qo'shish»: avval yuborish yo'lini tanlatadi (Telegram yoki TON hamyon)."""
    if not await guard(c):
        return
    await state.clear()
    import tonin
    await c.answer()
    await edit_or_send(c, tonin.choose_text(), tonin.choose_kb())


@router.callback_query(F.data == "nftadd:tg")
async def nftadd_tg(c: CallbackQuery, state: FSMContext):
    if not await guard(c):
        return
    await state.clear()
    text, kb = await add_text()
    await c.answer()
    await edit_or_send(c, text, kb)


# ------------------------------------------------------------------ bot: sotuvga qo'yish / olish
class Sl(StatesGroup):
    price = State()


async def offer_panel(iid: int, u: User):
    """Sotish oynasi matni + tugmalari: oxirgi narx, botning taklifi, bozorga qo'yish."""
    import tonin
    async with Session() as s:
        it = await s.get(UserItem, iid)
    if not it or it.user_id != u.id:
        return None
    off = await tonin.offer_for(it.title)
    rate = await get_setting("ton_uzs")
    lines = [f"💰 <b>{html.escape(it.title)}</b> — sotish\n"]
    rows = []
    if off and it.gift_status == "owned" and it.slug:
        floor, mine, pct = off
        fu, mu = int(floor * float(rate)), int(mine * float(rate))
        lines.append(f"📈 Oxirgi narx: <b>~{fmt(fu)} so'm</b>\n"
                     f"🤖 Bot taklifi ({pct}%): <b>{fmt(mu)} so'm</b> — darhol balansingizga tushadi.\n")
        rows.append([_b(f"⚡ Botga hozir sotish — {fmt(mu)} so'm", f"vl:bot:{iid}")])
    elif not off:
        lines.append("📈 Bu kolleksiya uchun oxirgi narx hali kiritilmagan — bot taklifi yo'q.\n")
    lines.append("🏷 Yoki o'z narxingizda bozorga qo'ying (0% komissiya, narxni so'mda yozasiz).")
    rows.append([_b("🏷 Bozorga qo'yish", f"vl:mk:{iid}")])
    rows.append([_b("⬅️ Orqaga", f"itm:v:{iid}")])
    return "\n".join(lines), _kb(rows)


@router.callback_query(F.data.startswith("vl:sell:"))
async def vl_sell(c: CallbackQuery, state: FSMContext):
    u = await guard(c)
    if not u:
        return
    await state.clear()
    iid = int(c.data.split(":")[2])
    res = await offer_panel(iid, u)
    if not res:
        return await c.answer("Buyum topilmadi", show_alert=True)
    await c.answer()
    await edit_or_send(c, *res)


@router.callback_query(F.data.startswith("vl:mk:"))
async def vl_market(c: CallbackQuery, state: FSMContext):
    u = await guard(c)
    if not u:
        return
    iid = int(c.data.split(":")[2])
    await state.set_state(Sl.price)
    await state.update_data(iid=iid)
    await c.answer()
    rate = await get_setting("ton_uzs")
    await edit_or_send(c, "💰 <b>Bozorga qo'yish</b>\n\nNarxni <b>so'mda</b> yozing (masalan: <code>350000</code>).\n"
                          f"Xaridor so'm, J🧧 yoki TON da to'lashi mumkin (1 TON = {fmt(rate)} so'm).\n"
                          "Cheklov yo'q, komissiya 0% — pul to'liq sizga tushadi.", _kb([[_b("⬅️ Orqaga", f"vl:sell:{iid}")]]))


class BotSaleError(Exception):
    pass


async def sell_to_bot(user: User, item_id: int) -> tuple[str, float]:
    """NFT ni botga oxirgi narxning admin belgilagan foiziga sotadi: TON balansga tushadi, NFT ombor egasizga o'tadi."""
    import tonin
    from decimal import Decimal
    from db import change_balance, cur_is_off
    async with Session() as s:
        it = await s.get(UserItem, item_id, with_for_update=True)
        if not it or it.user_id != user.id:
            raise BotSaleError("Buyum topilmadi")
        if it.gift_status != "owned" or not it.slug:
            raise BotSaleError("Bu NFT ni botga sotib bo'lmaydi")
        vg = await s.get(VaultGift, it.slug, with_for_update=True)
        if not vg or vg.status != "in" or vg.item_id != it.id:
            raise BotSaleError("NFT omborda topilmadi")
        off = await tonin.offer_for(it.title)
        if not off:
            raise BotSaleError("Bu kolleksiya uchun taklif narxi yo'q")
        amount = Decimal(int(off[1] * float(await get_setting("ton_uzs"))))
        if it.listing_nft_id:
            n = await s.get(Nft, it.listing_nft_id, with_for_update=True)
            if n and n.seller_item_id == it.id:
                n.active = False
            it.listing_nft_id = None
        it.gift_status = "sold"
        vg.status, vg.item_id = "system", None
        await change_balance(s, user.id, "UZS", amount, "nft_sell_bot", note=f"{it.title} → bot")
        await s.commit()
    await notify_admins(f"🤝 Botga sotildi: <b>{html.escape(it.title)}</b> — {fmt(amount)} so'm\n"
                        f"Sotuvchi: {user.tg_id} @{user.username or '-'}\nhttps://t.me/nft/{it.slug}")
    return it.title, float(amount)


@router.callback_query(F.data.startswith("vl:bot:"))
async def vl_bot(c: CallbackQuery):
    u = await guard(c)
    if not u:
        return
    iid = int(c.data.split(":")[2])
    try:
        title, amt = await sell_to_bot(u, iid)
    except BotSaleError as e:
        return await c.answer(str(e), show_alert=True)
    await c.answer("✅ Sotildi", show_alert=True)
    await edit_or_send(c, f"✅ <b>{html.escape(title)}</b> botga sotildi.\n💰 Balansingizga <b>{fmt(amt)} so'm</b> tushdi.",
                       _kb([[_b("📦 Mening buyumlarim", "m:items")], [_b("🏠 Bosh menyu", "m:main")]]))


@router.message(Sl.price)
async def vl_price(m: Message, state: FSMContext):
    u = await get_user(m.from_user.id)
    if not u or not u.phone or u.banned or u.frozen:
        await state.clear()
        return await m.answer("Avval /start bosing.")
    raw = re.sub(r"[\s_.,']", "", m.text or "")
    if not raw.isdigit() or int(raw) <= 0:
        return await m.answer("Narxni so'mda, faqat raqam bilan yozing. Masalan: <code>350000</code>")
    iid = (await state.get_data()).get("iid")
    await state.clear()
    try:
        msg = await list_item(u, int(iid), int(raw))
    except VaultError as e:
        return await m.answer(f"❌ {e}")
    await m.answer(msg, reply_markup=_kb([[_b("🎁 Buyumga qaytish", f"itm:v:{iid}")], [_b("🏠 Bosh menyu", "m:main")]]))


@router.callback_query(F.data.startswith("vl:unl:"))
async def vl_unlist(c: CallbackQuery):
    u = await guard(c)
    if not u:
        return
    iid = int(c.data.split(":")[2])
    try:
        msg = await unlist_item(u, iid)
    except VaultError as e:
        return await c.answer(str(e), show_alert=True)
    await c.answer(msg, show_alert=True)
    await edit_or_send(c, msg, _kb([[_b("🎁 Buyumga qaytish", f"itm:v:{iid}")]]))


# ------------------------------------------------------------------ admin buyruqlari
@router.message(Command("vault"))
async def cmd_vault(m: Message):
    if not await is_admin(m.from_user):
        return
    async with Session() as s:
        rows = (await s.execute(select(VaultGift).where(VaultGift.status != "out").order_by(VaultGift.created_at))).scalars().all()
    v = await vault_info()
    head = (f"🏦 <b>NFT ombori</b>: {'@' + v['username'] if v['ready'] else '❌ ulanmagan'}\n"
            f"Chiqarish komissiyasi: {v['fee_ton']} TON\n\n")
    if not rows:
        return await m.answer(head + "Omborda NFT yo'q.")
    lab = {"in": "👤", "system": "🏦 egasiz", "unknown": "❓ yashirin"}
    lines = [f"{lab.get(g.status, g.status)} <code>{g.slug}</code> — {html.escape(g.title)}" for g in rows[:60]]
    await m.answer(head + "\n".join(lines) + "\n\nBiriktirish: <code>/nftassign SLUG TG_ID</code>")


@router.message(Command("nftassign"))
async def cmd_assign(m: Message):
    """/nftassign PlushPepe-123 6942515055 — egasiz NFT ni foydalanuvchiga biriktiradi."""
    if not await is_admin(m.from_user):
        return
    p = (m.text or "").split()
    if len(p) != 3 or not p[2].isdigit():
        return await m.answer("Format: <code>/nftassign SLUG TG_ID</code>")
    slug = p[1].replace("https://t.me/nft/", "").replace("t.me/nft/", "")
    tg_id = int(p[2])
    async with Session() as s:
        vg = await s.get(VaultGift, slug, with_for_update=True)
        if not vg or vg.status not in ("system", "unknown"):
            return await m.answer("Bunday egasiz NFT omborda topilmadi (/vault).")
        u = (await s.execute(select(User).where(User.tg_id == tg_id))).scalar_one_or_none()
        if not u:
            return await m.answer("Bu foydalanuvchi botga hali /start bosmagan.")
        await give_item(s, u, vg)
        title = vg.title
        await s.commit()
    await m.answer(f"✅ {html.escape(title)} → {tg_id}")
    try:
        await bot.send_message(tg_id, f"🎁 Sizga NFT biriktirildi: <b>{html.escape(title)}</b>\n«📦 Mening buyumlarim» ni oching.")
    except Exception:
        pass
