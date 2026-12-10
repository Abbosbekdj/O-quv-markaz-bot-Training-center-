from aiogram.types import (
    InlineKeyboardMarkup,
    InlineKeyboardButton,
    ReplyKeyboardMarkup,
    KeyboardButton
)


def registration_categories_keyboard(categories):
    buttons = []

    for category in categories:
        buttons.append([
            InlineKeyboardButton(
                text=f"📂 {category.name}",
                callback_data=f"register_category:{category.id}"
            )
        ])

    buttons.append([
        InlineKeyboardButton(
            text="❌ Bekor qilish",
            callback_data="register_cancel"
        )
    ])

    return InlineKeyboardMarkup(inline_keyboard=buttons)


def registration_courses_keyboard(courses):
    buttons = []

    for course in courses:
        buttons.append([
            InlineKeyboardButton(
                text=course.name,
                callback_data=f"register_course:{course.id}"
            )
        ])

    buttons.append([
        InlineKeyboardButton(
            text="◀️ Yo'nalishlarga qaytish",
            callback_data="register_back"
        ),
        InlineKeyboardButton(
            text="❌ Bekor qilish",
            callback_data="register_cancel"
        )
    ])

    return InlineKeyboardMarkup(inline_keyboard=buttons)


def phone_request_keyboard():
    return ReplyKeyboardMarkup(
        keyboard=[
            [
                KeyboardButton(
                    text="📱 Telefon raqamni yuborish",
                    request_contact=True
                )
            ]
        ],
        resize_keyboard=True,
        one_time_keyboard=True
    )


def preferred_time_keyboard():
    return ReplyKeyboardMarkup(
        keyboard=[
            [
                KeyboardButton(text="🌅 Ertalab (08:00–12:00)")
            ],
            [
                KeyboardButton(text="☀️ Kunduzi (13:00–16:00)")
            ],
            [
                KeyboardButton(text="🌙 Kechki payt (17:00–20:00)")
            ]
        ],
        resize_keyboard=True,
        one_time_keyboard=True
    )


def computer_level_keyboard():
    return ReplyKeyboardMarkup(
        keyboard=[
            [KeyboardButton(text="🔰 Boshlang'ich")],
            [KeyboardButton(text="📗 O'rtacha")],
            [KeyboardButton(text="💻 Yaxshi")],
            [KeyboardButton(text="🚀 Professional")]
        ],
        resize_keyboard=True,
        one_time_keyboard=True
    )


def consent_keyboard():
    return ReplyKeyboardMarkup(
        keyboard=[
            [KeyboardButton(text="✅ Roziman")],
            [KeyboardButton(text="❌ Rozi emasman")]
        ],
        resize_keyboard=True,
        one_time_keyboard=True
    )


def confirmation_keyboard():
    return ReplyKeyboardMarkup(
        keyboard=[
            [KeyboardButton(text="✅ Arizani tasdiqlash")],
            [KeyboardButton(text="✏️ Ma'lumotlarni qayta kiritish")],
            [KeyboardButton(text="❌ Bekor qilish")]
        ],
        resize_keyboard=True,
        one_time_keyboard=True
    )


def test_answer_keyboard(question_index: int):
    """
    Javob tugmalari. Tugma ichida savol tartib raqami ham bor:
    eski savolning tugmasi qayta bosilsa, u hisobga olinmaydi.
    """
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text=option,
                    callback_data=f"test_answer:{question_index}:{option}"
                )
                for option in ("A", "B", "C", "D")
            ]
        ]
    )