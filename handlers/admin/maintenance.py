import logging

from aiogram import Router
from aiogram.filters import Command
from aiogram.types import Message

from services.notifications import local_now, send_backup
from services.permissions import SuperAdminFilter

logger = logging.getLogger(__name__)

router = Router()
router.message.filter(SuperAdminFilter())


@router.message(Command("backup"))
async def manual_backup(message: Message):
    """Bazaning zaxira nusxasini hoziroq so'ragan administratorga yuboradi."""
    await message.answer("💾 Zaxira nusxa tayyorlanmoqda...")

    result = await send_backup(
        message.bot,
        local_now().date(),
        recipients=[message.from_user.id]
    )

    if not result["sent"]:
        await message.answer(
            "Zaxira nusxa serverda saqlandi, lekin Telegram orqali "
            "yuborilmadi (logs/bot.log ga qarang)."
        )