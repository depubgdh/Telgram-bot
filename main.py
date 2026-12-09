"""Bot (polling) va Mini App serverini bitta jarayonda ishga tushiradi."""
import asyncio
import logging

import uvicorn

import config
from bot import bot, dp
from db import init_db
from web import app
import admin  # noqa: F401  (admin panel handlerlarini ro'yxatdan o'tkazadi)
import features  # noqa: F401  (foydalanuvchi bo'limlari)
import uc  # noqa: F401  (UC vaucher ombori)
import gifts  # noqa: F401  (sovg'ani chiqarib olish)
import channelpost  # noqa: F401  (kanalga avtomatik e'lon)
import agent  # noqa: F401  (shaxsiy akkauntda AI avto-javob)
import userprice  # noqa: F401  (akkaunt orqali oxirgi narxni o'qish)
import tonin  # noqa: F401  (NFT ni TON hamyon orqali qabul qilish, oxirgi narx)
import vault  # noqa: F401  (NFT ombori: qabul qilish, sotuvga qo'yish)
import shop  # noqa: F401  (Stars / Premium sotish)


async def keepalive():
    """Render bepul rejasi 15 daqiqa trafiksiz uxlab qoladi: o'z manzilini har 4 daqiqada chaqiramiz."""
    import os
    import httpx
    url = (os.getenv("RENDER_EXTERNAL_URL") or "").rstrip("/")
    if not url:
        return
    while True:
        await asyncio.sleep(240)
        try:
            async with httpx.AsyncClient(timeout=15) as c:
                await c.get(url + "/health")
        except Exception:
            pass


async def main():
    logging.basicConfig(level=logging.INFO)
    await init_db()
    if config.DATABASE_URL.startswith("sqlite"):
        logging.info("Baza: telefondagi bot.db fayli (Termux). Uni o'chirmang — balanslar shu yerda.")
    if config.WEBAPP_URL:   # Termux: tunnel manzili har safar yangi — bot menyusidagi Mini App tugmasi yangilanadi
        try:
            from aiogram.types import MenuButtonWebApp, WebAppInfo
            await bot.set_chat_menu_button(menu_button=MenuButtonWebApp(text="📱 Open App", web_app=WebAppInfo(url=config.WEBAPP_URL)))
            logging.info("Mini App manzili: %s", config.WEBAPP_URL)
        except Exception as e:
            logging.warning("Menyu tugmasi o'rnatilmadi: %s", e)
    else:
        logging.warning("WEBAPP_URL yo'q — Mini App tugmalari ko'rinmaydi (start.sh tunnelni o'zi ulaydi).")
    asyncio.create_task(vault.watcher())
    asyncio.create_task(tonin.watcher())
    asyncio.create_task(channelpost.watcher())
    asyncio.create_task(keepalive())
    asyncio.create_task(agent.watcher())
    server = uvicorn.Server(uvicorn.Config(app, host="0.0.0.0", port=config.PORT, log_level="info"))
    await asyncio.gather(
        server.serve(),
        dp.start_polling(bot, allowed_updates=["message", "callback_query", "chat_join_request",
                                               "pre_checkout_query", "business_connection", "business_message"]),
    )


if __name__ == "__main__":
    asyncio.run(main())
