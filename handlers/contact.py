from aiogram import F, Router
from aiogram.types import LinkPreviewOptions, Message

from config import (
    ACADEMY_ADDRESS,
    ACADEMY_NAME,
    ADMIN_PHONE,
    ADMIN_USERNAME,
)
from services.text import esc

router = Router()


@router.message(F.text == "📞 Bog'lanish")
async def show_contact(message: Message):
    text = f"📞 <b>{esc(ACADEMY_NAME)} bilan bog'lanish</b>\n\n"

    if ADMIN_PHONE:
        text += f"📱 Telefon: <code>{esc(ADMIN_PHONE)}</code>\n"

    if ADMIN_USERNAME:
        username = ADMIN_USERNAME.lstrip("@")
        text += (
            "✈️ Telegram: "
            f'<a href="https://t.me/{username}">'
            f"@{esc(username)}</a>\n"
        )

    if ACADEMY_ADDRESS:
        text += f"📍 Manzil: {esc(ACADEMY_ADDRESS)}\n"

    if not any([ADMIN_PHONE, ADMIN_USERNAME, ACADEMY_ADDRESS]):
        text += "Hozircha aloqa ma'lumotlari kiritilmagan.\n"

    text += (
        "\n💬 Savollaringiz bo'lsa, biz bilan bog'laning.\n"
        f"{esc(ACADEMY_NAME)} sizga yordam berishdan mamnun!"
    )

    await message.answer(
        text,
        link_preview_options=LinkPreviewOptions(is_disabled=True),
    )