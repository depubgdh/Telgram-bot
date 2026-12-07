import os
from dotenv import load_dotenv

load_dotenv()

BOT_TOKEN = os.environ["BOT_TOKEN"]

# Admin: Telegram username (@siz) YOKI raqamli ID. Username bilan admin /start bosganda avtomatik taniladi.
ADMIN_USERNAMES = [x.strip().lstrip("@").lower()
                   for x in os.getenv("ADMIN_USERNAMES", "Jalolkhon_Abdullayev").split(",") if x.strip()]
ADMIN_IDS = [int(x) for x in os.getenv("ADMIN_IDS", "6942515055").replace(" ", "").split(",")
             if x.strip().lstrip("-").isdigit()]

# Majburiy obuna kanali (admin panel orqali ham o'zgartiriladi)
CHANNEL_ID = os.getenv("CHANNEL_ID", "")
CHANNEL_LINK = os.getenv("CHANNEL_LINK", "")


def _normalize_db(url: str) -> str:
    """Neon / Supabase / Render havolalarini asyncpg uchun avtomatik moslaydi."""
    url = (url or "").strip()
    if not url:
        return "sqlite+aiosqlite:///bot.db"   # DIQQAT: Render'da qayta deploydan keyin o'chib ketadi!
    if url.startswith("postgres://"):
        url = "postgresql+asyncpg://" + url[len("postgres://"):]
    elif url.startswith("postgresql://"):
        url = "postgresql+asyncpg://" + url[len("postgresql://"):]
    url = url.replace("sslmode=require", "ssl=require")
    # asyncpg bu parametrni tushunmaydi (Neon qo'shib beradi) — olib tashlaymiz
    base, _, query = url.partition("?")
    params = [p for p in query.split("&") if p and not p.startswith("channel_binding")]
    return base + ("?" + "&".join(params) if params else "")


DATABASE_URL = _normalize_db(os.getenv("DATABASE_URL", ""))
# WEBAPP_URL berilmasa, Render o'zi beradigan manzil (RENDER_EXTERNAL_URL) ishlatiladi
WEBAPP_URL = (os.getenv("WEBAPP_URL") or os.getenv("RENDER_EXTERNAL_URL") or "").strip().rstrip("/")
CARD_NUMBER = os.getenv("CARD_NUMBER", "")
CARD_OWNER = os.getenv("CARD_OWNER", "")
TON_WALLET = os.getenv("TON_WALLET", "UQDMEZGxsvL3KpnwEDpROJ3uIG052mNHSwZ8MnwE_OczuqIP")
# NFT qabul qiladigan Telegram akkaunt (Telegram Business orqali botga ulanadi). Bo'sh bo'lsa — ulangan akkaunt avtomatik olinadi
VAULT_USERNAME = os.getenv("VAULT_USERNAME", "").strip().lstrip("@")
# "Adminga murojaat" tugmasi ochadigan Telegram username (bot admin akkauntidan alohida bo'lishi mumkin)
SUPPORT_USERNAME = os.getenv("SUPPORT_USERNAME", "Jalolkhon_Abdullayev").lstrip("@")
PORT = int(os.getenv("PORT", "8000"))

# Admin qo'lda o'zgartira oladigan standart qiymatlar (admin panel → Kurs va komissiyalar)
DEFAULT_SETTINGS = {
    "stars_uzs": "230",        # 1 Star = necha so'm (qo'lda)
    "ton_uzs": "35000",        # 1 TON = necha so'm (qo'lda)
    "uc_uzs": "220",           # 1 UC = necha so'm
    "topup_card_fee": "0",     # to'ldirish komissiyasi yo'q (0%)
    "withdraw_card_fee": "1.5",
    "withdraw_phone_fee": "0.3",
    "withdraw_nft_fee": "0",   # (eski) — endi NFT chiqarish uchun nft_wd_fee_ton ishlatiladi
    "min_withdraw_uc": "60",
    "min_withdraw_stars": "50",
    "min_withdraw_phone": "10000",   # telefon raqamga yechish minimumi (so'm)
    "min_withdraw_card": "25000",    # kartaga yechish minimumi (so'm) — admin panelda o'zgaradi
    "markup_pct": "10",        # NFT narxiga ustama foiz (admin NFT narxini «5 ton +» deb kiritsa qo'shiladi)
    "j_uzs": "1200",           # 1 J🧧 = necha so'm (admin kunlik o'zgartiradi)
    "topup_min": "5000",       # karta orqali eng kam to'ldirish (so'm)
    "ref_topup_pct": "0.5",    # referal: do'st hisob to'ldirganda % (so'm dan)
    "ref_nft_pct": "1.6",      # referal: do'st NFT xarid qilganda %
    # ---- Stars / Premium sotish (narxlar TON da; so'mdagi narx = TON narxi x ton_uzs)
    "star_ton": "0.02",        # 1 ⭐ Star narxi (TON)
    "prem3_ton": "17.35",      # Telegram Premium 3 oy (TON)
    "prem6_ton": "23.14",      # Telegram Premium 6 oy (TON)
    "prem12_ton": "41.93",     # Telegram Premium 1 yil (TON)
    # ---- NFT ombori
    "cur_off_ton": "0",        # 1 = TON o'chirilgan (Mini App va botda ko'rinmaydi, to'lov qabul qilinmaydi)
    "cur_off_stars": "0",      # 1 = Stars o'chirilgan
    "cur_off_j": "1",          # 1 = J🧧 o'chirilgan
    "nft_cols": "3",           # Mini App: NFT kartalari bitta qatorda nechta (2, 3 yoki 4)
    "buy_offer_pct": "70",     # bot NFT ni «oxirgi narx»ning necha foiziga sotib oladi
    "usd_uzs": "12000",        # faqat akkaunt valyutasi USD bo'lsa kerak (1 USD necha so'm)
    "nft_wd_fee_ton": "0.45",  # har bir NFT ni chiqarib olish komissiyasi (TON)
}
