"""Bir martalik: Telegram akkauntingiz sessiyasini (TG_SESSION) yaratadi.
1) https://my.telegram.org → API development tools → api_id va api_hash oling.
2) python make_session.py — telefon raqam va kodni kiriting; chiqqan uzun matnni TG_SESSION sifatida saqlang."""
from telethon import TelegramClient
from telethon.sessions import StringSession

api_id = int(input("api_id: ").strip())
api_hash = input("api_hash: ").strip()
with TelegramClient(StringSession(), api_id, api_hash) as c:
    print("\nTG_API_ID=%s\nTG_API_HASH=%s\nTG_SESSION=%s" % (api_id, api_hash, c.session.save()))
