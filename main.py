import asyncio
import logging
import os
import time

import uvicorn

from aiogram import Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties
from aiogram.types import ErrorEvent

from backup import send_backup
from config import ADMIN_ID, BACKUP_INTERVAL_HOURS, BOT_TOKEN, DB_PATH, LOG_LEVEL
from db import Database
from handlers.admin import menu_router, router as admin_router
from handlers.ads import router as ads_router
from handlers.messaging import router as messaging_router
from pushes import TrackingBot
from handlers.user import router as user_router
from middlewares import AgeMiddleware, SubscriptionMiddleware, ThrottleMiddleware, WorkflowCleanupMiddleware
from notifications import vip_notice_loop
from webapp import create_app

log = logging.getLogger("bot")
_error_alerts: dict[str, float] = {}


async def on_error(event: ErrorEvent, bot: Bot) -> bool:
    """Kutilmagan xatolar: logga yoziladi, foydalanuvchiga xabar beriladi, bosh adminga (soatiga 1 marta) ogohlantiriladi."""
    exc = event.exception
    log.error("Handlerda xato: %r", exc, exc_info=exc)
    update = event.update
    try:
        if update.callback_query:
            await update.callback_query.answer("Xatolik yuz berdi. Birozdan so‘ng qayta urinib ko‘ring.", show_alert=True)
        elif update.message:
            await update.message.answer("Xatolik yuz berdi. Birozdan so‘ng qayta urinib ko‘ring.")
    except Exception:
        pass
    signature = f"{type(exc).__name__}:{exc}"[:200]
    last = _error_alerts.get(signature)
    if last is None or time.monotonic() - last > 3600:
        if len(_error_alerts) > 200:
            _error_alerts.clear()
        _error_alerts[signature] = time.monotonic()
        try:
            await bot.send_message(ADMIN_ID, f"⚠️ Botda xatolik: {signature}")
        except Exception:
            pass
    return True


async def backup_loop(bot: Bot, db: Database) -> None:
    while True:
        await asyncio.sleep(BACKUP_INTERVAL_HOURS * 3600)
        try:
            await send_backup(bot, db, ADMIN_ID, "Avtomatik zaxira nusxa")
        except Exception:
            log.exception("Avtomatik zaxira yuborilmadi")


async def main() -> None:
    logging.basicConfig(level=getattr(logging, LOG_LEVEL, logging.INFO),
                        format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    bot = TrackingBot(BOT_TOKEN, default=DefaultBotProperties(parse_mode=None))
    db = Database(DB_PATH)
    await db.connect()

    dp = Dispatcher()
    dp["db"] = db
    throttle = ThrottleMiddleware()
    dp.message.outer_middleware(throttle)
    dp.callback_query.outer_middleware(throttle)
    age = AgeMiddleware()
    dp.message.outer_middleware(age)
    dp.callback_query.outer_middleware(age)
    subscription = SubscriptionMiddleware()
    dp.message.outer_middleware(subscription)
    dp.callback_query.outer_middleware(subscription)
    dp.message.outer_middleware(WorkflowCleanupMiddleware())
    # Tartib muhim: avval menyu tugmalari, keyin admin, reklama/gift, oxirida oddiy foydalanuvchi
    for router in (messaging_router, menu_router, admin_router, ads_router, user_router):
        dp.include_router(router)
    dp.errors.register(on_error)

    backup_task = None
    notice_task = asyncio.create_task(vip_notice_loop(bot, db))
    web_task = None
    try:
        await bot.delete_webhook(drop_pending_updates=False)
        if BACKUP_INTERVAL_HOURS > 0:
            backup_task = asyncio.create_task(backup_loop(bot, db))

        mini_app = create_app(bot, db, BOT_TOKEN)
        bot_info = await bot.me()
        mini_app.state.bot_username = bot_info.username or ""
        port = int(os.getenv("PORT", "8000"))
        server = uvicorn.Server(uvicorn.Config(
            mini_app, host="0.0.0.0", port=port,
            log_level=LOG_LEVEL.lower(), access_log=False,
        ))
        # Aiogram polling process signal'larini boshqaradi; Uvicorn ikkinchi handler o'rnatmaydi.
        server.install_signal_handlers = lambda: None
        web_task = asyncio.create_task(server.serve())
        log.info("Bot va Mini App server ishga tushdi (baza: %s, port: %s)", DB_PATH, port)
        await dp.start_polling(bot, allowed_updates=dp.resolve_used_update_types())
    finally:
        if web_task:
            # Polling to'xtaganda HTTP server ham tartibli yopiladi.
            server.should_exit = True
            try:
                await asyncio.wait_for(web_task, timeout=10)
            except asyncio.TimeoutError:
                web_task.cancel()
        notice_task.cancel()
        if backup_task:
            backup_task.cancel()
        await db.close()
        await bot.session.close()



if __name__ == "__main__":
    asyncio.run(main())
