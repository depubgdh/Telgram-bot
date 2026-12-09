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

DEFAULT_KB = """
=== @nft_webot HAQIDA TO'LIQ MA'LUMOT ===
@nft_webot — Telegram NFT sovg'alar (Telegram Gifts) bozori va hamyon. Botga /start bosiladi, «Open App» (Mini App) tugmasi orqali kiriladi. Hamma amal Mini App ichida. Bot o'zbek tilida ishlaydi. Egasi: Jalolxon (@Jalolkhon_Abdullayev).

--- NIMA QILISH MUMKIN ---
1) Telegram NFT sovg'alarni sotib olish (so'm yoki TON bilan).
2) O'z NFT sovg'asini botga yoki boshqa foydalanuvchilarga sotish.
3) Hamyon: karta/TON orqali balans to'ldirish, kartaga yechish, Stars va Telegram Premium sotib olish, PUBG UC yechish, valyutalarni almashtirish.
4) Do'stlarni taklif qilib bonus olish (referal).

--- MINI APP MENYULARI (pastki menyu) ---
• NFT — sovg'alar bozori. Tepada uchta bo'lim: Sotish | Sotib olish | Bo'lib to'lash. Pastda qidiruv, saralash (arzonlari birinchi), kolleksiya filtri, «Katalog» va «Hammasi» ko'rinishlari.
• Ijara — sovg'ani vaqtincha ijaraga olish. HOZIRCHA ISHLAMAYDI (qulf belgisi bor), «texnik ishlar olib borilmoqda».
• Hamyon — To'ldirish | Yechish | Stars / Premium | Almashish.
• Buyumlar — men sotib olgan yoki omborga qo'shgan NFT larim. Shu yerdan sotuvga qo'yish va chiqarib olish mumkin.
• Profil — hisob ma'lumotlari, do'stlarni taklif qilish (referal havola), supportga yozish, ombor kanali va chat havolalari.
Pastki menyuni bosib turib, barmoqni surib bo'limdan bo'limga o'tish mumkin; bo'lim nomi tepada chiqadi.
Mini App yuqorisida: chapda so'm balansi (+ tugmasi to'ldirish), o'ngda bot haqida qisqa ma'lumot.

--- NFT SOTIB OLISH ---
• NFT bo'limi → «Sotib olish». Sovg'ani bosing: rasm/animatsiya, model, belgi (symbol), orqa fon va ularning noyoblik foizlari ko'rinadi.
• Narx ikki xil ko'rsatiladi: so'mda va TON da. Har biri uchun alohida «Sotib olish» tugmasi bor. Balans yetmasa tugma xira bo'ladi va «Balans yetmaydi» yoziladi.
• Sotib olgach sovg'a «Buyumlar» bo'limiga tushadi. Uni keyin o'z Telegram profilingizga chiqarib olish yoki qayta sotish mumkin.
• Ulashish tugmasi orqali sovg'ani do'stga yuborsa bo'ladi.
• Agar TON valyutasi admin tomonidan o'chirilgan bo'lsa, TON bilan to'lash ko'rinmaydi — faqat so'mda.

--- NFT SOTISH (botga, tez pul) ---
Bu eng ko'p so'raladigan narsa. Tartib:
1. NFT → «Sotish» bo'limiga o'ting.
2. Sovg'a havolasini kiriting (masalan: t.me/nft/PlushPepe-123) va «Narxni ko'rish» ni bosing.
3. Bot shu sovg'aning oxirgi sotuv narxiga qarab o'zi taklif qiladigan narxni ko'rsatadi (taxminan oxirgi narxning 70 foizi, eng yaqin 1000 so'mga yaxlitlanadi).
4. «... so'mga sotish» ni bosing. Chiqqan ko'rsatma bo'yicha sovg'ani ko'rsatilgan profilga (@Jalolkhon_Abdullayev) yuborasiz: Telegram → Profil → Hadyalar (Sovg'alar) → sovg'ani toping va oching → «O'tkazish» (Transfer) → profilni tanlang → tasdiqlang. DIQQAT: «Sotish» (Sell) tugmasini bosmang, u Telegram bozoriga qo'yadi. Tepada chiqqan TON/Fragment variantini tanlamang. Telegram o'tkazish uchun ⭐ so'rashi mumkin — bu Telegramning o'z to'lovi.
   Muqobil: shu profil chatida «Sovg'a jo'natish» tugmasi orqali ham yuborish mumkin.
5. Sovg'a haqiqatan botga yetib kelgach, kelishilgan summa bot balansingizga (so'mda) o'zi tushadi. Sovg'a kelmaguncha pul tushmaydi.
6. Taklif 72 soat amal qiladi. Shu vaqt ichida yuborilmasa taklif bekor bo'ladi, hech narsa yo'qolmaydi.
7. Tushgan pulni kartaga yechish yoki boshqa NFT sotib olishga ishlatish mumkin.
• Profilingizda sovg'alar bo'lsa, «Sotish» bo'limida ular ro'yxat bo'lib chiqadi, har biriga bot narxi ko'rsatiladi. Kerakligini belgilab, jami summaga «... so'mga sotish» bosiladi.
• Narx bot tomonidan avtomatik hisoblanadi, kelishib bo'lmaydi. Narxni oshirish so'ralsa — bot narxi qat'iy deb ayt. Agar narx olinmasa («narx olinmadi»), egasiga yozishni ayt.

--- NFT SOTISH (boshqa foydalanuvchilarga, bozorda) ---
• Buyumlar → sovg'ani tanlash → «Sotuvga qo'yish» → o'zingiz narx qo'yasiz. Cheklov yo'q, komissiya 0%. Sotilganda pul darhol sotuvchi balansiga tushadi, NFT xaridorga o'tadi.
• Sotuvga qo'yishda bot o'z taklifini ham ko'rsatadi, xohlasangiz «Botga hozir sotish» ni bosib darhol sotsangiz bo'ladi.

--- NFT QO'SHISH (omborga) ---
Sovg'ani Buyumlar bo'limiga qo'shish uchun uni botning ombor akkauntiga yuborasiz: yoki Telegram orqali (sovg'ani ombor profiliga «O'tkazish»), yoki TON hamyoningizdan (avval hamyon manzilingizni botga yozasiz, keyin NFT ni ombor TON manziliga yuborasiz). Bot taxminan 30 soniyada topib, Buyumlaringizga qo'shadi va sizga xabar beradi. Egasi aniqlanmasa (ism yashirilgan bo'lsa), admin qo'lda biriktiradi — egasiga yozing.

--- NFT CHIQARIB OLISH ---
Buyumlar dagi sovg'ani o'z Telegram profilingizga chiqarib olish mumkin. Komissiya: bitta NFT uchun 0.45 TON (TON yetmasa shunga teng so'mda ushlanadi). Ombordagi sovg'a bot tomonidan avtomatik o'tkaziladi; avtomatik bo'lmasa admin qo'lda yuboradi (kechikishi mumkin), bekor bo'lsa komissiya qaytariladi. TON hamyon orqali qo'shilgan NFT ni chiqarish admin orqali amalga oshadi.

--- HAMYON ---
• Valyutalar: so'm (asosiy), TON; Stars faqat ayrim amallar uchun; UC — faqat PUBG yechish.
• To'ldirish (komissiya 0%):
  – Karta orqali: Hamyon → To'ldirish → Karta. Karta raqami ko'rsatiladi («Nusxa» tugmasi), pul o'tkazasiz, summani kiritasiz, chek rasmini yuborish ixtiyoriy. Eng kam to'ldirish odatda 5 000 so'm. So'rov admin tomonidan tekshirilib tasdiqlanadi, tasdiqlangach balansga tushadi (admin band bo'lsa kechikishi mumkin).
  – TON orqali: TON manzilga o'tkazasiz; bot o'zi topib balansga qo'shadi.
• Yechish: faqat so'mda — kartaga yoki telefon raqamga. Admin tasdiqlaydi. Kartaga yechish komissiyasi odatda 1.5%, eng kam 25 000 so'm; telefon raqamga komissiya odatda 0.3%, eng kam 10 000 so'm (bu qiymatlar o'zgarishi mumkin, aniq summa Mini App da ko'rinadi). PUBG UC ham «Yechish» bo'limidan ochiladi.
• Stars / Premium: Telegram Stars (⭐) va Telegram Premium sotib olish — o'zingizga yoki boshqa @username ga. To'lov so'm yoki TON bilan. Narxlar shu bo'limda ko'rinadi. Premium (3/6/12 oy) oluvchi botga kirgan bo'lsa avtomatik beriladi, aks holda buyurtma adminga boradi va qo'lda bajariladi.
• Almashish: valyutalarni almashtirish (so'm ↔ TON va h.k.), kurs ko'rsatiladi.
• Hamyon tepa menyusini bosib turib surish mumkin (bo'limlar almashadi).

--- BO'LIB TO'LASH va IJARA ---
Ikkalasi ham hozircha ISHLAMAYDI: «Texnik ishlar olib borilmoqda» oynasi chiqadi, «Tushunarli» bosilsa oldingi menyuga qaytadi. Qachon ishga tushishini AYTMA va va'da QILMA, «yaqin orada, yangiliklarni kuzating» de.

--- REFERAL (do'stlarni taklif qilish) ---
Profil → «Do'stlarni taklif qilish». Havola ulashiladi, matn «Mana shu bot orqali Telegram juda chiroyli sovg'alarni olishingiz mumkin va ijara ham olishingiz mumkin» bilan boshlanadi. Do'st shu havola orqali kirib hisobini to'ldirsa yoki NFT sotib olsa, taklif qilgan odam kichik foiz bonus oladi (taxminan to'ldirishdan 0.5%, NFT xarididan 1.6% — aniq foiz o'zgarishi mumkin).

--- KANAL va CHAT ---
Yangi sotuvga qo'yilgan sovg'alar bot kanaliga avtomatik e'lon qilinadi (rasm/GIF, narx, «Sotib olish» tugmasi, sotilganda «SOTILDI»). Ombor kanali: https://t.me/nftwebot_ombor — yangiliklar shu yerda.

--- /id BUYRUG'I ---
Foydalanuvchi /id yozsa, yordamchi uning Telegram ID, username va botdagi balansi hamda NFT soni haqida ma'lumot beradi (faqat o'ziniki).

--- XAVFSIZLIK va QOIDALAR ---
• Bot parol, karta PIN-kodi, SMS-kod yoki 12 so'zli kalit (seed) so'ramaydi. Bunday narsani hech kimga bermang.
• Faqat Mini App ichidagi ko'rsatma bo'yicha sovg'a yuboring. Boshqa profilga yubormang.
• Hisob muzlatilgan yoki bloklangan bo'lsa — faqat egasi hal qiladi.

--- TEZ-TEZ BERILADIGAN SAVOLLAR ---
S: Sovg'ani sotdim, pul tushmadi. J: Sovg'a ombor profiliga haqiqatan yetib kelgandan keyin tushadi. «O'tkazish» ni to'g'ri tanlaganingizni tekshiring (Sotish emas!). 1–2 daqiqa kuting. Tushmasa egasiga sovg'a havolasi bilan yozing: @Jalolkhon_Abdullayev.
S: Narx nega past? J: Bot sovg'aning oxirgi sotuv narxining taxminan 70 foizini beradi — buni o'zgartirib bo'lmaydi. Yuqoriroq narxda boshqa foydalanuvchilarga «Sotuvga qo'yish» orqali o'zingiz sota olasiz (komissiyasiz).
S: Komissiya bormi? J: To'ldirishda 0%. NFT sotishda 0%. Kartaga yechishda ~1.5%, NFT chiqarib olishda 0.45 TON.
S: Pulim qancha vaqtda yechiladi? J: So'rov adminga boradi va qo'lda tasdiqlanadi; odatda tez, lekin aniq vaqt va'da qilinmaydi.
S: Bo'lib to'lash bormi? J: Hozircha ishlamayapti, tez orada.
S: Ijara bormi? J: Hozircha ishlamayapti, texnik ishlar olib borilmoqda.
S: Qaysi sovg'alarni sotib olsa bo'ladi? J: Bozorda hozir sotuvda turganlarini — NFT bo'limida ko'rasiz. Sotish uchun esa istalgan Telegram NFT sovg'a (t.me/nft/... havolasi bor) qabul qilinadi, narxi aniqlansa.
S: Ro'yxatdan o'tish kerakmi? J: Yo'q, botga /start bosish va shartlarni qabul qilish yetarli.
S: Kafolat bormi? J: Sovg'a faqat haqiqatan kelganda pul tushadi, shuning uchun siz ham, bot ham himoyalangan.
"""

DEFAULT_KINO = """Kino bot — Telegramdagi kinolar boti va Mini App (alohida bot). Kino kodini yozasiz, bot kinoni yuboradi. Hisob/balans yo'q, bepul.
• Kod yuborish: kinoning raqamini yozing (1, kod1, kod:1, [1] yoki /1), bot o'sha kinoni va posterini yuboradi.
• Mini App: Kinolar, Profil, Kino joylash menyulari; yuqori chapdagi qidiruv (nom yoki kod bo'yicha); tepada eng ko'p ko'rilgan kinolar.
• Yoqdi va Saqlash tugmalari; profilda yoqtirgan/saqlangan kinolar va ko'rish tarixi (tarixni o'chirib qo'yish mumkin).
• Hashtag va kayfiyat (#horror, #romantika) bo'yicha tavsiyalar. Kinolarda sifat (480p–4K), til va yosh chegarasi ko'rsatiladi.
• Kino qo'yish: faqat admin tasdiqlagan odamlar. Ruxsat uchun ism, familya, yil, telefon, e-mail yuboriladi.
• Majburiy obuna bo'lsa, avval kanallarga obuna bo'lib, tekshirish tugmasini bosish kerak. Kinolar ustida reklama ko'rinishi mumkin.
Muammo bo'lsa: @Jalolkhon_Abdullayev."""

SHORT = """@nft_webot — Telegram NFT sovg'alar bozori va hamyon (Mini App).
• NFT sotib olish: so'm yoki TON bilan.
• NFT sotish: sovg'a havolasini kiriting, bot narx taklif qiladi, sovg'ani ko'rsatilgan profilga yuborasiz — sovg'a kelgach pul balansga tushadi.
• Hamyon: karta/TON bilan to'ldirish (0% komissiya), kartaga yechish, Stars va Premium, UC.
• Bo'lib to'lash va ijara: hozircha texnik ishlar olib borilmoqda.
• Do'stlarni taklif qilib bonus olish mumkin.
Savolingiz bo'lsa yozing, men botlar haqida javob beraman. Muammo bo'lsa: @Jalolkhon_Abdullayev"""

_handler_on = False
_last: dict[int, float] = {}


async def _cfg():
    return {
        "on": (await get_str_setting("agent_on", "0")) == "1",
        "key": await get_str_setting("openai_key", ""),
        "model": await get_str_setting("openai_model", "gpt-4o-mini"),
        "kb": DEFAULT_KB + (("\n\nQO'SHIMCHA MA'LUMOT (egasi yozgan):\n" + extra) if (extra := await get_str_setting("agent_kb", "")) and extra.strip() != DEFAULT_KB.strip() else ""),
        "kino": await get_str_setting("agent_kino", "") or DEFAULT_KINO,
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
            reply = "🎁 " + SHORT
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
    extra = await get_str_setting("agent_kb", "")
    await m.answer("📚 Tayyor bilimlar bazasi ishlaydi (taxminan %d belgi). Sizning qo'shimchangiz:\n\n%s" % (len(DEFAULT_KB), html.escape(extra[:3000]) if extra.strip() else "— yo'q —"))


@router.message(Command("agentkino"))
async def cmd_kino(m: Message, command: CommandObject):
    if not await is_admin(m.from_user):
        return
    if command.args:
        await set_setting("agent_kino", command.args.strip())
        return await m.answer("✅ Kino bot matni saqlandi.")
    await m.answer("🎬 " + html.escape((await _cfg())["kino"] or "hali kiritilmagan"))
