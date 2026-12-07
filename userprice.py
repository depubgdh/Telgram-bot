"""Telegram'ning o'zidagi «Oxirgi narx» (sovg'a sahifasidagi jadval) ni o'qiydi.
Bu faqat oddiy akkaunt (MTProto) orqali mumkin — Bot API da yo'q. Shuning uchun Telethon va sizning akkauntingiz
sessiyasi ishlatiladi (make_session.py bilan bir marta yaratiladi). Sozlanmagan bo'lsa — /floor dagi qo'lda narx ishlaydi."""
import logging
import os
import time

from aiogram import Router
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import Message

from admins import is_admin
from bot import dp
from db import get_setting, get_str_setting, set_setting

log = logging.getLogger(__name__)
_client = None
_cache: dict[str, tuple[float, dict]] = {}
router = Router()
dp.include_router(router)


async def creds() -> tuple[str, str, str]:
    """Avval admin panelda (bot ichida) kiritilgan, bo'lmasa muhit o'zgaruvchilari."""
    i = await get_str_setting("tg_api_id", "") or os.getenv("TG_API_ID", "").strip()
    h = await get_str_setting("tg_api_hash", "") or os.getenv("TG_API_HASH", "").strip()
    s = await get_str_setting("tg_session", "") or os.getenv("TG_SESSION", "").strip()
    return i, h, s


async def enabled() -> bool:
    return all(await creds())


async def _get():
    global _client
    i, h, s = await creds()
    if _client is None:
        from telethon import TelegramClient
        from telethon.sessions import StringSession
        _client = TelegramClient(StringSession(s), int(i), h)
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
    if not await enabled():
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


async def quote(slug: str, title: str):
    """(oxirgi narx so'm, bot taklifi so'm, foiz) yoki None. Avval akkaunt orqali Telegram'dagi oxirgi narx,
    bo'lmasa admin /floor bilan kiritgan narx."""
    pct = int(await get_setting("buy_offer_pct"))
    last = None
    if await enabled():
        try:
            info = await last_price(slug)
            last = info and (info["last"] or info["value"] or info["floor"])
        except Exception as e:
            log.warning("Oxirgi narx olinmadi %s: %s", slug, e)
    if not last:
        import tonin
        off = await tonin.offer_for(title)
        if not off:
            return None
        last = int(off[0] * float(await get_setting("ton_uzs")))
    return int(last), offer(int(last), pct), pct


# ------------------------------------------------------------------ bot ichida akkauntni ulash (admin)
class Lg(StatesGroup):
    api_id = State()
    api_hash = State()
    phone = State()
    code = State()
    pwd = State()


_login: dict[int, dict] = {}


async def _drop(m: Message):
    try:
        await m.delete()     # maxfiy ma'lumot chatda qolmasin
    except Exception:
        pass


@router.message(Command("tgstatus"))
async def cmd_status(m: Message):
    if not await is_admin(m.from_user):
        return
    i, h, s = await creds()
    await m.answer(f"📈 Oxirgi narxni o'qish akkaunti: {'✅ ulangan' if (i and h and s) else '❌ ulanmagan'}\n"
                   f"api_id: {'bor' if i else 'yo`q'} · api_hash: {'bor' if h else 'yo`q'} · sessiya: {'bor' if s else 'yo`q'}\n\n"
                   "Ulash: /tglogin · O'chirish: /tglogout")


@router.message(Command("tglogout"))
async def cmd_logout(m: Message):
    global _client
    if not await is_admin(m.from_user):
        return
    for k in ("tg_api_id", "tg_api_hash", "tg_session"):
        await set_setting(k, "")
    _client = None
    await m.answer("🗑 Akkaunt sessiyasi o'chirildi.")


@router.message(Command("tglogin"))
async def cmd_login(m: Message, state: FSMContext):
    if not await is_admin(m.from_user):
        return
    await state.clear()
    await state.set_state(Lg.api_id)
    await m.answer("🔐 <b>Akkauntni ulash</b> (oxirgi narxni o'qish uchun)\n\n"
                   "1/5. https://my.telegram.org → «API development tools» dan <b>api_id</b> (raqam) ni yuboring.\n"
                   "Bekor qilish: /cancel")


@router.message(Command("cancel"), Lg.api_id)
@router.message(Command("cancel"), Lg.api_hash)
@router.message(Command("cancel"), Lg.phone)
@router.message(Command("cancel"), Lg.code)
@router.message(Command("cancel"), Lg.pwd)
async def lg_cancel(m: Message, state: FSMContext):
    await state.clear()
    c = _login.pop(m.from_user.id, {}).get("client")
    if c:
        await c.disconnect()
    await m.answer("Bekor qilindi.")


@router.message(Lg.api_id)
async def lg_id(m: Message, state: FSMContext):
    await _drop(m)
    t = (m.text or "").strip()
    if not t.isdigit():
        return await m.answer("api_id faqat raqam. Qayta yuboring.")
    await state.update_data(api_id=t)
    await state.set_state(Lg.api_hash)
    await m.answer("2/5. <b>api_hash</b> ni yuboring.")


@router.message(Lg.api_hash)
async def lg_hash(m: Message, state: FSMContext):
    await _drop(m)
    await state.update_data(api_hash=(m.text or "").strip())
    await state.set_state(Lg.phone)
    await m.answer("3/5. Telegram akkauntingiz telefon raqami (+998901234567):")


@router.message(Lg.phone)
async def lg_phone(m: Message, state: FSMContext):
    await _drop(m)
    d = await state.get_data()
    from telethon import TelegramClient
    from telethon.sessions import StringSession
    c = TelegramClient(StringSession(), int(d["api_id"]), d["api_hash"])
    try:
        await c.connect()
        sent = await c.send_code_request((m.text or "").strip())
    except Exception as e:
        await c.disconnect()
        await state.clear()
        return await m.answer(f"❌ Xato: {e}\nQaytadan: /tglogin")
    _login[m.from_user.id] = {"client": c, "phone": (m.text or "").strip(), "hash": sent.phone_code_hash}
    await state.set_state(Lg.code)
    await m.answer("4/5. Telegramga kelgan kodni yuboring, <b>raqamlar orasiga chiziqcha qo'yib</b>: <code>1-2-3-4-5</code>\n"
                   "(Telegram kodni oddiy yozsangiz bekor qilib qo'yishi mumkin.)")


@router.message(Lg.code)
async def lg_code(m: Message, state: FSMContext):
    await _drop(m)
    from telethon.errors import SessionPasswordNeededError
    st = _login.get(m.from_user.id)
    if not st:
        await state.clear()
        return await m.answer("Seans tugadi. Qaytadan: /tglogin")
    code = "".join(ch for ch in (m.text or "") if ch.isdigit())
    try:
        await st["client"].sign_in(st["phone"], code, phone_code_hash=st["hash"])
    except SessionPasswordNeededError:
        await state.set_state(Lg.pwd)
        return await m.answer("5/5. Akkauntingizda 2 bosqichli parol bor — uni yuboring:")
    except Exception as e:
        return await m.answer(f"❌ {e}\nKodni qayta yuboring (1-2-3-4-5) yoki /cancel.")
    await _finish(m, state)


@router.message(Lg.pwd)
async def lg_pwd(m: Message, state: FSMContext):
    await _drop(m)
    st = _login.get(m.from_user.id)
    try:
        await st["client"].sign_in(password=(m.text or "").strip())
    except Exception as e:
        return await m.answer(f"❌ {e}\nParolni qayta yuboring yoki /cancel.")
    await _finish(m, state)


async def _finish(m: Message, state: FSMContext):
    global _client
    d = await state.get_data()
    st = _login.pop(m.from_user.id)
    c = st["client"]
    await set_setting("tg_api_id", d["api_id"])
    await set_setting("tg_api_hash", d["api_hash"])
    await set_setting("tg_session", c.session.save())
    await c.disconnect()
    _client = None
    await state.clear()
    await m.answer("✅ Akkaunt ulandi. Endi «Sotish» da havola tashlansa, bot oxirgi narxni o'zi oladi va 70% taklif qiladi.")
