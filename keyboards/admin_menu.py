
from aiogram.types import ReplyKeyboardMarkup, KeyboardButton
from aiogram.types import InlineKeyboardMarkup, InlineKeyboardButton



def admin_menu():
    return ReplyKeyboardMarkup(
        keyboard=[
            [
                KeyboardButton(text="📥 Yangi arizalar"),
                KeyboardButton(text="👨‍🎓 Talabalar")
            ],
            [
                KeyboardButton(text="📚 Kurslarni boshqarish"),
                KeyboardButton(text="👥 Guruhlar")
            ],
            [
                KeyboardButton(text="💳 To'lovlar"),
                KeyboardButton(text="📊 Hisobotlar")
            ],
            [
                KeyboardButton(text="📢 Xabar yuborish"),
                KeyboardButton(text="📥 Excel hisobotlar")
            ]
        ],
        resize_keyboard=True
    )




def groups_management_keyboard():
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="➕ Yangi guruh yaratish",
                    callback_data="group_create"
                )
            ],
            [
                InlineKeyboardButton(
                    text="📋 Guruhlarni ko'rish va boshqarish",
                    callback_data="group_list"
                )
            ],
            [
                InlineKeyboardButton(
                    text="👨‍🎓 O'quvchini guruhga biriktirish",
                    callback_data="group_assign"
                )
            ],
            [
                InlineKeyboardButton(
                    text="👨‍🏫 O'qituvchilar",
                    callback_data="teachers_menu"
                )
            ]
        ]
    )

def manager_menu():
    """Yo'nalish menejeri menyusi (faqat o'z yo'nalishi doirasida)."""
    return ReplyKeyboardMarkup(
        keyboard=[
            [
                KeyboardButton(text="📥 Yangi arizalar"),
                KeyboardButton(text="👨‍🎓 Talabalar")
            ],
            [
                KeyboardButton(text="📚 Kurslarni boshqarish"),
                KeyboardButton(text="👥 Guruhlar")
            ],
            [
                KeyboardButton(text="💳 To'lovlar"),
                KeyboardButton(text="📊 Hisobotlar")
            ],
            [
                KeyboardButton(text="📥 Excel hisobotlar"),
                KeyboardButton(text="📢 Xabar yuborish")
            ]
        ],
        resize_keyboard=True
    )


def reports_management_keyboard():
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="📈 Umumiy hisobot",
                    callback_data="report_general"
                )
            ],
            [
                InlineKeyboardButton(
                    text="📚 Kurslar bo'yicha",
                    callback_data="report_courses"
                )
            ],
            [
                InlineKeyboardButton(
                    text="💳 To'lovlar bo'yicha",
                    callback_data="report_payments"
                )
            ],
            [
                InlineKeyboardButton(
                    text="📥 Arizalar va testlar",
                    callback_data="report_applications"
                )
            ]
        ]
    )


def excel_reports_keyboard():
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="👨‍🎓 O'quvchilar hisoboti",
                    callback_data="excel_students"
                )
            ],
            [
                InlineKeyboardButton(
                    text="💳 To'lovlar hisoboti",
                    callback_data="excel_payments"
                )
            ],
            [
                InlineKeyboardButton(
                    text="⚠️ Qarzdorlar ro'yxati",
                    callback_data="excel_debtors"
                )
            ],
            [
                InlineKeyboardButton(
                    text="👥 Guruhlar hisoboti",
                    callback_data="excel_groups"
                )
            ]
        ]
    )


def courses_management_keyboard(is_super: bool = True):
    rows = [
        [
            InlineKeyboardButton(
                text="📋 Barcha kurslar",
                callback_data="course_list"
            )
        ],
        [
            InlineKeyboardButton(
                text="➕ Yangi kurs qo‘shish",
                callback_data="course_create"
            )
        ],
        [
            InlineKeyboardButton(
                text="🧪 Test savollari",
                callback_data="tq_menu"
            )
        ],
    ]

    # Yo'nalishlarni faqat bosh administrator boshqaradi
    if is_super:
        rows.append([
            InlineKeyboardButton(
                text="📚 Yo‘nalishlarni boshqarish",
                callback_data="manage_categories"
            )
        ])

    return InlineKeyboardMarkup(inline_keyboard=rows)


def payments_management_keyboard():
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="⚠️ Muddati o'tgan to'lovlar",
                    callback_data="payment_overdue"
                )
            ],
            [
                InlineKeyboardButton(
                    text="⏳ Kutilayotgan to'lovlar",
                    callback_data="payment_unpaid"
                )
            ],
            [
                InlineKeyboardButton(
                    text="👤 O'quvchi to'lovlari",
                    callback_data="payment_student"
                )
            ],
            [
                InlineKeyboardButton(
                    text="📋 To'lovlar tarixi",
                    callback_data="payment_list"
                )
            ]
        ]
    )


def reports_management_keyboard():
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="📈 Umumiy hisobot",
                    callback_data="report_general"
                )
            ],
            [
                InlineKeyboardButton(
                    text="📚 Kurslar bo'yicha",
                    callback_data="report_courses"
                )
            ],
            [
                InlineKeyboardButton(
                    text="💳 To'lovlar bo'yicha",
                    callback_data="report_payments"
                )
            ]
        ]
    )


def broadcast_confirmation_keyboard():
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="✅ Ha, yuborish",
                    callback_data="broadcast_confirm"
                )
            ],
            [
                InlineKeyboardButton(
                    text="❌ Bekor qilish",
                    callback_data="broadcast_cancel"
                )
            ]
        ]
    )


def excel_reports_keyboard():
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="👨‍🎓 O'quvchilar hisoboti",
                    callback_data="excel_students"
                )
            ],
            [
                InlineKeyboardButton(
                    text="💳 To'lovlar hisoboti",
                    callback_data="excel_payments"
                )
            ],
            [
                InlineKeyboardButton(
                    text="👥 Guruhlar hisoboti",
                    callback_data="excel_groups"
                )
            ]
        ]
    )


def students_management_keyboard():
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="📋 Faol o'quvchilar",
                    callback_data="students_list"
                )
            ],
            [
                InlineKeyboardButton(
                    text="🔍 O'quvchini qidirish",
                    callback_data="student_search"
                )
            ]
        ]
    )


def categories_management_keyboard():
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="➕ Yangi yo'nalish qo'shish",
                    callback_data="admin_category_create"
                )
            ],
            [
                InlineKeyboardButton(
                    text="📋 Barcha yo'nalishlar",
                    callback_data="admin_category_list"
                )
            ],
            [
                InlineKeyboardButton(
                    text="🔄 Yo'nalish holatini o'zgartirish",
                    callback_data="admin_category_status"
                )
            ]
        ]
    )
