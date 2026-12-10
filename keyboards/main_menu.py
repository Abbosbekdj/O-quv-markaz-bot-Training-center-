from aiogram.types import (
    ReplyKeyboardMarkup,
    KeyboardButton
)


def main_menu():
    return ReplyKeyboardMarkup(
        keyboard=[
            [
                KeyboardButton(text="📚 Kurslar"),
                KeyboardButton(text="📝 Ro'yxatdan o'tish")
            ],
            [
                KeyboardButton(text="📅 Dars jadvali"),
                KeyboardButton(text="💳 Kurs narxlari")
            ],
            [
                KeyboardButton(text="🔎 Ariza holati")
            ],
            [
                KeyboardButton(text="📞 Bog'lanish")
            ]
        ],
        resize_keyboard=True
    )