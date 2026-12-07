"""Mini App backend (FastAPI).

Bot bilan BIR XIL bazadan o'qiydi va yozadi — shuning uchun balans, tarix va buyumlar
botda ham, Mini App'da ham doim bir xil. Har bir so'rov Telegram imzosi (initData) bilan tekshiriladi."""
import gzip
import hashlib
import hmac
import html
import io
import json
import re
import time
from datetime import datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path
from urllib.parse import parse_qsl

from aiogram.types import (BufferedInputFile, InlineKeyboardButton,
                           InlineKeyboardMarkup, LabeledPrice)
from fastapi import FastAPI, File, Form, Header, HTTPException, UploadFile
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import FileResponse, Response
from fastapi.staticfiles import StaticFiles
import httpx
from pydantic import BaseModel
from sqlalchemy import func, select

import config
from admins import admin_ids, check_admin
from bot import (KINDS, WD, BuyError, bot, create_card_topup, fmt, fmt_ton,
                 is_subscribed, j_cost, notify_purchase, purchase_nft, rate_uzs, ton_cost)
from db import (OFF_MSG, cur_is_off, off_currencies, Banner, Nft, Request, Session, Transaction, User, UserItem,
                change_balance, get_setting, get_user, pay_referral)

from gifts import (GiftError, lookup_profile, norm_username, profile_photo, public_info,  # noqa: E402
                   request_gift, withdraw_fee)
from shop import ShopError, place_order, prices as shop_prices  # noqa: E402
from vault import BotSaleError, VaultError, list_item, sell_to_bot, unlist_item, vault_info  # noqa: E402
import tonin  # noqa: E402
from nft_fetch import parse_link  # noqa: E402
from uc import uc_kb  # noqa: E402

app = FastAPI()
app.add_middleware(GZipMiddleware, minimum_size=1000)   # Lottie JSON katta: siqib yuboriladi (telefon tez yuklaydi)
INDEX = Path(__file__).resolve().parent / "index.html"
STATIC = Path(__file__).resolve().parent / "static"      # logotiplar va rasmlar (J, Stars, Humo/Uzcard, PUBG...)
if STATIC.is_dir():
    app.mount("/static", StaticFiles(directory=STATIC), name="static")
UC_PACKS = [60, 120, 180, 240, 325]
CURS = ("UZS", "J", "STARS", "TON")


# ------------------------------------------------------------------ xavfsizlik
def verify_init_data(init_data: str) -> dict:
    """Telegram Mini App initData imzosini tekshiradi (soxta so'rovlardan himoya)."""
    data = dict(parse_qsl(init_data or "", keep_blank_values=True))
    recv_hash = data.pop("hash", None)
    if not recv_hash:
        raise HTTPException(401, "Mini App'ni Telegram ichidan oching")
    check = "\n".join(f"{k}={v}" for k, v in sorted(data.items()))
    secret = hmac.new(b"WebAppData", config.BOT_TOKEN.encode(), hashlib.sha256).digest()
    calc = hmac.new(secret, check.encode(), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(calc, recv_hash):
        raise HTTPException(401, "Imzo noto'g'ri")
    try:
        age = time.time() - int(data.get("auth_date", "0"))
    except ValueError:
        age = 10 ** 9
    if age > 86400:
        raise HTTPException(401, "Sessiya eskirgan. Mini App'ni qayta oching")
    try:
        return json.loads(data["user"])
    except Exception:
        raise HTTPException(401, "Foydalanuvchi ma'lumoti noto'g'ri")


async def auth(x_init_data: str, write: bool = False) -> User:
    """Foydalanuvchini aniqlaydi. write=True (pul bilan bog'liq amal) bo'lsa, qo'shimcha tekshiruvlar."""
    tg = verify_init_data(x_init_data)
    u = await get_user(int(tg["id"]))
    if not u or not u.phone:
        raise HTTPException(403, "Avval botda /start bosib ro'yxatdan o'ting")
    if u.banned:
        raise HTTPException(403, "Hisobingiz bloklangan")
    if u.blocked_until and u.blocked_until > datetime.utcnow():
        raise HTTPException(403, "Xavfsizlik maqsadida vaqtincha bloklangansiz")
    if write:
        if u.frozen:
            raise HTTPException(403, "Hisob muzlatilgan. Botda parol bilan oching")
        if not await is_subscribed(u.tg_id):
            raise HTTPException(403, "Avval botdagi kanalga obuna bo'ling")
    return u


def to_dec(v) -> Decimal:
    try:
        d = Decimal(str(v).replace(" ", "").replace(",", "."))
    except InvalidOperation:
        raise HTTPException(400, "To'g'ri son kiriting")
    if not d.is_finite() or d <= 0:
        raise HTTPException(400, "Miqdor 0 dan katta bo'lsin")
    if d > Decimal("1000000000000"):
        raise HTTPException(400, "Miqdor juda katta")
    return d


def decide_kb(rid: int) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[[
        InlineKeyboardButton(text="✅ Tasdiqlash", callback_data=f"ad:ok:{rid}"),
        InlineKeyboardButton(text="❌ Rad etish", callback_data=f"ad:no:{rid}")]])


async def tell_admins(text: str, markup=None):
    for a in await admin_ids():
        try:
            await bot.send_message(a, text, reply_markup=markup)
        except Exception:
            pass


async def tell(tg_id: int, text: str):
    try:
        await bot.send_message(tg_id, text)
    except Exception:
        pass


_uname: str | None = None


async def bot_username() -> str:
    global _uname
    if not _uname:
        _uname = (await bot.get_me()).username
    return _uname


async def balances(u: User) -> dict:
    """Foydalanuvchi balansi (muzlatilgan bo'lsa hammasi 0 ko'rinadi — botdagi kabi)."""
    if u.frozen:
        return {"uzs": 0, "j": 0, "stars": 0, "ton": "0", "uc": 0}
    return {"uzs": int(u.uzs), "j": int(u.j), "stars": int(u.stars), "ton": fmt_ton(u.ton), "uc": int(u.uc)}


async def wd_methods() -> dict:
    """Yechish usullari — botdagi bilan bir xil minimum va komissiyalar."""
    return {
        "card": {"label": "Kartaga", "cur": "UZS", "min": await get_setting("min_withdraw_card"),
                 "fee": await get_setting("withdraw_card_fee"), "ask": "Karta raqamingiz"},
        "phone": {"label": "Telefonga", "cur": "UZS", "min": await get_setting("min_withdraw_phone"),
                  "fee": await get_setting("withdraw_phone_fee"), "ask": "Telefon raqamingiz"},
    }


# ------------------------------------------------------------------ sahifa
@app.api_route("/health", methods=["GET", "HEAD"])
async def health():
    return {"ok": True}


@app.get("/")
async def index():
    return FileResponse(INDEX, headers={"Cache-Control": "no-cache"})


# ------------------------------------------------------------------ profil va balans
async def _bot_uname_safe() -> str:
    try:
        return await bot_username()
    except Exception:
        return ""


@app.get("/api/me")
async def me(x_init_data: str = Header(...)):
    u = await auth(x_init_data)
    rates = {}
    for k in ("j_uzs", "stars_uzs", "ton_uzs", "uc_uzs"):
        rates[k] = float(await get_setting(k))
    bal = await balances(u)
    total = Decimal(u.uzs) + Decimal(u.j) * Decimal(str(rates["j_uzs"])) \
        + Decimal(u.stars) * Decimal(str(rates["stars_uzs"])) + Decimal(u.ton) * Decimal(str(rates["ton_uzs"]))
    async with Session() as s:
        friends = int(await s.scalar(select(func.count(User.id)).where(User.referrer_id == u.tg_id)) or 0)
    try:
        link = f"https://t.me/{await bot_username()}?start=ref_{u.tg_id}"
    except Exception:
        link = ""
    methods = await wd_methods()
    return {
        "user": {"tg_id": u.tg_id, "username": u.username},
        "is_admin": await check_admin(u.tg_id, u.username),
        "frozen": bool(u.frozen),
        "bal": bal,
        "total_uzs": 0 if u.frozen else int(total),
        "rates": rates,
        "topup": {"card": config.CARD_NUMBER, "owner": config.CARD_OWNER,
                  "min": int(await get_setting("topup_min")), "fee": 0,
                  "ton_wallet": config.TON_WALLET, "ton_memo": f"U{u.tg_id}", "ton_min": 0.1},
        "support": config.SUPPORT_USERNAME,
        "bot": await _bot_uname_safe(),
        "withdraw": {k: {"label": m["label"], "cur": m["cur"], "min": int(m["min"]),
                         "fee": float(m["fee"]), "ask": m["ask"]} for k, m in methods.items()},
        "uc_packs": [{"qty": q, "price": int(rates["uc_uzs"] * q)} for q in UC_PACKS],
        "friends": {"count": friends, "link": link, "earner": bool(u.earner)},
        "shop": await shop_prices(),
        "off": sorted(await off_currencies()),
        "nft_cols": min(4, max(2, int(await get_setting("nft_cols")))),
        "links": {"channel": await tonin.get_str_setting("link_channel", "") or config.CHANNEL_LINK or "https://t.me/nftwebot_ombor",
                  "chat": await tonin.get_str_setting("link_chat", "")},
        "vault": {**await vault_info(), "ton_wallet": config.TON_WALLET, "my_wallet": await tonin.user_wallet(u.tg_id)},
        "nft_fee": {"ton": fmt_ton((await withdraw_fee())[0]), "uzs": (await withdraw_fee())[1]},
    }


@app.get("/api/history")
async def history(x_init_data: str = Header(...)):
    u = await auth(x_init_data)
    if u.frozen:
        return []
    async with Session() as s:
        rows = (await s.execute(select(Transaction).where(Transaction.user_id == u.id)
                                .order_by(Transaction.id.desc()).limit(50))).scalars().all()
    out = []
    for t in rows:
        amt = Decimal(t.amount)
        out.append({"t": f"{t.created_at:%d.%m %H:%M}", "label": KINDS.get(t.kind, t.kind), "cur": t.currency,
                    "amount": fmt_ton(abs(amt)) if t.currency == "TON" else fmt(abs(amt)),
                    "pos": amt > 0 and t.kind != "topup_rejected", "cancel": t.kind == "topup_rejected"})
    return out


# ------------------------------------------------------------------ NFT
_photo_cache: dict[int, tuple[bytes, str]] = {}


def media_kind(media: str | None) -> str:
    media = media or "photo"
    return "lottie" if media in ("tgs", "tgsdoc") else "video" if media in ("webm", "webmdoc") else "image"


@app.get("/media/{nft_id}")
@app.get("/photo/{nft_id}")
async def nft_media(nft_id: int):
    """NFT rasmi / animatsiyasi: Telegram'dan olinadi. .tgs bo'lsa Lottie JSON'ga ochib beriladi."""
    hit = _photo_cache.get(nft_id)
    if hit is None:
        async with Session() as s:
            n = await s.get(Nft, nft_id)
        if not n or not n.photo_file_id:
            raise HTTPException(404, "Rasm yo'q")
        try:
            f = await bot.get_file(n.photo_file_id)
            buf = io.BytesIO()
            await bot.download_file(f.file_path, destination=buf)
            data = buf.getvalue()
        except Exception:
            raise HTTPException(404, "Rasm topilmadi")
        kind = media_kind(n.media)
        if kind == "lottie":
            try:
                data = gzip.decompress(data)
            except Exception:
                pass
            ctype = "application/json"
        elif kind == "video":
            ctype = "video/webm"
        elif data[:8] == b"\x89PNG\r\n\x1a\n":
            ctype = "image/png"
        elif data[:4] == b"RIFF" and data[8:12] == b"WEBP":
            ctype = "image/webp"
        else:
            ctype = "image/jpeg"
        if len(_photo_cache) > 100:
            _photo_cache.clear()
        hit = _photo_cache[nft_id] = (data, ctype)
    return Response(hit[0], media_type=hit[1], headers={"Cache-Control": "public, max-age=3600"})


_thumb_cache: dict[int, bytes] = {}
_thumb_miss: set[int] = set()


_gimg: dict = {}


@app.get("/gimg/{name}")
async def gimg(name: str):
    """Fragment'dan haqiqiy sovg'a rasmini olib (keshlab) beradi. name: 'khabibspapakha-1' kabi."""
    name = re.sub(r"[^a-z0-9\-]", "", name.lower())[:60]
    if not name:
        raise HTTPException(404, "yo'q")
    if name not in _gimg:
        data = None
        async with httpx.AsyncClient(timeout=8, follow_redirects=True) as c:
            for ext in (".medium.jpg", ".webp", ".small.jpg"):
                try:
                    r = await c.get(f"https://nft.fragment.com/gift/{name}{ext}")
                    if r.status_code == 200 and len(r.content) > 500:
                        data = (r.content, "image/webp" if ext == ".webp" else "image/jpeg")
                        break
                except Exception:
                    pass
        _gimg[name] = data
    if not _gimg[name]:
        raise HTTPException(404, "yo'q")
    return Response(_gimg[name][0], media_type=_gimg[name][1], headers={"Cache-Control": "public, max-age=86400"})


_botpic: dict = {}


@app.get("/botpic")
async def botpic():
    """Botning profil rasmi (Mini App tepasida ko'rsatiladi)."""
    if "d" not in _botpic:
        data = None
        try:
            from bot import bot
            me = await bot.get_me()
            ph = await bot.get_user_profile_photos(me.id, limit=1)
            if ph.total_count:
                f = await bot.get_file(ph.photos[0][-1].file_id)
                buf = await bot.download_file(f.file_path)
                data = buf.read()
        except Exception:
            data = None
        _botpic["d"] = data
    if not _botpic["d"]:
        raise HTTPException(404, "yo'q")
    return Response(_botpic["d"], media_type="image/jpeg", headers={"Cache-Control": "public, max-age=3600"})


@app.get("/thumb/{nft_id}")
async def nft_thumb(nft_id: int):
    """NFT ro'yxati uchun YENGIL statik rasm (animatsiyasiz) — telefon qotmasligi uchun.
    Animatsiya faqat sotib olish oynasi ochilganda yuklanadi."""
    data = _thumb_cache.get(nft_id)
    if data is None and nft_id not in _thumb_miss:
        async with Session() as s:
            n = await s.get(Nft, nft_id)
        if not n:
            raise HTTPException(404, "NFT yo'q")
        g = parse_link(n.link or "")
        if g:
            try:
                async with httpx.AsyncClient(timeout=15, follow_redirects=True) as cl:
                    r = await cl.get(f"https://nft.fragment.com/gift/{g[0].lower()}-{g[1]}.webp")
                if r.status_code == 200 and len(r.content) > 100:
                    data = r.content
            except Exception:
                pass
        if data is None and media_kind(n.media) == "image":
            return await nft_media(nft_id)       # oddiy rasm bo'lsa o'zi yengil
        if data is None:
            _thumb_miss.add(nft_id)
        else:
            if len(_thumb_cache) > 150:
                _thumb_cache.clear()
            _thumb_cache[nft_id] = data
    if data is None:
        raise HTTPException(404, "Rasm yo'q")
    return Response(data, media_type="image/webp", headers={"Cache-Control": "public, max-age=86400"})


_anim_cache: dict[int, bytes] = {}
_anim_miss: set[int] = set()


def coll_name(n) -> str:
    """Kolleksiya nomi (saralash uchun): havoladan (BDayCandle-205973 -> BDayCandle), bo'lmasa sarlavhadan."""
    g = parse_link(n.link or "")
    if g:
        return g[0]
    return re.sub(r"[^A-Za-z0-9]+", "", re.sub(r"\s*#\d+\s*$", "", n.title or "")) or (n.title or "")


def has_anim(n_media: str | None, link: str | None) -> bool:
    """Mini App'da (sotib olish / buyum oynasida) animatsiya o'ynatish mumkinmi."""
    kind = media_kind(n_media)
    return kind != "video" and (kind == "lottie" or bool(parse_link(link or "")))


@app.get("/anim/{nft_id}")
async def nft_anim(nft_id: int):
    """NFT animatsiyasi (Lottie JSON). Avval NFT havolasi bo'yicha Fragment'dan olinadi
    (.lottie.json, bo'lmasa .tgs), bo'lmasa botga yuklangan .tgs ishlatiladi."""
    data = _anim_cache.get(nft_id)
    if data is None and nft_id not in _anim_miss:
        async with Session() as s:
            n = await s.get(Nft, nft_id)
        if not n:
            raise HTTPException(404, "NFT yo'q")
        g = parse_link(n.link or "")
        if g:
            slug = f"{g[0].lower()}-{g[1]}"
            try:
                async with httpx.AsyncClient(timeout=25, follow_redirects=True) as cl:
                    r = await cl.get(f"https://nft.fragment.com/gift/{slug}.lottie.json")
                    if r.status_code == 200 and r.content.lstrip()[:1] == b"{":
                        data = r.content
                    else:
                        r = await cl.get(f"https://nft.fragment.com/gift/{slug}.tgs")
                        if r.status_code == 200 and r.content[:2] == b"\x1f\x8b":
                            data = gzip.decompress(r.content)
            except Exception:
                data = None
        if data is None and n.photo_file_id and media_kind(n.media) == "lottie":
            return await nft_media(nft_id)        # botga yuklangan .tgs -> JSON
        if data is None:
            _anim_miss.add(nft_id)
        else:
            if len(_anim_cache) > 40:
                _anim_cache.clear()
            _anim_cache[nft_id] = data
    if data is None:
        raise HTTPException(404, "Animatsiya yo'q")
    return Response(data, media_type="application/json", headers={"Cache-Control": "public, max-age=86400"})


@app.get("/api/nfts")
async def nfts(x_init_data: str = Header(...)):
    me_ = await auth(x_init_data)
    adm = await check_admin(me_.tg_id, me_.username)
    jr, tr = await get_setting("j_uzs"), await get_setting("ton_uzs")
    async with Session() as s:
        items = (await s.execute(select(Nft).where(Nft.active, Nft.stock > 0).order_by(Nft.id))).scalars().all()
        mine = set((await s.execute(select(UserItem.id).where(UserItem.user_id == me_.id))).scalars().all())
    return [{"id": n.id, "title": n.title, "photo": bool(n.photo_file_id), "kind": media_kind(n.media), "link": (n.link or "") if adm else "",   # silka faqat adminga
             "anim": has_anim(n.media, n.link), "coll": coll_name(n),
             "model": n.model, "model_pct": n.model_pct, "backdrop": n.backdrop, "backdrop_pct": n.backdrop_pct,
             "symbol": n.symbol, "symbol_pct": n.symbol_pct, "price_uzs": int(n.price_uzs),
             "price_j": j_cost(n.price_uzs, jr), "price_ton": float(ton_cost(n.price_uzs, tr)), "price_stars": int(n.price_stars), "stock": int(n.stock),
             "badge": n.badge or "", "old_price_uzs": int(n.old_price_uzs or 0),
             "user_sale": bool(n.seller_item_id), "mine": n.seller_item_id in mine}
            for n in items]


class BuyIn(BaseModel):
    nft_id: int
    cur: str


@app.post("/api/nft/buy")
async def nft_buy(body: BuyIn, x_init_data: str = Header(...)):
    u = await auth(x_init_data, write=True)
    try:
        r = await purchase_nft(u, body.nft_id, body.cur)
    except BuyError as e:
        raise HTTPException(409 if "sotil" in str(e) else 400, str(e).replace(" ❌", ""))
    await notify_purchase(u, r, " (Mini App)")
    return {"ok": True, "msg": "Xarid qilindi! NFT «Buyumlar» bo'limida."}


def strip_tags(t: str) -> list[str]:
    plain = html.unescape(re.sub(r"<[^>]+>", "", t or ""))
    return [ln.strip() for ln in plain.splitlines() if ln.strip()]


@app.get("/api/items")
async def items(x_init_data: str = Header(...)):
    u = await auth(x_init_data)
    if u.frozen:
        return []
    adm = await check_admin(u.tg_id, u.username)
    async with Session() as s:
        rows = (await s.execute(select(UserItem).where(UserItem.user_id == u.id)
                                .order_by(UserItem.id.desc()).limit(50))).scalars().all()
        ids = [x for it in rows for x in (it.nft_id, it.listing_nft_id) if x]
        nmap = {n.id: n for n in (await s.execute(select(Nft).where(Nft.id.in_(ids)))).scalars().all()} if ids else {}
    out = []
    rate_uzs = await get_setting("ton_uzs")
    for it in rows:
        src = nmap.get(it.nft_id)
        link = it.link or (src.link if src else "") or ""
        g = parse_link(link)
        ln = nmap.get(it.listing_nft_id)
        listed = int(ln.price_uzs) if ln and ln.active and ln.seller_item_id == it.id else None
        if g:   # Telegram NFT: rasm va animatsiya Fragment'dan (ombordagi va bozordagi hammasi uchun)
            thumb, anim = f"/ithumb/{it.id}", f"/ianim/{it.id}"
        else:
            thumb = f"/thumb/{it.nft_id}" if it.nft_id and it.photo_file_id else ""
            anim = f"/anim/{it.nft_id}" if src and has_anim(src.media, src.link) else ""
        off = await tonin.offer_for(it.title) if (it.slug and (it.gift_status or "owned") == "owned") else None
        out.append({"id": it.id, "title": it.title, "nft_id": it.nft_id, "offer": {"floor": int(off[0] * float(rate_uzs)), "uzs": int(off[1] * float(rate_uzs)), "pct": off[2]} if off else None, "photo": bool(it.photo_file_id),
                    "kind": media_kind(it.media), "lines": strip_tags(it.card_text)[1:], "paid": it.paid,
                    "date": f"{it.created_at:%d.%m.%Y}", "gift_status": it.gift_status or "owned", "gift_to": it.gift_to or "",
                    "thumb": thumb, "anim_url": anim, "listed": listed, "vault": bool(it.slug),
                    "link": link if (adm or it.slug) else ""})
    return out


async def _fragment(slug: str, kind: str) -> bytes | None:
    """Fragment'dan NFT rasmi (webp) yoki animatsiyasi (Lottie JSON)."""
    try:
        async with httpx.AsyncClient(timeout=25, follow_redirects=True) as cl:
            if kind == "thumb":
                r = await cl.get(f"https://nft.fragment.com/gift/{slug}.webp")
                return r.content if r.status_code == 200 and len(r.content) > 100 else None
            r = await cl.get(f"https://nft.fragment.com/gift/{slug}.lottie.json")
            if r.status_code == 200 and r.content.lstrip()[:1] == b"{":
                return r.content
            r = await cl.get(f"https://nft.fragment.com/gift/{slug}.tgs")
            if r.status_code == 200 and r.content[:2] == b"\x1f\x8b":
                return gzip.decompress(r.content)
    except Exception:
        return None
    return None


_islug_cache: dict[tuple[str, str], bytes] = {}


async def _item_media(item_id: int, kind: str) -> Response:
    async with Session() as s:
        it = await s.get(UserItem, item_id)
        link = (it.link if it else "") or ""
        if it and not link and it.nft_id:
            n = await s.get(Nft, it.nft_id)
            link = (n.link if n else "") or ""
    g = parse_link(link)
    if not g:
        raise HTTPException(404, "Rasm yo'q")
    slug = f"{g[0].lower()}-{g[1]}"
    data = _islug_cache.get((slug, kind))
    if data is None:
        data = await _fragment(slug, kind)
        if data is None:
            raise HTTPException(404, "Topilmadi")
        if len(_islug_cache) > 120:
            _islug_cache.clear()
        _islug_cache[(slug, kind)] = data
    return Response(data, media_type="image/webp" if kind == "thumb" else "application/json",
                    headers={"Cache-Control": "public, max-age=86400"})


@app.get("/ithumb/{item_id}")
async def item_thumb(item_id: int):
    return await _item_media(item_id, "thumb")


@app.get("/ianim/{item_id}")
async def item_anim(item_id: int):
    return await _item_media(item_id, "anim")


class ListIn(BaseModel):
    item_id: int
    price: str


@app.post("/api/item/list")
async def item_list(body: ListIn, x_init_data: str = Header(...)):
    """NFT ni sotuvga qo'yish — cheklovsiz, 0% komissiya (narx so'mda)."""
    u = await auth(x_init_data, write=True)
    price = to_dec(body.price)
    try:
        return {"ok": True, "msg": await list_item(u, body.item_id, int(price))}
    except VaultError as e:
        raise HTTPException(400, str(e))


class ItemIn(BaseModel):
    item_id: int


@app.post("/api/item/unlist")
async def item_unlist(body: ItemIn, x_init_data: str = Header(...)):
    u = await auth(x_init_data, write=True)
    try:
        return {"ok": True, "msg": await unlist_item(u, body.item_id)}
    except VaultError as e:
        raise HTTPException(400, str(e))


@app.post("/api/item/sellbot")
async def item_sellbot(body: ItemIn, x_init_data: str = Header(...)):
    """NFT ni botga «oxirgi narx x admin foizi» ga sotish — pul TON balansga tushadi."""
    u = await auth(x_init_data, write=True)
    try:
        title, amt = await sell_to_bot(u, body.item_id)
    except BotSaleError as e:
        raise HTTPException(400, str(e))
    return {"ok": True, "msg": f"✅ {title} botga sotildi: +{fmt(amt)} so'm"}


@app.get("/api/psell")
async def psell_list(x_init_data: str = Header(...)):
    """Foydalanuvchi profilidagi sovg'alar va botning taklif narxlari."""
    u = await auth(x_init_data)
    import profsell
    gifts = await profsell.profile_quotes(u.tg_id)
    v = await vault_info()
    return {"gifts": gifts, "total": sum(g.get("uzs", 0) for g in gifts if g["ok"]),
            "pct": int(await get_setting("buy_offer_pct")), "vault": v}


class PSellIn(BaseModel):
    slugs: list[str]


@app.post("/api/psell")
async def psell_create(body: PSellIn, x_init_data: str = Header(...)):
    u = await auth(x_init_data, write=True)
    import profsell
    try:
        res = await profsell.create_offers(u, body.slugs[:50])
    except ValueError as e:
        raise HTTPException(400, str(e))
    return {"ok": True, **res, "vault": await vault_info()}


class QuoteIn(BaseModel):
    link: str


async def _sell_quote(link: str):
    from nft_fetch import parse_link, pretty_title
    p = parse_link(link)
    if not p:
        raise HTTPException(400, "Havola noto'g'ri. Misol: t.me/nft/RestlessJar-22864")
    name, num = p
    title = pretty_title(name, num)
    slug = f"{name}-{num}"
    import userprice
    pct = int(await get_setting("buy_offer_pct"))
    last = None
    if await userprice.enabled():
        try:
            info = await userprice.last_price(slug)
            last = info and (info["last"] or info["value"] or info["floor"])
        except Exception as e:
            import logging
            logging.getLogger(__name__).warning("Oxirgi narx olinmadi %s: %s", slug, e)
    if last:
        uzs = userprice.offer(int(last), pct)
    else:   # zaxira: admin /floor bilan kiritgan narx
        off = await tonin.offer_for(title)
        if not off:
            raise HTTPException(400, f"{title} uchun narx olinmadi. Pastdagi «Muammo bormi?» orqali yozing.")
        last = int(off[0] * float(await get_setting("ton_uzs")))
        uzs = userprice.offer(last, pct)
    to = (await tonin.get_str_setting("sell_to", "Jalolkhon_Abdullayev")).lstrip("@")
    return {"slug": slug, "title": title, "floor_uzs": int(last), "uzs": uzs, "pct": pct, "to": to}


@app.get("/api/sellquote")
async def sellquote(link: str, x_init_data: str = Header(...)):
    await auth(x_init_data)
    return await _sell_quote(link)


@app.post("/api/sellquote")
async def sellquote_go(body: QuoteIn, x_init_data: str = Header(...)):
    """«Sotish» bosilganda: taklif saqlanadi — sovg'a omborga HAQIQATDAN kelganda summa balansga tushadi."""
    u = await auth(x_init_data, write=True)
    q = await _sell_quote(body.link)
    import json as _j
    import time as _t
    from db import set_setting
    await set_setting(f"psoffer:{q['slug']}", _j.dumps({"uid": u.tg_id, "uzs": q["uzs"], "ts": int(_t.time())}))
    return {"ok": True, **q}


class WalletIn(BaseModel):
    address: str


@app.post("/api/ton/wallet")
async def ton_wallet(body: WalletIn, x_init_data: str = Header(...)):
    """Foydalanuvchining TON hamyoni (NFT ni TON orqali yuborganda egasini aniqlash uchun)."""
    u = await auth(x_init_data, write=True)
    raw = tonin.to_raw(body.address)
    if not raw:
        raise HTTPException(400, "Hamyon manzili noto'g'ri")
    owner = await tonin.get_str_setting(f"tonwr:{raw}", "")
    if owner and owner != str(u.tg_id):
        raise HTTPException(400, "Bu hamyon boshqa foydalanuvchiga biriktirilgan")
    await tonin.save_wallet(u.tg_id, raw)
    return {"ok": True, "msg": "✅ Hamyon saqlandi", "wallet": raw}


class ShopIn(BaseModel):
    kind: str
    qty: int
    username: str
    pay: str


@app.post("/api/shop")
async def shop_order(body: ShopIn, x_init_data: str = Header(...)):
    """⭐ Stars / 💎 Premium sotib olish (o'ziga yoki do'stiga)."""
    u = await auth(x_init_data, write=True)
    try:
        return {"ok": True, "msg": await place_order(u, body.kind, body.qty, body.username, body.pay)}
    except ShopError as e:
        raise HTTPException(400, str(e))


# ------------------------------------------------------------------ sovg'ani chiqarib olish
_lookups: dict[int, list[float]] = {}


def _lookup_limit(tg_id: int):
    """Bir foydalanuvchi daqiqasiga ko'pi bilan 12 ta profil qidira oladi (Telegram'ni ortiqcha yuklamaslik uchun)."""
    now = time.time()
    hits = [t for t in _lookups.get(tg_id, []) if now - t < 60]
    if len(hits) >= 12:
        raise HTTPException(429, "Juda ko'p urinish. Bir daqiqadan so'ng qayta urinib ko'ring")
    hits.append(now)
    _lookups[tg_id] = hits


class GiftLookIn(BaseModel):
    username: str


@app.post("/api/gift/lookup")
async def gift_lookup(body: GiftLookIn, x_init_data: str = Header(...)):
    u = await auth(x_init_data, write=True)
    _lookup_limit(u.tg_id)
    uname = norm_username(body.username)
    if not uname:
        raise HTTPException(400, "Username noto'g'ri. Masalan: @ali_123 (kamida 5 belgi)")
    return public_info(await lookup_profile(uname))


@app.get("/api/gift/avatar")
async def gift_avatar(u: str, x_init_data: str = Header(...)):
    me_ = await auth(x_init_data, write=True)
    _lookup_limit(me_.tg_id)
    uname = norm_username(u)
    data = await profile_photo(uname) if uname else None
    if not data:
        raise HTTPException(404, "Rasm yo'q")
    return Response(data, media_type="image/jpeg", headers={"Cache-Control": "private, max-age=300"})


class GiftSendIn(BaseModel):
    item_id: int
    username: str


@app.post("/api/gift/send")
async def gift_send(body: GiftSendIn, x_init_data: str = Header(...)):
    u = await auth(x_init_data, write=True)
    try:
        it, auto = await request_gift(u, body.item_id, body.username)
    except GiftError as e:
        raise HTTPException(400, str(e))
    if auto:
        return {"ok": True, "msg": f"✅ NFT @{it.gift_to} akkauntiga yuborildi!"}
    return {"ok": True, "msg": f"So'rov qabul qilindi: @{it.gift_to}. Sovg'a yuborilgach xabar keladi."}


# ------------------------------------------------------------------ almashtirish
class ConvIn(BaseModel):
    a: str
    b: str
    amount: str


@app.post("/api/convert")
async def convert(body: ConvIn, x_init_data: str = Header(...)):
    u = await auth(x_init_data, write=True)
    a, b = body.a.upper(), body.b.upper()
    if a not in CURS or b not in CURS or a == b:
        raise HTTPException(400, "Noto'g'ri yo'nalish")
    if await cur_is_off(a) or await cur_is_off(b):
        raise HTTPException(400, OFF_MSG)
    amt = to_dec(body.amount)
    amt = amt.quantize(Decimal("0.000000001")) if a == "TON" else Decimal(int(amt))
    if amt <= 0:
        raise HTTPException(400, "Miqdor juda kam")
    ra, rb = await rate_uzs(a), await rate_uzs(b)
    if ra <= 0 or rb <= 0:
        raise HTTPException(400, "Bu yo'nalish uchun kurs belgilanmagan")
    out = amt * ra / rb
    out = out.quantize(Decimal("0.000000001")) if b == "TON" else Decimal(int(out))
    if out <= 0:
        raise HTTPException(400, "Bu miqdor almashtirish uchun juda kam. Kattaroq miqdor kiriting")
    async with Session() as s:
        if not await change_balance(s, u.id, a, -amt, "convert", note=f"{a}->{b}"):
            raise HTTPException(400, "Balansda mablag' yetarli emas")
        await change_balance(s, u.id, b, out, "convert", note=f"{a}->{b}")
        await s.commit()
    sa = fmt_ton(amt) if a == "TON" else fmt(amt)
    sb = fmt_ton(out) if b == "TON" else fmt(out)
    return {"ok": True, "msg": f"Almashtirildi: {sa} {a} → {sb} {b}"}


# ------------------------------------------------------------------ yechib olish
class WdIn(BaseModel):
    method: str
    amount: str
    details: str


@app.post("/api/withdraw")
async def withdraw(body: WdIn, x_init_data: str = Header(...)):
    u = await auth(x_init_data, write=True)
    m = (await wd_methods()).get(body.method)
    if not m:
        raise HTTPException(400, "Noto'g'ri usul")
    amt = to_dec(body.amount)
    if amt != amt.to_integral_value():
        raise HTTPException(400, "Butun son kiriting")
    if amt < m["min"]:
        raise HTTPException(400, f"Minimal miqdor: {fmt(m['min'])} {m['cur']}")
    details = (body.details or "").strip()
    if not details or len(details) > 200:
        raise HTTPException(400, "Rekvizitni to'g'ri kiriting")
    cur = m["cur"]
    fee = (amt * m["fee"] / 100).quantize(Decimal(1))
    async with Session() as s:
        # mablag' so'rov paytida ushlab qo'yiladi; rad etilsa qaytariladi (botdagi kabi)
        if not await change_balance(s, u.id, cur, -(amt + fee), "withdraw", fee=fee, note=f"hold:{body.method}"):
            raise HTTPException(400, f"Balans yetarli emas. Kerak: {fmt(amt + fee)} {cur}")
        r = Request(user_id=u.id, kind="withdraw", method=body.method, currency=cur,
                    amount=amt, fee=fee, details=details)
        s.add(r)
        await s.commit()
    await tell_admins(f"💸 <b>Yechish #{r.id}</b> (Mini App)\n👤 {u.tg_id} @{u.username or '-'} {u.phone}\n"
                      f"Tur: {WD[body.method]}\nMiqdor: {fmt(amt)} {cur} (komissiya {fmt(fee)})\n"
                      f"Rekvizit: {html.escape(details)}", decide_kb(r.id))
    return {"ok": True, "msg": f"So'rov #{r.id} adminga yuborildi. Tasdiqlangach xabar keladi."}


# ------------------------------------------------------------------ PUBG UC
class UcIn(BaseModel):
    qty: int
    pid: str


@app.post("/api/uc")
async def uc_order(body: UcIn, x_init_data: str = Header(...)):
    u = await auth(x_init_data, write=True)
    if body.qty not in UC_PACKS:
        raise HTTPException(400, "Noto'g'ri paket")
    pid = (body.pid or "").strip().replace(" ", "")
    if not re.fullmatch(r"\d{6,12}", pid):
        raise HTTPException(400, "PUBG ID 6–12 ta raqamdan iborat bo'lsin")
    cost = int(await get_setting("uc_uzs") * body.qty)
    async with Session() as s:
        if not await change_balance(s, u.id, "UZS", Decimal(-cost), "uc_order", note=f"{body.qty} UC, ID {pid}"):
            raise HTTPException(400, "So'm balansingiz yetarli emas")
        r = Request(user_id=u.id, kind="uc_order", method="uc", currency="UZS", amount=Decimal(cost),
                    fee=Decimal(0), details=f"PUBG ID: {pid}; UC: {body.qty}")
        s.add(r)
        await s.commit()
    await tell_admins(f"🎮 <b>UC buyurtma #{r.id}</b> (Mini App)\n👤 {u.tg_id} @{u.username or '-'} {u.phone}\n"
                      f"UC: <b>{body.qty}</b>\nPUBG ID: <code>{pid}</code>\nTo'langan: {fmt(cost)} so'm",
                      uc_kb(r.id))
    return {"ok": True, "msg": f"Buyurtma #{r.id} qabul qilindi. Admin tasdiqlagach xabar keladi."}


# ------------------------------------------------------------------ hisobni to'ldirish (chek)
@app.post("/api/receipt")
async def receipt(x_init_data: str = Header(...), amount: int = Form(...), file: UploadFile | None = File(None)):
    u = await auth(x_init_data, write=True)
    if amount <= 0 or amount > 1_000_000_000:
        raise HTTPException(400, "Summa noto'g'ri")
    min_amt = int(await get_setting("topup_min"))
    if amount < min_amt:
        raise HTTPException(400, f"Minimal summa {fmt(min_amt)} so'm")
    content = await file.read() if file is not None else b""
    if len(content) > 10 * 1024 * 1024:
        raise HTTPException(400, "Fayl 10 MB dan katta")
    file_id = None
    if content:   # chek ixtiyoriy: faylni bot orqali foydalanuvchining o'ziga yuborib file_id olamiz
        msg = await bot.send_document(u.tg_id, BufferedInputFile(content, filename=file.filename or "check.jpg"),
                                      caption="📎 Chek qabul qilindi, admin tekshiradi.")
        file_id = msg.document.file_id
    await create_card_topup(u.tg_id, Decimal(amount), file_id)
    return {"ok": True, "msg": "So'rov adminga yuborildi. Tasdiqlangach balansingiz to'ladi."}


# ------------------------------------------------------------------ TON / Stars bilan to'ldirish
class TonIn(BaseModel):
    amount: str


@app.post("/api/topup/ton")
async def topup_ton(body: TonIn, x_init_data: str = Header(...)):
    """TON yuborilganini bildiradi: admin tasdiqlasa hisobga tushadi, rad etsa tarixda 'bekor qilindi' bo'ladi."""
    u = await auth(x_init_data, write=True)
    if await cur_is_off("ton"):
        raise HTTPException(400, OFF_MSG)
    if not config.TON_WALLET:
        raise HTTPException(400, "TON manzil hali sozlanmagan")
    amt = to_dec(body.amount).quantize(Decimal("0.0001"))
    if amt < Decimal("0.1"):
        raise HTTPException(400, "Minimal miqdor: 0.1 TON")
    async with Session() as s:
        pend = await s.scalar(select(func.count(Request.id)).where(
            Request.user_id == u.id, Request.kind == "topup", Request.method == "ton", Request.status == "pending"))
        if (pend or 0) >= 3:
            raise HTTPException(429, "Sizda kutilayotgan so'rovlar ko'p. Admin tasdiqlashini kuting")
        r = Request(user_id=u.id, kind="topup", method="ton", currency="TON", amount=amt, fee=Decimal(0),
                    details=f"U{u.tg_id}")
        s.add(r)
        await s.commit()
    await tell_admins(f"🪙 <b>TON to'ldirish #{r.id}</b> (Mini App)\n👤 {u.tg_id} @{u.username or '-'} {u.phone}\n"
                      f"Miqdor: <b>{fmt_ton(amt)} TON</b>\nIzoh (MEMO): <code>U{u.tg_id}</code>\n"
                      f"Hamyoningizni tekshiring: <code>{config.TON_WALLET}</code>", decide_kb(r.id))
    return {"ok": True, "id": r.id, "msg": "So'rov adminga yuborildi. Tasdiqlanishini kuting."}


@app.get("/api/req/{rid}")
async def req_status(rid: int, x_init_data: str = Header(...)):
    u = await auth(x_init_data)
    async with Session() as s:
        r = await s.get(Request, rid)
    if not r or r.user_id != u.id:
        raise HTTPException(404, "So'rov topilmadi")
    return {"status": r.status}


class StarsIn(BaseModel):
    amount: int


@app.post("/api/topup/stars")
async def topup_stars(body: StarsIn, x_init_data: str = Header(...)):
    """Telegram Stars hisob-fakturasi havolasini yaratadi; to'lov botdagi 'successful_payment' orqali hisobga tushadi."""
    u = await auth(x_init_data, write=True)
    if await cur_is_off("stars"):
        raise HTTPException(400, OFF_MSG)
    if body.amount < 1 or body.amount > 100000:
        raise HTTPException(400, "Miqdor 1 dan 100000 gacha bo'lsin")
    url = await bot.create_invoice_link(title="Hisobni to'ldirish", description=f"{body.amount} Stars",
                                        payload=f"topup_stars:{body.amount}", provider_token="", currency="XTR",
                                        prices=[LabeledPrice(label="Stars", amount=body.amount)])
    return {"url": url}


# ------------------------------------------------------------------ reklama bannerlari
@app.get("/api/banners")
async def banners(x_init_data: str = Header(...)):
    await auth(x_init_data)
    async with Session() as s:
        rows = (await s.execute(select(Banner).order_by(Banner.id))).scalars().all()
    return [{"id": b.id, "url": b.url} for b in rows]


_banner_cache: dict[int, bytes] = {}


@app.get("/banner/{bid}")
async def banner_img(bid: int):
    data = _banner_cache.get(bid)
    if data is None:
        async with Session() as s:
            b = await s.get(Banner, bid)
        if not b:
            raise HTTPException(404, "Reklama yo'q")
        try:
            f = await bot.get_file(b.file_id)
            buf = io.BytesIO()
            await bot.download_file(f.file_path, destination=buf)
            data = buf.getvalue()
        except Exception:
            raise HTTPException(404, "Rasm topilmadi")
        if len(_banner_cache) > 50:
            _banner_cache.clear()
        _banner_cache[bid] = data
    return Response(data, media_type="image/jpeg", headers={"Cache-Control": "public, max-age=86400"})
