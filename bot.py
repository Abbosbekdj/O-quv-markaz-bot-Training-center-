import asyncio
import logging
import os
from logging.handlers import RotatingFileHandler

from aiogram import Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.types import ErrorEvent

from config import ACADEMY_NAME, ADMIN_IDS, BOT_TOKEN
from database.db import init_db
from handlers.admin import router as admin_router
from handlers.application_status import router as application_status_router
from handlers.contact import router as contact_router
from handlers.courses import router as courses_router
from handlers.prices import router as prices_router
from handlers.registration import router as registration_router
from handlers.schedule import router as schedule_router
from handlers.start import router as start_router
from handlers.tests import router as tests_router
from services.notifications import start_background_jobs

logger = logging.getLogger(__name__)


def setup_logging():
    """Loglar ham konsolga, ham logs/bot.log fayliga yoziladi."""
    os.makedirs("logs", exist_ok=True)

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
        handlers=[
            logging.StreamHandler(),
            RotatingFileHandler(
                "logs/bot.log",
                maxBytes=2_000_000,
                backupCount=3,
                encoding="utf-8",
            ),
        ],
    )


async def on_error(event: ErrorEvent, bot: Bot):
    """
    Handlerlarda ushlanmagan har qanday xatoni logga yozadi,
    foydalanuvchiga xabar beradi va bosh administratorga bildiradi.
    """
    logger.error(
        "Ushlanmagan xatolik", exc_info=event.exception
    )

    update = event.update

    # Foydalanuvchiga: tugma "aylanib" qolmasin, jim qolmasin
    try:
        if update.callback_query:
            await update.callback_query.answer(
                "Xatolik yuz berdi. Qayta urinib ko'ring.",
                show_alert=True,
            )
        elif update.message:
            await update.message.answer(
                "⚠️ Xatolik yuz berdi. Iltimos, qayta urinib ko'ring."
            )
    except Exception:
        logger.exception("Foydalanuvchiga xato xabari yuborilmadi")

    # Bosh administratorga qisqa xabar (matnsiz: HTML xatosi bo'lmasin)
    if ADMIN_IDS:
        try:
            await bot.send_message(
                ADMIN_IDS[0],
                f"⚠️ Botda xatolik: {type(event.exception).__name__}: "
                f"{str(event.exception)[:300]}\n"
                "To'liq ma'lumot: logs/bot.log",
                parse_mode=None,
            )
        except Exception:
            logger.exception("Administratorga xato xabari yuborilmadi")

    return True


async def main():
    setup_logging()

    # Jadvallar va migratsiyalar
    await init_db()

    bot = Bot(
        token=BOT_TOKEN,
        default=DefaultBotProperties(parse_mode=ParseMode.HTML),
    )

    dp = Dispatcher(storage=MemoryStorage())

    dp.errors.register(on_error)

    # Admin router oxirida: boshqa routerlarga to'sqinlik qilmasin
    dp.include_router(start_router)
    dp.include_router(courses_router)
    dp.include_router(registration_router)
    dp.include_router(schedule_router)
    dp.include_router(prices_router)
    dp.include_router(contact_router)
    dp.include_router(application_status_router)
    dp.include_router(tests_router)
    dp.include_router(admin_router)

    logger.info("%s boti ishga tushdi!", ACADEMY_NAME)

    # Kunlik eslatmalar, xulosa va zaxira nusxa
    background_jobs = start_background_jobs(bot)

    try:
        await dp.start_polling(
            bot,
            allowed_updates=dp.resolve_used_update_types(),
        )
    finally:
        background_jobs.cancel()
        await bot.session.close()


if __name__ == "__main__":
    asyncio.run(main())