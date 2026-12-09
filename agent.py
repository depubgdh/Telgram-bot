"""Shaxsiy akkaunt uchun AI yordamchi (GPT): egasi uxlayotganda botlar haqidagi savollarga javob beradi.
Telethon sessiyasi (/tglogin) orqali ishlaydi. Faqat shaxsiy chatlarda; botlarga aloqasiz xabarlarga JAVOB BERMAYDI."""
import asyncio
import html
import json
import logging
import time
import types

import httpx
from aiogram import Router
from aiogram.filters import Command, CommandObject
from aiogram.types import Message
from sqlalchemy import func, select

from admins import is_admin
from bot import dp
from db import Session, User, UserItem, get_str_setting, set_setting

log = logging.getLogger(__name__)
router = Router()
dp.include_router(router)

DEFAULT_KB = """@nft_webot — Telegram NFT sovg'alar bozori va hamyon (Mini App).
- NFT sovg'alarni so'mda yoki TON bilan sotib olish; o'z sovg'angizni botga sotish (bot oxirgi narxning ulushini to'laydi, pul bot balansiga tushadi).
- Sotish: sovg'a havolasini kiriting, bot narx taklif qiladi, sovg'ani ko'rsatilgan profilga yuborasiz, sovg'a kelganda balansga pul tushadi.
- Hamyon: karta/TON orqali to'ldirish, kartaga yechish, Stars va Telegram Premium sotib olish, UC (PUBG) yechish.
- Bo'lib to'lash va ijara: hozircha texnik ishlar olib borilmoqda.
- Do'stlarni taklif qilish (referal) bor.
- Muammo bo'lsa egasiga shaxsan yozing: @Jalolkhon_Abdullayev."""

_handler_on = False
_last: dict[int, float] = {}


async def _cfg():
    return {
        "on": (await get_str_setting("agent_on", "0")) == "1",
        "key": await get_str_setting("openai_key", ""),
        "model": await get_str_setting("openai_model", "gpt-4o-mini"),
        "kb": DEFAULT_KB + (("\n\nQO'SHIMCHA MA'LUMOT (egasi yozgan):\n" + extra) if (extra := await get_str_setting("agent_kb", "")) and extra.strip() != DEFAULT_KB.strip() else ""),
        "kino": await get_str_setting("agent_kino", ""),
    }


# ------------------------------------------------------------------ /id
async def id_text(sender) -> str:
    uname = f"@{sender.username}" if getattr(sender, "username", None) else "yo'q"
    out = [f"🆔 ID: {sender.id}", f"👤 Username: {uname}"]
    async with Session() as s:
        u = (await s.execute(select(User).where(User.tg_id == sender.id))).scalar_one_or_none()
        if not u:
            out.append("\n@nft_webot da ro'yxatdan o'tmagansiz.")
            return "\n".join(out)
        items = (await s.execute(select(UserItem).where(UserItem.user_id == u.id, UserItem.gift_status == "owned"))).scalars().all()
        sent = (await s.execute(select(func.count()).select_from(UserItem).where(UserItem.user_id == u.id, UserItem.gift_status != "owned"))).scalar() or 0
    out.append("\n💼 @nft_webot balansingiz:")
    out.append(f"• So'm: {u.uzs:,}".replace(",", " "))
    out.append(f"• TON: {u.ton:.4f}".rstrip("0").rstrip("."))
    out.append(f"• Stars: {u.stars}")
    if u.uc:
        out.append(f"• UC: {u.uc}")
    out.append(f"\n🎁 NFT / sovg'alar: {len(items)} ta" + (f" (yuborilgan/so'ralgan: {sent})" if sent else ""))
    for it in items[:8]:
        out.append(f"  – {it.title}")
    if len(items) > 8:
        out.append(f"  … va yana {len(items) - 8} ta")
    return "\n".join(out)


# ------------------------------------------------------------------ GPT
async def ask_gpt(cfg: dict, history: list[dict], text: str) -> str | None:
    sys_prompt = (
        "Sen botlar egasining shaxsiy Telegram akkauntidagi AVTOMATIK yordamchisan (egasi hozir band yoki uxlayapti). "
        "Quyidagi bilimlar bazasidagi botlar haqidagi har qanday savolga (bot nima qiladi, qanday ishlatiladi, NFT, sovg'a, balans, "
        "to'lov, sotish, sotib olish, hamyon, kino va h.k.) javob ber — savol aniq botga tegishli bo'lsa har doim reply=true. "
        "Faqat xabar botlarga umuman aloqasiz bo'lsa (ob-havo, shaxsiy gap, reklama, boshqa mavzu) reply=false. "
        "Javobing faqat JSON: {\"reply\": true yoki false, \"text\": \"javob matni\"}. reply=false bo'lsa text bo'sh. "
        "Qisqa, xushmuomala, foydalanuvchi qaysi tilda yozsa shu tilda (asosan o'zbekcha). "
        "Hech qachon boshqa odamlarning ma'lumoti, balans, parol, kalit haqida gapirma; pul, sovg'a yoki muddat va'da qilma; "
        "bilmasang egasiga yozishni ayt. Bilimlar bazasidagi bo'lmagan narsani to'qima.\n\n"
        f"BILIMLAR BAZASI:\n{cfg['kb']}" + (f"\n\nKINO BOT:\n{cfg['kino']}" if cfg["kino"] else "")
    )
    msgs = [{"role": "system", "content": sys_prompt}] + history + [{"role": "user", "content": text}]
    body = {"model": cfg["model"], "messages": msgs, "temperature": 0.3, "response_format": {"type": "json_object"}}
    async with httpx.AsyncClient(timeout=40) as c:
        for _ in range(2):
            r = await c.post("https://api.openai.com/v1/chat/completions",
                             headers={"Authorization": f"Bearer {cfg['key']}"}, json=body)
            if r.status_code == 400 and "temperature" in r.text:
                body.pop("temperature", None)      # ba'zi modellar temperature ni qabul qilmaydi
                continue
            break
    if r.status_code != 200:
        raise RuntimeError(f"OpenAI {r.status_code}: {r.text[:300]}")
    data = json.loads(r.json()["choices"][0]["message"]["content"])
    if data.get("reply") is True and (data.get("text") or "").strip():
        return data["text"].strip()
    return None


CMD_ABOUT = {"/nft", "/gift", "/nftbot", "/giftbot"}
CMD_KINO = {"/kinobot", "/kinabot", "/kino"}


_err_ts = 0.0


async def _tell_admin(text: str):
    global _err_ts
    if time.time() - _err_ts < 600:
        return
    _err_ts = time.time()
    try:
        from admins import admin_ids
        from bot import bot
        for i in await admin_ids():
            await bot.send_message(i, text)
    except Exception:
        pass


async def decide(cfg: dict, uid: int, username: str | None, text: str, history: list[dict]) -> str | None:
    """Javob matni yoki None (indamaslik). Ikkala yo'l (Business chatbot va Telethon) shuni ishlatadi."""
    now = time.time()
    if now - _last.get(uid, 0) < 3:       # spamga qarshi
        return None
    text = text.strip()
    if not text:
        return None
    head = text.split()[0].lower().split("@")[0]
    sender = types.SimpleNamespace(id=uid, username=username)
    try:
        if head in ("/id", "id"):
            reply = await id_text(sender)
        elif head == "/salom":
            reply = "Assalomu alaykum! 👋 Men egasining avtomatik yordamchisiman. Botlar haqida so'rang: /nft, /gift, /id"
        elif head in CMD_ABOUT:
            reply = "🎁 " + cfg["kb"]
        elif head in CMD_KINO and cfg["kino"]:
            reply = "🎬 " + cfg["kino"]
        else:
            reply = await ask_gpt(cfg, history, text[:1500])
    except Exception as e:
        log.warning("agent xato: %s", e)
        await _tell_admin(f"⚠️ AI agent xatosi:\n{html.escape(str(e))[:500]}")
        return None
    if reply:
        _last[uid] = now
    return reply


async def on_message(event):
    """Telethon yo'li (ixtiyoriy)."""
    cfg = await _cfg()
    if not (cfg["on"] and cfg["key"]):
        return
    m = event.message
    if not m.is_private or m.out or not (m.raw_text or "").strip():
        return
    sender = await event.get_sender()
    if not sender or getattr(sender, "bot", False) or getattr(sender, "is_self", False):
        return
    hist = []
    async for h in event.client.iter_messages(event.chat_id, limit=7):
        if h.id != m.id and (h.raw_text or "").strip():
            hist.append({"role": "assistant" if h.out else "user", "content": h.raw_text[:500]})
    hist.reverse()
    reply = await decide(cfg, sender.id, sender.username, m.raw_text, hist)
    if not reply:
        return
    await asyncio.sleep(min(4, 1 + len(reply) / 200))
    await event.reply("🤖 " + reply[:3800])


# ------------------------------------------------------------------ Telegram Business chatbot yo'li
_owner: dict[str, int] = {}                 # business_connection_id -> egasining tg_id si
_owner_active: dict[int, float] = {}        # chat_id -> egasi oxirgi marta yozgan vaqt
_hist: dict[int, list[dict]] = {}


@router.business_message()
async def on_business_message(m: Message):
    from bot import bot
    cfg = await _cfg()
    if not (cfg["on"] and cfg["key"]) or not m.business_connection_id or not m.from_user:
        return
    bc_id = m.business_connection_id
    if bc_id not in _owner:
        try:
            bc = await bot.get_business_connection(bc_id)
            _owner[bc_id] = bc.user.id
        except Exception as e:
            log.warning("business connection: %s", e)
            return
    if m.from_user.id == _owner[bc_id]:
        _owner_active[m.chat.id] = time.time()      # egasi o'zi yozdi — yordamchi jim turadi
        return
    if m.from_user.is_bot or time.time() - _owner_active.get(m.chat.id, 0) < 600:
        return
    text = (m.text or m.caption or "").strip()
    if not text:
        return
    hist = _hist.setdefault(m.chat.id, [])
    reply = await decide(cfg, m.from_user.id, m.from_user.username, text, list(hist))
    hist.append({"role": "user", "content": text[:500]})
    if not reply:
        del hist[:-8]
        return
    hist.append({"role": "assistant", "content": reply[:500]})
    del hist[:-8]
    try:
        await bot.send_chat_action(m.chat.id, "typing", business_connection_id=bc_id)
        await asyncio.sleep(min(4, 1 + len(reply) / 200))
        await bot.send_message(m.chat.id, "🤖 " + reply[:3800], business_connection_id=bc_id)
    except Exception as e:
        log.warning("business javob: %s", e)


async def watcher():
    """Akkaunt ulangan va agent yoqilgan bo'lsa, Telethon xabar tinglovchisini ulaydi."""
    global _handler_on
    import userprice
    from telethon import events
    while True:
        try:
            if (await get_str_setting("agent_on", "0")) == "1" and await userprice.enabled() and not _handler_on:
                c = await userprice._get()
                c.add_event_handler(on_message, events.NewMessage(incoming=True))
                _handler_on = True
                log.info("AI agent yoqildi")
        except Exception as e:
            log.warning("agent watcher: %s", e)
        await asyncio.sleep(30)


# ------------------------------------------------------------------ admin buyruqlari
@router.message(Command("agent"))
async def cmd_agent(m: Message, command: CommandObject):
    if not await is_admin(m.from_user):
        return
    import userprice
    a = (command.args or "").strip().lower()
    if a in ("on", "off"):
        await set_setting("agent_on", "1" if a == "on" else "0")
        if a == "off":
            global _handler_on
            if _handler_on:
                try:
                    (await userprice._get()).remove_event_handler(on_message)
                except Exception:
                    pass
                _handler_on = False
    cfg = await _cfg()
    await m.answer(
        f"🤖 <b>AI agent</b>: {'✅ yoqilgan' if cfg['on'] else '⛔ o‘chiq'}\n"
        f"Business chatbot yo'li: ishlaydi (Telegram → Sozlamalar → Business → Chatbotlar)\n"
        f"Telethon akkaunt (ixtiyoriy, /tglogin): {'✅' if await userprice.enabled() else '❌'}\n"
        f"GPT kalit: {'✅' if cfg['key'] else '❌ yo‘q'} · model: {cfg['model']}\n\n"
        "/agent on | off\n/agenttest &lt;savol&gt; — GPT ishlashini tekshirish\n/gptkey &lt;kalit&gt; — OpenAI kaliti (xabar o'chiriladi)\n/gptmodel &lt;nom&gt;\n"
        "/agentkb &lt;matn&gt; — botlar haqida bilimlar (bo'sh qoldirsangiz joriy matn ko'rinadi)\n"
        "/agentkino &lt;matn&gt; — kino bot haqida matn\n\n"
        "Buyruqlar: /id /nft /gift /salom. Botlarga aloqasiz xabarga javob bermaydi.")


@router.message(Command("agenttest"))
async def cmd_test(m: Message, command: CommandObject):
    if not await is_admin(m.from_user):
        return
    cfg = await _cfg()
    if not cfg["key"]:
        return await m.answer("Avval /gptkey ni kiriting.")
    q = command.args or "nft botda sovg'ani qanday sotaman?"
    try:
        r = await ask_gpt(cfg, [], q)
        await m.answer("✅ GPT ishlayapti.\n\n" + (html.escape(r) if r else "(bu savolga javob bermaslikni tanladi — savol botlarga aloqasiz deb topildi)"))
    except Exception as e:
        await m.answer("❌ Xato:\n" + html.escape(str(e))[:900])


@router.message(Command("gptkey"))
async def cmd_key(m: Message, command: CommandObject):
    if not await is_admin(m.from_user):
        return
    try:
        await m.delete()
    except Exception:
        pass
    if not command.args:
        return await m.answer("Misol: /gptkey sk-...")
    await set_setting("openai_key", command.args.strip())
    await m.answer("✅ GPT kaliti saqlandi (xabaringiz o'chirildi).")


@router.message(Command("gptmodel"))
async def cmd_model(m: Message, command: CommandObject):
    if not await is_admin(m.from_user):
        return
    if command.args:
        await set_setting("openai_model", command.args.strip())
    await m.answer(f"Model: {await get_str_setting('openai_model', 'gpt-4o-mini')}")


@router.message(Command("agentkb"))
async def cmd_kb(m: Message, command: CommandObject):
    if not await is_admin(m.from_user):
        return
    if command.args:
        await set_setting("agent_kb", command.args.strip())
        return await m.answer("✅ Bilimlar bazasi yangilandi.")
    await m.answer("📚 Joriy bilimlar:\n\n" + html.escape((await _cfg())["kb"]))


@router.message(Command("agentkino"))
async def cmd_kino(m: Message, command: CommandObject):
    if not await is_admin(m.from_user):
        return
    if command.args:
        await set_setting("agent_kino", command.args.strip())
        return await m.answer("✅ Kino bot matni saqlandi.")
    await m.answer("🎬 " + html.escape((await _cfg())["kino"] or "hali kiritilmagan"))
