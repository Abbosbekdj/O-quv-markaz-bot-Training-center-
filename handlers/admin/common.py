from math import ceil

from aiogram.types import InlineKeyboardButton

# Administrator menyusidagi tugmalar matni. Holat (FSM) kutayotgan
# handlerlar bu matnlarni kiritilgan ma'lumot deb qabul qilmasligi kerak.
ADMIN_MENU_BUTTONS = {
    "📥 Yangi arizalar",
    "👨‍🎓 Talabalar",
    "📚 Kurslarni boshqarish",
    "👥 Guruhlar",
    "💳 To'lovlar",
    "📊 Hisobotlar",
    "📢 Xabar yuborish",
    "📥 Excel hisobotlar",
}


def total_pages(total_items: int, page_size: int) -> int:
    return max(ceil(total_items / page_size), 1)


def clamp_page(page: int, pages: int) -> int:
    return min(max(page, 0), pages - 1)


def pagination_row(prefix: str, page: int, pages: int):
    """
    Oldingi/keyingi sahifa tugmalari qatori.
    Sahifa bitta bo'lsa, bo'sh ro'yxat qaytaradi.
    """
    if pages <= 1:
        return []

    row = []

    if page > 0:
        row.append(
            InlineKeyboardButton(
                text="◀️ Oldingi",
                callback_data=f"{prefix}:{page - 1}"
            )
        )

    row.append(
        InlineKeyboardButton(
            text=f"{page + 1}/{pages}",
            callback_data="noop"
        )
    )

    if page < pages - 1:
        row.append(
            InlineKeyboardButton(
                text="Keyingi ▶️",
                callback_data=f"{prefix}:{page + 1}"
            )
        )

    return row


def short(text: str, limit: int = 60) -> str:
    """Tugma matnini Telegram chegarasiga moslab qisqartiradi."""
    return text if len(text) <= limit else text[: limit - 1] + "…"