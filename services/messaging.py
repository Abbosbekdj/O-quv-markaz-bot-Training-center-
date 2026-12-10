import logging

from aiogram import Bot
from aiogram.exceptions import TelegramAPIError

logger = logging.getLogger(__name__)


async def safe_send(bot: Bot, chat_id: int, text: str, **kwargs) -> bool:
    """
    Xabar yuboradi. Foydalanuvchi botni bloklagan yoki chat topilmasa,
    xatolik ko'tarmaydi, False qaytaradi.
    """
    try:
        await bot.send_message(chat_id, text, **kwargs)
        return True
    except TelegramAPIError as error:
        logger.warning(
            "Xabar yuborilmadi (chat_id=%s): %s", chat_id, error
        )
        return False