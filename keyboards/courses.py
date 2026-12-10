from aiogram.types import InlineKeyboardMarkup, InlineKeyboardButton


def categories_keyboard(categories):
    buttons = []

    for category in categories:
        buttons.append([
            InlineKeyboardButton(
                text=f"📚 {category.name}",
                callback_data=f"category_{category.id}"
            )
        ])

    return InlineKeyboardMarkup(inline_keyboard=buttons)