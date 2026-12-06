"""⭐ Telegram Stars va 💎 Telegram Premium sotish (Portals kabi): o'ziga yoki do'stiga (@username).

To'lov: TON, so'm yoki (Stars uchun) ichki ⭐ balans. Narxlar admin panelda (TON da) belgilanadi.
Premium — oluvchini bot ko'ra olsa, botning Stars balansidan avtomatik faollashtiriladi.
Qolgan hollarda buyurtma adminga keladi (✅ bajarildi / ❌ rad — pul qaytadi)."""
import html
import json
import logging
from decimal import ROUND_CEILING, Decimal

from aiogram import F, Router
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, Message

from admins import admin_ids
from bot import bot, dp, edit_or_send, fmt, fmt_ton, guard
from db import CUR_NAMES, cur_is_off, off_currencies, Request, Session, User, change_balance, get_setting, get_user
from gifts import lookup_profile, norm_username

log = logging.getLogger(__name__)
router = Router()
dp.include_router(router)

MONTHS = {3: "prem3_ton", 6: "prem6_ton", 12: "prem12_ton"}
PREM_LABEL = {3: "3 oy", 6: "6 oy", 12: "1 yil"}
PREM_STARS = {3: 1000, 6: 1500, 12: 2500}   # Telegram bot API narxi (botning Stars balansidan)
STAR_CHIPS = [50, 100, 250, 500, 1000, 2500]
STARS_MIN, STARS_MAX = 50, 100000
PAY_LABEL = {"ton": "💎 TON", "uzs": "🇺🇿 So'm", "stars": "⭐ Stars balans"}


class ShopError(Exception):
    pass


def _kb(rows) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=rows)


def _b(text: str, data: str) -> InlineKeyboardButton:
    return InlineKeyboardButton(text=text, callback_data=data)


def _ceil(x: Decimal, q: str = "0.01") -> Decimal:
    return x.quantize(Decimal(q), rounding=ROUND_CEILING)


async def quote(kind: str, qty: int) -> dict:
    """Narx: {"ton": Decimal, "uzs": int, "stars": int|None}."""
    ton_uzs = await get_setting("ton_uzs")
    if kind == "stars":
        if not STARS_MIN <= qty <= STARS_MAX:
            raise ShopError(f"Stars miqdori {STARS_MIN} dan {fmt(STARS_MAX)} gacha bo'lsin")
        raw = await get_setting("star_ton") * qty
        return {"ton": _ceil(raw), "uzs": int((raw * ton_uzs).to_integral_value(rounding=ROUND_CEILING)), "stars": qty}
    if kind == "premium":
        if qty not in MONTHS:
            raise ShopError("Muddat noto'g'ri")
        ton = await get_setting(MONTHS[qty])
        return {"ton": ton, "uzs": int((ton * ton_uzs).to_integral_value(rounding=ROUND_CEILING)), "stars": None}
    raise ShopError("Noto'g'ri tur")


async def prices() -> dict:
    """Mini App uchun narxlar."""
    return {"star_ton": float(await get_setting("star_ton")), "ton_uzs": float(await get_setting("ton_uzs")),
            "min": STARS_MIN, "max": STARS_MAX, "chips": STAR_CHIPS,
            "premium": [{"months": m, "label": PREM_LABEL[m], **{k: (float(v) if isinstance(v, Decimal) else v)
                                                                   for k, v in (await quote("premium", m)).items()}}
                        for m in MONTHS]}


def what(kind: str, qty: int) -> str:
    return f"⭐ {fmt(qty)} Stars" if kind == "stars" else f"💎 Telegram Premium — {PREM_LABEL.get(qty, qty)}"


async def place_order(u: User, kind: str, qty: int, username: str, pay: str) -> str:
    """Buyurtma: balansdan yechiladi, Premium imkon bo'lsa avtomatik, qolgani adminga."""
    uname = norm_username(username)
    if not uname:
        raise ShopError("Username noto'g'ri. Masalan: @durov (kamida 5 belgi)")
    q = await quote(kind, int(qty))
    pay = (pay or "").lower()
    if await cur_is_off(pay):
        raise ShopError(f"{CUR_NAMES.get(pay, pay)} bilan to'lash vaqtincha o'chirilgan")
    if pay == "ton":
        cur, amount = "TON", q["ton"]
    elif pay == "uzs":
        cur, amount = "UZS", Decimal(q["uzs"])
    elif pay == "stars" and kind == "stars":
        cur, amount = "STARS", Decimal(q["stars"])
    else:
        raise ShopError("To'lov usuli noto'g'ri")
    if amount <= 0:
        raise ShopError("Narx hali belgilanmagan")
    desc = f"{what(kind, qty)} → @{uname}"
    async with Session() as s:
        if not await change_balance(s, u.id, cur, -amount, "shop", note=desc):
            raise ShopError("Balansda mablag' yetarli emas. Hisobni to'ldiring")
        r = Request(user_id=u.id, kind="shop", method=kind, currency=cur, amount=amount, fee=Decimal(0),
                    details=json.dumps({"to": uname, "qty": int(qty)}))
        s.add(r)
        await s.commit()
    paid = f"{fmt_ton(amount)} TON" if cur == "TON" else (f"{fmt(amount)} so'm" if cur == "UZS" else f"{fmt(amount)} ⭐")

    if kind == "premium":   # avtomatik: oluvchini bot ko'ra olsa
        try:
            info = await lookup_profile(uname)
            if info["found"] and info["tg_id"]:
                ok = await bot.gift_premium_subscription(user_id=info["tg_id"], month_count=int(qty),
                                                         star_count=PREM_STARS[int(qty)])
                if ok:
                    async with Session() as s:
                        rr = await s.get(Request, r.id)
                        rr.status = "approved"
                        await s.commit()
                    await _admins(f"💎 Premium avtomatik berildi #{r.id}: {html.escape(desc)}\n"
                                  f"Xaridor: {u.tg_id} @{u.username or '-'} · {paid}")
                    return f"✅ {what(kind, qty)} @{uname} uchun faollashtirildi!"
        except Exception as e:
            log.info("Premium avtomatik berilmadi (#%s): %s", r.id, e)

    kb = _kb([[InlineKeyboardButton(text=f"👤 @{uname}", url=f"https://t.me/{uname}")],
              [_b("✅ Bajarildi", f"ad:ok:{r.id}"), _b("❌ Rad (pul qaytadi)", f"ad:no:{r.id}")]])
    await _admins(f"🛍 <b>Stars / Premium buyurtma #{r.id}</b>\n{html.escape(desc)}\n"
                  f"👤 Xaridor: {u.tg_id} @{u.username or '-'} {u.phone or ''}\n💰 To'landi: {paid}\n\n"
                  "Fragment orqali yuboring va «✅ Bajarildi» ni bosing.", kb)
    return f"✅ Buyurtma #{r.id} qabul qilindi: {what(kind, qty)} → @{uname}. Bajarilgach xabar keladi."


async def _admins(text: str, kb=None):
    for a in await admin_ids():
        try:
            await bot.send_message(a, text, reply_markup=kb)
        except Exception:
            pass


# ------------------------------------------------------------------ bot oqimi
class Sh(StatesGroup):
    qty = State()
    to = State()


@router.callback_query(F.data == "m:stars")
async def m_stars(c: CallbackQuery, state: FSMContext):
    if not await guard(c):
        return
    await state.clear()
    await c.answer()
    star = await get_setting("star_ton")
    text = ("⭐ <b>Telegram Stars va Premium</b>\nO'zingizga yoki do'stlaringizga sotib oling.\n\n"
            f"⭐ 1 Star = {fmt_ton(star)} TON\n"
            + "\n".join(f"💎 Premium {PREM_LABEL[m]} = {fmt_ton(await get_setting(k))} TON" for m, k in MONTHS.items())
            + "\n\nTo'lov: TON, so'm yoki ⭐ balans (Stars uchun).")
    await edit_or_send(c, text, _kb([[_b("⭐ Stars sotib olish", "sh:s"), _b("💎 Premium", "sh:p")],
                                     [_b("⬅️ Orqaga", "m:main")]]))


@router.callback_query(F.data == "sh:s")
async def sh_stars(c: CallbackQuery, state: FSMContext):
    if not await guard(c):
        return
    await state.set_state(Sh.qty)
    await state.update_data(kind="stars")
    await c.answer()
    chips = [_b(f"⭐ {fmt(x)}", f"sh:q:{x}") for x in STAR_CHIPS]
    await edit_or_send(c, f"⭐ <b>Telegram Stars</b>\nMiqdorni tanlang yoki yozing ({STARS_MIN} dan {fmt(STARS_MAX)} gacha):",
                       _kb([chips[:3], chips[3:], [_b("⬅️ Orqaga", "m:stars")]]))


@router.callback_query(F.data == "sh:p")
async def sh_prem(c: CallbackQuery, state: FSMContext):
    if not await guard(c):
        return
    await state.clear()
    await state.update_data(kind="premium")
    await c.answer()
    rows = []
    for m in MONTHS:
        q = await quote("premium", m)
        rows.append([_b(f"💎 {PREM_LABEL[m]} — {fmt_ton(q['ton'])} TON", f"sh:q:{m}")])
    rows.append([_b("⬅️ Orqaga", "m:stars")])
    await edit_or_send(c, "💎 <b>Telegram Premium</b>\nMuddatni tanlang:", _kb(rows))


async def ask_to(target, state: FSMContext, u: User):
    await state.set_state(Sh.to)
    d = await state.get_data()
    rows = []
    if u.username:
        rows.append([_b(f"👤 O'zimga (@{u.username})", "sh:me")])
    rows.append([_b("⬅️ Orqaga", "m:stars")])
    text = (f"{what(d['kind'], d['qty'])}\n\nKimga? Telegram <b>@username</b> yozing yoki «O'zimga» ni bosing:"
            + ("" if u.username else "\n\n⚠️ Sizda username yo'q — o'zingizga olish uchun Telegram sozlamalarida username qo'ying."))
    if isinstance(target, CallbackQuery):
        await edit_or_send(target, text, _kb(rows))
    else:
        await target.answer(text, reply_markup=_kb(rows))


@router.callback_query(F.data.startswith("sh:q:"))
async def sh_qty(c: CallbackQuery, state: FSMContext):
    u = await guard(c)
    if not u:
        return
    d = await state.get_data()
    if d.get("kind") not in ("stars", "premium"):
        return await c.answer("Qaytadan boshlang", show_alert=True)
    await state.update_data(qty=int(c.data.split(":")[2]))
    await c.answer()
    await ask_to(c, state, u)


@router.message(Sh.qty)
async def sh_qty_text(m: Message, state: FSMContext):
    u = await get_user(m.from_user.id)
    if not u or not u.phone or u.banned or u.frozen:
        await state.clear()
        return await m.answer("Avval /start bosing.")
    t = (m.text or "").replace(" ", "")
    if not t.isdigit() or not STARS_MIN <= int(t) <= STARS_MAX:
        return await m.answer(f"{STARS_MIN} dan {fmt(STARS_MAX)} gacha butun son yozing:")
    await state.update_data(qty=int(t))
    await ask_to(m, state, u)


async def ask_pay(target, state: FSMContext, u: User):
    d = await state.get_data()
    try:
        q = await quote(d["kind"], d["qty"])
    except ShopError as e:
        await state.clear()
        return await (target.message if isinstance(target, CallbackQuery) else target).answer(f"❌ {e}")
    await state.set_state(None)
    off = await off_currencies()
    rows = [] if "ton" in off else [[_b(f"💎 TON — {fmt_ton(q['ton'])} (bor: {fmt_ton(u.ton)})", "sh:pay:ton")]]
    rows.append([_b(f"🇺🇿 So'm — {fmt(q['uzs'])} (bor: {fmt(u.uzs)})", "sh:pay:uzs")])
    if q["stars"] and "stars" not in off:
        rows.append([_b(f"⭐ Stars balans — {fmt(q['stars'])} (bor: {fmt(u.stars)})", "sh:pay:stars")])
    rows.append([_b("❌ Bekor qilish", "m:stars")])
    text = f"{what(d['kind'], d['qty'])}\nKimga: <b>@{html.escape(d['to'])}</b>\n\nQanday to'laysiz?"
    if isinstance(target, CallbackQuery):
        await edit_or_send(target, text, _kb(rows))
    else:
        await target.answer(text, reply_markup=_kb(rows))


@router.callback_query(F.data == "sh:me")
async def sh_me(c: CallbackQuery, state: FSMContext):
    u = await guard(c)
    if not u:
        return
    if not u.username or not (await state.get_data()).get("qty"):
        return await c.answer("Qaytadan boshlang", show_alert=True)
    await state.update_data(to=u.username)
    await c.answer()
    await ask_pay(c, state, u)


@router.message(Sh.to)
async def sh_to(m: Message, state: FSMContext):
    u = await get_user(m.from_user.id)
    if not u or not u.phone or u.banned or u.frozen:
        await state.clear()
        return await m.answer("Avval /start bosing.")
    uname = norm_username(m.text)
    if not uname:
        return await m.answer("Username noto'g'ri. Masalan: <code>@durov</code>. Qayta yozing:")
    await state.update_data(to=uname)
    await ask_pay(m, state, u)


@router.callback_query(F.data.startswith("sh:pay:"))
async def sh_pay(c: CallbackQuery, state: FSMContext):
    if not await guard(c):
        return
    d = await state.get_data()
    if not d.get("to") or not d.get("qty"):
        return await c.answer("Qaytadan boshlang", show_alert=True)
    pay = c.data.split(":")[2]
    q = await quote(d["kind"], d["qty"])
    price = {"ton": f"{fmt_ton(q['ton'])} TON", "uzs": f"{fmt(q['uzs'])} so'm", "stars": f"{fmt(q['stars'] or 0)} ⭐"}[pay]
    await state.update_data(pay=pay)
    await c.answer()
    await edit_or_send(c, f"🧾 <b>Tasdiqlash</b>\n\n{what(d['kind'], d['qty'])}\nKimga: <b>@{html.escape(d['to'])}</b>\n"
                          f"To'lov: <b>{price}</b>\n\n📜 Shartlar: username to'g'riligi uchun o'zingiz javobgarsiz; "
                          "bajarilgan buyurtma qaytarilmaydi.",
                       _kb([[_b("✅ Shartlarga roziman — sotib olish", "sh:go")], [_b("❌ Bekor qilish", "m:stars")]]))


@router.callback_query(F.data == "sh:go")
async def sh_go(c: CallbackQuery, state: FSMContext):
    u = await guard(c)
    if not u:
        return
    d = await state.get_data()
    if not d.get("pay"):
        return await c.answer("Qaytadan boshlang", show_alert=True)
    await state.clear()
    try:
        msg = await place_order(u, d["kind"], d["qty"], d["to"], d["pay"])
    except ShopError as e:
        return await c.answer(f"❌ {e}", show_alert=True)
    await c.answer("✅")
    await edit_or_send(c, msg, _kb([[_b("⭐ Yana sotib olish", "m:stars")], [_b("🏠 Bosh menyu", "m:main")]]))
