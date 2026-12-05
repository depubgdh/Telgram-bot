# -*- coding: utf-8 -*-
"""
NFT / Stars / Premium bot — Termux uchun.
Faqat bitta kutubxona kerak:  pip install requests
Ishga tushirish:              python bot.py
"""
import os, json, time, sqlite3, threading, html, re, traceback
import requests

# ===================== SOZLAMALAR =====================
BOT_TOKEN       = os.getenv("BOT_TOKEN", "BU_YERGA_BOT_TOKEN")
ADMIN_IDS       = [6942515055]          # admin Telegram ID lari
GIFT_ACCOUNT_ID = 0                     # NFT qabul qiladigan akkaunt ID (0 = admin akkaunti)
TON_WALLET      = "BU_YERGA_TON_HAMYON_MANZILI"
TONCENTER_KEY   = ""                    # ixtiyoriy (toncenter.com dan bepul key)
NFT_WITHDRAW_FEE = 0.45                 # NFT chiqarib olish komissiyasi (TON)
DB_FILE         = "bot.db"
# ======================================================

API = "https://api.telegram.org/bot%s/" % BOT_TOKEN
NANO = 10 ** 9
PREMIUM_STARS = {3: 1000, 6: 1500, 12: 2500}   # Telegram talab qiladigan Stars narxi


# ---------------- Telegram API ----------------
def api(method, **params):
    data = {}
    for k, v in params.items():
        if v is None:
            continue
        data[k] = json.dumps(v) if isinstance(v, (dict, list, bool)) else v
    try:
        r = requests.post(API + method, data=data, timeout=70).json()
    except Exception as e:
        r = {"ok": False, "description": str(e)}
    if not r.get("ok") and method != "getUpdates":
        print("[API xato]", method, r.get("description"))
    return r


def send(chat, text, kb=None):
    return api("sendMessage", chat_id=chat, text=text, parse_mode="HTML",
               reply_markup=kb, disable_web_page_preview=True)


def ikb(rows):
    return {"inline_keyboard": [[{"text": t, "callback_data": d} for t, d in row] for row in rows]}


def esc(s):
    return html.escape(str(s or ""))


# ---------------- Baza ----------------
db = sqlite3.connect(DB_FILE, check_same_thread=False)
db.row_factory = sqlite3.Row
dblock = threading.RLock()


def q(sql, args=()):
    with dblock:
        cur = db.execute(sql, args)
        db.commit()
        return cur


def one(sql, args=()):
    return q(sql, args).fetchone()


def many(sql, args=()):
    return q(sql, args).fetchall()


q("""CREATE TABLE IF NOT EXISTS users(id INTEGER PRIMARY KEY, username TEXT, name TEXT,
     bal INTEGER DEFAULT 0, created INTEGER)""")
q("""CREATE TABLE IF NOT EXISTS nfts(id INTEGER PRIMARY KEY AUTOINCREMENT, ogid TEXT UNIQUE,
     owner INTEGER, title TEXT, slug TEXT, num INTEGER, status TEXT DEFAULT 'held',
     price INTEGER, tstars INTEGER DEFAULT 0, added INTEGER)""")
q("CREATE TABLE IF NOT EXISTS deposits(hash TEXT PRIMARY KEY, uid INTEGER, amount INTEGER, t INTEGER)")
q("""CREATE TABLE IF NOT EXISTS orders(id INTEGER PRIMARY KEY AUTOINCREMENT, uid INTEGER, kind TEXT,
     info TEXT, amount INTEGER, status TEXT DEFAULT 'new', t INTEGER)""")
q("CREATE TABLE IF NOT EXISTS settings(k TEXT PRIMARY KEY, v TEXT)")

DEFAULTS = {"star_price": "0.0115", "p3": "17.35", "p6": "23.14", "p12": "41.93",
            "biz_conn": "", "gift_username": "", "gifts_init": "", "ton_init": ""}


def S(k):
    r = one("SELECT v FROM settings WHERE k=?", (k,))
    return r["v"] if r else DEFAULTS.get(k, "")


def setS(k, v):
    q("INSERT OR REPLACE INTO settings(k,v) VALUES(?,?)", (k, str(v)))


# ---------------- Pul ----------------
def ton(n):
    return ("%.4f" % ((n or 0) / NANO)).rstrip("0").rstrip(".")


def to_nano(x):
    return int(round(float(x) * NANO))


def num(text):
    try:
        return float(text.replace(",", ".").strip())
    except Exception:
        return None


def bal(uid):
    r = one("SELECT bal FROM users WHERE id=?", (uid,))
    return r["bal"] if r else 0


def add_bal(uid, n):
    q("UPDATE users SET bal=bal+? WHERE id=?", (n, uid))


def take_bal(uid, n):
    return q("UPDATE users SET bal=bal-? WHERE id=? AND bal>=?", (n, uid, n)).rowcount == 1


def ensure_user(u):
    q("INSERT OR IGNORE INTO users(id,username,name,created) VALUES(?,?,?,?)",
      (u["id"], u.get("username"), u.get("first_name", ""), int(time.time())))
    q("UPDATE users SET username=?, name=? WHERE id=?",
      (u.get("username"), u.get("first_name", ""), u["id"]))


def find_user(username):
    return one("SELECT * FROM users WHERE lower(username)=lower(?)", (username.lstrip("@"),))


def to_admins(text, kb=None):
    for a in ADMIN_IDS:
        send(a, text, kb)


# ---------------- Menyu ----------------
MAIN = {"keyboard": [["💎 Balans", "➕ To'ldirish"],
                     ["⭐ Stars", "👑 Premium"],
                     ["🛒 NFT bozor", "🖼 Mening NFTlarim"],
                     ["🎁 NFT qo'shish", "📤 TON yechish"]],
        "resize_keyboard": True}

state = {}


def m_balance(uid):
    n = one("SELECT COUNT(*) c FROM nfts WHERE owner=? AND status IN ('held','listed')", (uid,))["c"]
    send(uid, f"💎 Balans: <b>{ton(bal(uid))} TON</b>\n🖼 NFTlaringiz: <b>{n}</b> ta\n🆔 ID: <code>{uid}</code>")


def m_topup(uid):
    if TON_WALLET.startswith("BU_YERGA"):
        return send(uid, "To'ldirish hali sozlanmagan.")
    kb = {"inline_keyboard": [[{"text": "💎 Tonkeeper orqali to'lash",
                                "url": f"https://app.tonkeeper.com/transfer/{TON_WALLET}?text={uid}"}]]}
    send(uid, "➕ <b>Balansni to'ldirish — 0% komissiya</b>\n\n"
              f"Hamyon:\n<code>{TON_WALLET}</code>\n\n"
              f"Izoh (comment / memo) ga albatta yozing:\n<code>{uid}</code>\n\n"
              "Pul 1 daqiqa ichida avtomatik tushadi. Izohsiz yuborilgan pul tushmaydi!", kb)


def m_stars(uid):
    p = float(S("star_price"))
    send(uid, f"⭐ <b>Telegram Stars sotib olish</b>\n1 ⭐ = {p} TON\nMiqdorni tanlang (50 dan 100 000 gacha):",
         ikb([[("⭐ 50", "st:50"), ("⭐ 100", "st:100"), ("⭐ 250", "st:250")],
              [("⭐ 500", "st:500"), ("⭐ 1000", "st:1000"), ("✏️ Boshqa", "st:x")]]))


def m_premium(uid):
    send(uid, "👑 <b>Telegram Premium sotib olish</b>\nO'zingizga yoki do'stingizga. Muddatni tanlang:",
         ikb([[(f"3 oy — {S('p3')} TON", "pr:3")],
              [(f"6 oy — {S('p6')} TON", "pr:6")],
              [(f"1 yil — {S('p12')} TON", "pr:12")]]))


def m_nft_add(uid):
    if not S("biz_conn"):
        return send(uid, "NFT qabul qilish hali yoqilmagan. Admin sozlamoqda, birozdan keyin urinib ko'ring.")
    acc = S("gift_username")
    send(uid, "🎁 <b>NFT qo'shish</b>\n\n"
              f"1. NFT (sovg'a) ni shu akkauntga yuboring: <b>@{esc(acc)}</b>\n"
              "2. «Mening nomimni yashirish» ni YOQMANG — bot sizni shu orqali taniydi.\n"
              "3. 1 daqiqa ichida NFT «🖼 Mening NFTlarim» da paydo bo'ladi.\n\n"
              "NFT bot hisobida xavfsiz saqlanadi. Sotuvga qo'yishingiz yoki "
              f"istalgan payt chiqarib olishingiz mumkin (komissiya {NFT_WITHDRAW_FEE} TON).")


def m_my_nfts(uid):
    rows = many("SELECT * FROM nfts WHERE owner=? AND status IN ('held','listed') ORDER BY id DESC", (uid,))
    if not rows:
        return send(uid, "Sizda hali NFT yo'q. «🎁 NFT qo'shish» orqali qo'shing.")
    btns = [[(("🏷 " if r["status"] == "listed" else "") + f"{r['title']} #{r['num']}", f"nft:{r['id']}")]
            for r in rows[:50]]
    send(uid, f"🖼 Sizning NFTlaringiz ({len(rows)} ta):", ikb(btns))


def m_market(uid):
    rows = many("SELECT * FROM nfts WHERE status='listed' ORDER BY price ASC LIMIT 50")
    if not rows:
        return send(uid, "🛒 Bozorda hozircha NFT yo'q.")
    btns = [[(f"{r['title']} #{r['num']} — {ton(r['price'])} TON", f"mk:{r['id']}")] for r in rows]
    send(uid, "🛒 <b>NFT bozor</b> — arzonidan boshlab:", ikb(btns))


def m_withdraw(uid):
    state[uid] = {"step": "wd_amount"}
    send(uid, f"📤 Qancha TON yechasiz?\nBalans: <b>{ton(bal(uid))} TON</b>")


MENU = {"💎 Balans": m_balance, "➕ To'ldirish": m_topup, "⭐ Stars": m_stars,
        "👑 Premium": m_premium, "🎁 NFT qo'shish": m_nft_add, "🖼 Mening NFTlarim": m_my_nfts,
        "🛒 NFT bozor": m_market, "📤 TON yechish": m_withdraw}


# ---------------- Stars / Premium ----------------
def ask_recipient(uid, st):
    st["step"] = "recipient"
    state[uid] = st
    send(uid, "Kimga? Telegram username yozing (masalan <code>@durov</code>) yoki tugmani bosing:",
         ikb([[("👤 O'zimga (Buy for me)", "me")]]))


def ask_confirm(uid, st):
    if st["kind"] == "stars":
        st["price"] = to_nano(st["qty"] * float(S("star_price")))
        what = f"⭐ {st['qty']} Stars"
    else:
        st["price"] = to_nano(S("p%d" % st["months"]))
        what = f"👑 Premium — {st['months']} oy"
    st["step"] = "confirm"
    state[uid] = st
    to = "@" + st["to"] if st.get("to") else "o'zingizga"
    send(uid, f"{what}\nKimga: <b>{esc(to)}</b>\nNarxi: <b>{ton(st['price'])} TON</b>\n"
              f"Balans: {ton(bal(uid))} TON\n\n"
              "📜 Shartlar: username to'g'riligi uchun o'zingiz javobgarsiz, bajarilgan buyurtma qaytarilmaydi.",
         ikb([[("✅ Shartlarga roziman — sotib olish", "buy")], [("❌ Bekor qilish", "cancel")]]))


def finalize(uid, st):
    if not take_bal(uid, st["price"]):
        return "Balans yetarli emas"
    # Premium: agar oluvchi botda bo'lsa — avtomatik (botning Stars balansidan)
    if st["kind"] == "premium" and st.get("to_id"):
        r = api("giftPremiumSubscription", user_id=st["to_id"], month_count=st["months"],
                star_count=PREMIUM_STARS[st["months"]])
        if r.get("ok"):
            send(uid, f"✅ Premium {st['months']} oy faollashtirildi!")
            return
    what = f"{st['qty']} Stars" if st["kind"] == "stars" else f"Premium {st['months']} oy"
    info = f"{what} → @{st.get('to') or '-'} (id {st.get('to_id') or '-'})"
    oid = q("INSERT INTO orders(uid,kind,info,amount,t) VALUES(?,?,?,?,?)",
            (uid, st["kind"], info, st["price"], int(time.time()))).lastrowid
    send(uid, f"✅ Buyurtma #{oid} qabul qilindi. Tez orada bajariladi.")
    to_admins(f"🆕 Buyurtma #{oid}\n👤 <code>{uid}</code>\n{esc(info)}\n💎 {ton(st['price'])} TON",
              ikb([[("✅ Bajarildi", f"ao:{oid}"), ("❌ Rad (pul qaytadi)", f"an:{oid}")]]))


# ---------------- NFT amallari ----------------
def nft_card(uid, nid):
    n = one("SELECT * FROM nfts WHERE id=?", (nid,))
    if not n or n["owner"] != uid or n["status"] not in ("held", "listed"):
        return "NFT topilmadi"
    link = f"https://t.me/nft/{n['slug']}"
    if n["status"] == "listed":
        st = f"🏷 Sotuvda: <b>{ton(n['price'])} TON</b>"
        kb = [[("✏️ Narxni o'zgartirish", f"sell:{nid}")], [("🚫 Sotuvdan olish", f"unl:{nid}")]]
    else:
        st = "📦 Bot hisobida xavfsiz saqlanmoqda"
        kb = [[("💰 Sotuvga qo'yish", f"sell:{nid}")],
              [(f"📤 Chiqarib olish ({NFT_WITHDRAW_FEE} TON)", f"wdn:{nid}")]]
    send(uid, f"🎁 <b>{esc(n['title'])} #{n['num']}</b>\n{link}\n\n{st}", ikb(kb))


def buy_nft(uid, nid):
    with dblock:
        n = one("SELECT * FROM nfts WHERE id=?", (nid,))
        if not n or n["status"] != "listed":
            return "Bu NFT allaqachon sotilgan"
        if n["owner"] == uid:
            return "Bu o'zingizning NFT"
        if not take_bal(uid, n["price"]):
            return "Balans yetarli emas"
        add_bal(n["owner"], n["price"])          # 0% komissiya — hammasi sotuvchiga
        q("UPDATE nfts SET owner=?, status='held', price=NULL WHERE id=?", (uid, nid))
    send(uid, f"✅ <b>{esc(n['title'])} #{n['num']}</b> sizniki! «🖼 Mening NFTlarim» da.")
    send(n["owner"], f"💰 <b>{esc(n['title'])} #{n['num']}</b> sotildi! +{ton(n['price'])} TON balansingizda.")


def ask_nft_confirm(uid, st):
    n = one("SELECT * FROM nfts WHERE id=?", (st["nft"],))
    st["step"] = "nft_confirm"
    state[uid] = st
    to = "@" + st["to"] if st.get("to") else "o'zingizga"
    send(uid, f"📤 <b>{esc(n['title'])} #{n['num']}</b> → {esc(to)}\nKomissiya: <b>{NFT_WITHDRAW_FEE} TON</b>",
         ikb([[("✅ Tasdiqlayman", "nftok")], [("❌ Bekor qilish", "cancel")]]))


def nft_withdraw(uid, st):
    n = one("SELECT * FROM nfts WHERE id=?", (st["nft"],))
    if not n or n["owner"] != uid or n["status"] != "held":
        return "NFT topilmadi yoki sotuvda (avval sotuvdan oling)"
    fee = to_nano(NFT_WITHDRAW_FEE)
    if not take_bal(uid, fee):
        return f"Komissiya uchun balansda {NFT_WITHDRAW_FEE} TON bo'lishi kerak"
    if q("UPDATE nfts SET status='sending' WHERE id=? AND status='held'", (n["id"],)).rowcount != 1:
        add_bal(uid, fee)
        return "Xatolik, qayta urinib ko'ring"
    r = api("transferGift", business_connection_id=S("biz_conn"), owned_gift_id=n["ogid"],
            new_owner_chat_id=st["to_id"], star_count=n["tstars"] or None)
    if r.get("ok"):
        q("UPDATE nfts SET status='gone' WHERE id=?", (n["id"],))
        send(uid, f"✅ <b>{esc(n['title'])} #{n['num']}</b> yuborildi!")
    else:
        q("UPDATE nfts SET status='held' WHERE id=?", (n["id"],))
        add_bal(uid, fee)
        send(uid, "❌ Yuborib bo'lmadi, komissiya qaytarildi. Admin tekshiradi.")
        to_admins(f"⚠️ NFT #{n['id']} yuborilmadi: {esc(r.get('description'))}")


# ---------------- Matnli qadamlar ----------------
USER_RE = re.compile(r"^@?[A-Za-z0-9_]{4,32}$")


def on_state(uid, st, text):
    step = st["step"]
    if step == "st_amount":
        v = num(text)
        if not v or int(v) != v or not 50 <= v <= 100000:
            return send(uid, "50 dan 100 000 gacha butun son yozing:")
        return ask_recipient(uid, {"kind": "stars", "qty": int(v)})

    if step == "recipient":
        if not USER_RE.match(text):
            return send(uid, "Username noto'g'ri. Masalan: <code>@durov</code>")
        st["to"] = text.lstrip("@")
        u = find_user(st["to"])
        st["to_id"] = u["id"] if u else None
        return ask_confirm(uid, st)

    if step == "sell_price":
        v = num(text)
        if not v or v <= 0:
            return send(uid, "Narxni TON da yozing, masalan: <code>12.5</code>")
        c = q("UPDATE nfts SET status='listed', price=? WHERE id=? AND owner=? AND status IN ('held','listed')",
              (to_nano(v), st["nft"], uid)).rowcount
        state.pop(uid, None)
        return send(uid, f"✅ Sotuvga qo'yildi: {v} TON. Sotilganda pul darhol balansingizga tushadi."
                    if c else "NFT topilmadi.")

    if step == "nft_to":
        if not USER_RE.match(text):
            return send(uid, "Username noto'g'ri. Masalan: <code>@durov</code>")
        u = find_user(text)
        if not u:
            return send(uid, "Bu foydalanuvchi botga /start bosmagan. Avval u botga kirsin.")
        st.update(to=u["username"], to_id=u["id"])
        return ask_nft_confirm(uid, st)

    if step == "wd_amount":
        v = num(text)
        if not v or v <= 0 or to_nano(v) > bal(uid):
            return send(uid, f"Noto'g'ri summa. Balans: {ton(bal(uid))} TON")
        st.update(step="wd_addr", amt=to_nano(v))
        return send(uid, "TON hamyon manzilingizni yuboring:")

    if step == "wd_addr":
        if len(text) < 40 or " " in text:
            return send(uid, "Manzil noto'g'ri, qayta yuboring:")
        state.pop(uid, None)
        if not take_bal(uid, st["amt"]):
            return send(uid, "Balans yetarli emas.")
        oid = q("INSERT INTO orders(uid,kind,info,amount,t) VALUES(?,?,?,?,?)",
                (uid, "ton", text, st["amt"], int(time.time()))).lastrowid
        send(uid, f"✅ So'rov #{oid} yuborildi. Admin tasdiqlagach TON hamyoningizga tushadi.")
        return to_admins(f"📤 TON yechish #{oid}\n👤 <code>{uid}</code>\n💎 {ton(st['amt'])} TON\n"
                         f"Manzil: <code>{esc(text)}</code>",
                         ikb([[("✅ Yuborildi", f"ao:{oid}"), ("❌ Rad (pul qaytadi)", f"an:{oid}")]]))


# ---------------- Admin ----------------
ADMIN_HELP = ("👨‍💼 <b>Admin buyruqlari</b>\n"
              "/stats — statistika\n/orders — kutilayotgan buyurtmalar\n"
              "/addbal ID TON — balans qo'shish (manfiy ham bo'ladi)\n"
              "/set star_price 0.0115 — 1 Stars narxi (TON)\n"
              "/set p3 17.35 | /set p6 23.14 | /set p12 41.93 — Premium narxlari\n"
              "/assign NFT_ID USER_ID — egasi noma'lum NFT ni biriktirish\n\n"
              "NFT qabul qilish: Telegram → Sozlamalar → Telegram Business → Chatbotlar → shu botni ulang "
              "(sovg'alarni ko'rish va o'tkazish ruxsatlarini yoqing).")


def admin_cmd(uid, text):
    p = text.split()
    c = p[0].lower()
    if c == "/admin":
        send(uid, ADMIN_HELP)
    elif c == "/stats":
        u = one("SELECT COUNT(*) c, COALESCE(SUM(bal),0) s FROM users")
        n = one("SELECT COUNT(*) c FROM nfts WHERE status IN ('held','listed')")["c"]
        o = one("SELECT COUNT(*) c FROM orders WHERE status='new'")["c"]
        send(uid, f"👥 Foydalanuvchilar: {u['c']}\n💎 Jami balans: {ton(u['s'])} TON\n"
                  f"🖼 Saqlanayotgan NFT: {n}\n🆕 Kutilayotgan buyurtma: {o}\n"
                  f"🔗 Business: {'ulangan @' + S('gift_username') if S('biz_conn') else 'ulanmagan'}")
    elif c == "/orders":
        rows = many("SELECT * FROM orders WHERE status='new' ORDER BY id LIMIT 20")
        if not rows:
            send(uid, "Kutilayotgan buyurtma yo'q.")
        for r in rows:
            send(uid, f"#{r['id']} [{r['kind']}] 👤 <code>{r['uid']}</code>\n{esc(r['info'])}\n💎 {ton(r['amount'])} TON",
                 ikb([[("✅ Bajarildi", f"ao:{r['id']}"), ("❌ Rad", f"an:{r['id']}")]]))
    elif c == "/addbal" and len(p) == 3 and num(p[2]) is not None:
        add_bal(int(p[1]), to_nano(num(p[2])))
        send(uid, f"✅ {p[1]} balansi: {ton(bal(int(p[1])))} TON")
    elif c == "/set" and len(p) == 3 and p[1] in ("star_price", "p3", "p6", "p12") and num(p[2]):
        setS(p[1], num(p[2]))
        send(uid, f"✅ {p[1]} = {num(p[2])}")
    elif c == "/assign" and len(p) == 3:
        q("UPDATE nfts SET owner=?, status='held' WHERE id=?", (int(p[2]), int(p[1])))
        send(uid, "✅ Biriktirildi")
        send(int(p[2]), "🎁 Sizga NFT biriktirildi. «🖼 Mening NFTlarim» ni oching.")
    else:
        return False
    return True


def admin_order(aid, oid, ok):
    o = one("SELECT * FROM orders WHERE id=?", (oid,))
    if not o or q("UPDATE orders SET status=? WHERE id=? AND status='new'",
                  ("done" if ok else "rejected", oid)).rowcount != 1:
        return "Allaqachon ko'rib chiqilgan"
    if ok:
        send(o["uid"], f"✅ #{oid} bajarildi!")
    else:
        add_bal(o["uid"], o["amount"])
        send(o["uid"], f"❌ #{oid} rad etildi. {ton(o['amount'])} TON balansingizga qaytarildi.")
    return "Bajarildi" if ok else "Rad etildi, pul qaytarildi"


# ---------------- Callback ----------------
def on_callback(c):
    uid = c["from"]["id"]
    ensure_user(c["from"])
    d = c.get("data", "")
    alert = None
    try:
        res = handle_cb(uid, d, c["from"])
        alert = res if isinstance(res, str) else None
    except Exception:
        traceback.print_exc()
    finally:
        api("answerCallbackQuery", callback_query_id=c["id"], text=alert, show_alert=bool(alert))


def handle_cb(uid, d, frm):
    key, _, arg = d.partition(":")
    st = state.get(uid)
    if key == "st":
        if arg == "x":
            state[uid] = {"step": "st_amount"}
            return send(uid, "Nechta Stars? (50 – 100 000):") and None
        return ask_recipient(uid, {"kind": "stars", "qty": int(arg)}) and None
    if key == "pr":
        return ask_recipient(uid, {"kind": "premium", "months": int(arg)}) and None
    if key == "me":
        if not st or st.get("step") != "recipient":
            return "Qaytadan boshlang"
        if st["kind"] == "stars" and not frm.get("username"):
            return "Stars uchun profilingizga username qo'ying"
        st.update(to=frm.get("username"), to_id=uid)
        ask_confirm(uid, st)
        return None
    if key == "buy":
        if not st or st.get("step") != "confirm":
            return "Muddati o'tgan, qaytadan boshlang"
        state.pop(uid, None)
        return finalize(uid, st)
    if key == "cancel":
        state.pop(uid, None)
        send(uid, "Bekor qilindi.", MAIN)
        return None
    if key == "nft":
        return nft_card(uid, int(arg))
    if key == "sell":
        state[uid] = {"step": "sell_price", "nft": int(arg)}
        send(uid, "💰 Narxni TON da yozing (cheklov yo'q, komissiya 0%):")
        return None
    if key == "unl":
        q("UPDATE nfts SET status='held', price=NULL WHERE id=? AND owner=? AND status='listed'", (int(arg), uid))
        send(uid, "✅ Sotuvdan olindi.")
        return None
    if key == "wdn":
        if not S("biz_conn"):
            return "Chiqarish vaqtincha ishlamayapti"
        state[uid] = {"step": "nft_to", "kind": "nftwd", "nft": int(arg)}
        send(uid, "Kimga yuborilsin? Username yozing yoki tugmani bosing:",
             ikb([[("👤 O'zimga", f"wdme:{arg}")]]))
        return None
    if key == "wdme":
        ask_nft_confirm(uid, {"kind": "nftwd", "nft": int(arg), "to": frm.get("username"), "to_id": uid})
        return None
    if key == "nftok":
        if not st or st.get("step") != "nft_confirm":
            return "Muddati o'tgan, qaytadan boshlang"
        state.pop(uid, None)
        return nft_withdraw(uid, st)
    if key == "mk":
        n = one("SELECT * FROM nfts WHERE id=? AND status='listed'", (int(arg),))
        if not n:
            return "Bu NFT sotilgan"
        send(uid, f"🎁 <b>{esc(n['title'])} #{n['num']}</b>\nhttps://t.me/nft/{n['slug']}\n\n"
                  f"Narxi: <b>{ton(n['price'])} TON</b>\nBalansingiz: {ton(bal(uid))} TON",
             ikb([[("🛒 Sotib olish", f"buyn:{arg}")]]))
        return None
    if key == "buyn":
        return buy_nft(uid, int(arg))
    if key in ("ao", "an") and uid in ADMIN_IDS:
        return admin_order(uid, int(arg), key == "ao")
    return None


# ---------------- Xabar ----------------
WELCOME = ("👋 Xush kelibsiz!\n\n"
           "⭐ Stars va 👑 Premium sotib oling\n🎁 NFT larni xavfsiz saqlang, soting va sotib oling\n"
           "➕ To'ldirish — 0% komissiya\n\nMenyudan tanlang 👇")


def on_message(m):
    if m["chat"]["type"] != "private" or "from" not in m:
        return
    u = m["from"]
    uid = u["id"]
    ensure_user(u)
    text = (m.get("text") or "").strip()
    if text.startswith("/start"):
        state.pop(uid, None)
        return send(uid, WELCOME, MAIN)
    if uid in ADMIN_IDS and text.startswith("/") and admin_cmd(uid, text):
        return
    if text in MENU:
        state.pop(uid, None)
        return MENU[text](uid)
    st = state.get(uid)
    if st:
        return on_state(uid, st, text)
    send(uid, "Menyudan tanlang 👇", MAIN)


def on_business(bc):
    uid = bc["user"]["id"]
    if uid not in ADMIN_IDS and uid != GIFT_ACCOUNT_ID:
        return
    if bc.get("is_enabled"):
        setS("biz_conn", bc["id"])
        setS("gift_username", bc["user"].get("username", ""))
        setS("gifts_init", "")
        rights = bc.get("rights") or {}
        warn = ""
        if not rights.get("can_view_gifts_and_stars") or not rights.get("can_transfer_and_upgrade_gifts"):
            warn = "\n⚠️ «Sovg'alarni ko'rish» va «Sovg'alarni o'tkazish» ruxsatlarini yoqing!"
        to_admins("✅ Business akkaunt ulandi. NFT qabul qilish ishlayapti." + warn)
    else:
        setS("biz_conn", "")
        to_admins("⚠️ Business akkaunt uzildi. NFT qabul qilish to'xtadi.")


# ---------------- Fon jarayonlari ----------------
def register_gift(g, first_run):
    ogid = g["owned_gift_id"]
    if one("SELECT 1 FROM nfts WHERE ogid=?", (ogid,)):
        return
    gift = g.get("gift") or {}
    slug = gift.get("name", "")
    title = gift.get("base_name") or slug
    number = gift.get("number", 0)
    sender = g.get("sender_user") or {}
    owner = 0 if first_run else sender.get("id", 0)
    status = "system" if first_run else "held"   # akkauntdagi eski NFTlar hech kimga berilmaydi
    if owner:
        ensure_user(sender)
    q("INSERT OR IGNORE INTO nfts(ogid,owner,title,slug,num,status,tstars,added) VALUES(?,?,?,?,?,?,?,?)",
      (ogid, owner, title, slug, number, status, g.get("transfer_star_count", 0), int(time.time())))
    if first_run:
        return
    if owner:
        send(owner, f"✅ NFT qabul qilindi: <b>{esc(title)} #{number}</b>\n«🖼 Mening NFTlarim» da ko'ring.")
    else:
        nid = one("SELECT id FROM nfts WHERE ogid=?", (ogid,))["id"]
        to_admins(f"⚠️ Yuboruvchisi yashirin NFT keldi: {esc(title)} #{number}\n"
                  f"Biriktirish: <code>/assign {nid} USER_ID</code>")


def gift_watcher():
    while True:
        try:
            bc = S("biz_conn")
            if bc:
                first = not S("gifts_init")
                offset, ok = None, True
                while True:
                    r = api("getBusinessAccountGifts", business_connection_id=bc, limit=100, offset=offset)
                    if not r.get("ok"):
                        ok = False
                        break
                    res = r["result"]
                    for g in res.get("gifts", []):
                        if g.get("type") == "unique":
                            register_gift(g, first)
                    offset = res.get("next_offset")
                    if not offset:
                        break
                if first and ok:
                    setS("gifts_init", "1")
        except Exception:
            traceback.print_exc()
        time.sleep(30)


def ton_watcher():
    while True:
        try:
            if not TON_WALLET.startswith("BU_YERGA"):
                first = not S("ton_init")
                hdr = {"X-API-Key": TONCENTER_KEY} if TONCENTER_KEY else {}
                r = requests.get("https://toncenter.com/api/v2/getTransactions",
                                 params={"address": TON_WALLET, "limit": 50}, headers=hdr, timeout=30).json()
                if r.get("ok"):
                    for tx in r.get("result", []):
                        im = tx.get("in_msg") or {}
                        val = int(im.get("value") or 0)
                        memo = (im.get("message") or "").strip()
                        h = tx["transaction_id"]["hash"]
                        if val <= 0 or not im.get("source") or not memo.isdigit():
                            continue
                        uid = int(memo)
                        if not one("SELECT 1 FROM users WHERE id=?", (uid,)):
                            continue
                        if q("INSERT OR IGNORE INTO deposits VALUES(?,?,?,?)",
                             (h, uid, val, int(time.time()))).rowcount == 1 and not first:
                            add_bal(uid, val)   # 0% komissiya
                            send(uid, f"✅ +{ton(val)} TON balansingizga tushdi!")
                    if first:
                        setS("ton_init", "1")
        except Exception:
            traceback.print_exc()
        time.sleep(20)


# ---------------- Asosiy sikl ----------------
def main():
    me = api("getMe")
    if not me.get("ok"):
        print("❌ BOT_TOKEN noto'g'ri! bot.py ichida tokenni tekshiring.")
        return
    api("deleteWebhook")
    print("✅ Bot ishga tushdi: @" + me["result"]["username"])
    threading.Thread(target=ton_watcher, daemon=True).start()
    threading.Thread(target=gift_watcher, daemon=True).start()
    offset = 0
    while True:
        r = api("getUpdates", offset=offset, timeout=50,
                allowed_updates=["message", "callback_query", "business_connection"])
        if not r.get("ok"):
            time.sleep(3)
            continue
        for up in r["result"]:
            offset = up["update_id"] + 1
            try:
                if "message" in up:
                    on_message(up["message"])
                elif "callback_query" in up:
                    on_callback(up["callback_query"])
                elif "business_connection" in up:
                    on_business(up["business_connection"])
            except Exception:
                traceback.print_exc()


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("Bot to'xtatildi.")
