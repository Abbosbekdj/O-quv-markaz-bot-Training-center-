import logging

from aiogram import F, Router
from aiogram.types import (
    CallbackQuery,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    Message,
)
from sqlalchemy import select

from database.db import async_session
from database.models import Application, Course, Student
from services.admins import get_admin_ids
from services.messaging import safe_send
from services.text import answer_long, esc

logger = logging.getLogger(__name__)

router = Router()

STATUS_NAMES = {
    "pending": "🟡 Ko'rib chiqilmoqda",
    "approved": "🟢 Qabul qilindi",
    "rejected": "🔴 Rad etildi",
    "cancelled": "⚪ Bekor qilindi"
}

# Ro'yxatda ko'rsatiladigan oxirgi arizalar soni
LIST_LIMIT = 10


@router.message(F.text == "🔎 Ariza holati")
async def check_application_status(message: Message):
    telegram_id = message.from_user.id

    async with async_session() as session:
        result = await session.execute(
            select(Student).where(Student.telegram_id == telegram_id)
        )
        student = result.scalar_one_or_none()

        if student is None:
            await message.answer(
                "Siz hali ro'yxatdan o'tmagansiz.\n\n"
                "📝 Avval ro'yxatdan o'tish bo'limidan "
                "ariza yuboring."
            )
            return

        result = await session.execute(
            select(Application, Course.name)
            .join(Course, Application.course_id == Course.id)
            .where(Application.student_id == student.id)
            .order_by(Application.id.desc())
            .limit(LIST_LIMIT)
        )
        applications = result.all()

    if not applications:
        await message.answer(
            "Sizda hozircha yuborilgan arizalar mavjud emas."
        )
        return

    text = "🔎 <b>Sizning arizalaringiz</b>\n\n"
    cancel_buttons = []

    for application, course_name in applications:
        status = STATUS_NAMES.get(application.status, application.status)

        text += (
            f"🆔 Ariza raqami: #{application.id}\n"
            f"🎓 Kurs: {esc(course_name)}\n"
            f"📌 Holati: {status}\n"
        )

        if application.status == "rejected" and application.reject_reason:
            text += f"💬 Sabab: {esc(application.reject_reason)}\n"

        text += "━━━━━━━━━━━━━━\n\n"

        if application.status == "pending":
            cancel_buttons.append([
                InlineKeyboardButton(
                    text=f"❌ #{application.id} arizani bekor qilish",
                    callback_data=f"cancel_application:{application.id}"
                )
            ])

    markup = (
        InlineKeyboardMarkup(inline_keyboard=cancel_buttons)
        if cancel_buttons else None
    )

    await answer_long(message, text, reply_markup=markup)


# Talaba o'z arizasini bekor qiladi
@router.callback_query(F.data.startswith("cancel_application:"))
async def cancel_application(callback: CallbackQuery):
    application_id = int(callback.data.split(":")[1])

    async with async_session() as session:
        result = await session.execute(
            select(Application, Student, Course)
            .join(Student, Application.student_id == Student.id)
            .join(Course, Application.course_id == Course.id)
            .where(
                Application.id == application_id,
                Student.telegram_id == callback.from_user.id
            )
        )
        record = result.first()

        if not record:
            await callback.answer("Ariza topilmadi.", show_alert=True)
            return

        application, student, course = record

        if application.status != "pending":
            await callback.answer(
                "Bu arizani endi bekor qilib bo'lmaydi.",
                show_alert=True
            )
            return

        application.status = "cancelled"
        await session.commit()

        student_name = student.full_name
        course_name = course.name
        category_id = course.category_id

    await callback.answer("Ariza bekor qilindi.")
    await callback.message.answer(
        f"⚪ Ariza #{application_id} bekor qilindi.\n"
        "Xohlasangiz, qaytadan ariza yuborishingiz mumkin."
    )

    # Administratorlarga xabar
    for admin_id in await get_admin_ids(category_id):
        await safe_send(
            callback.bot,
            admin_id,
            f"⚪ <b>Ariza #{application_id} talaba tomonidan "
            "bekor qilindi.</b>\n"
            f"👤 {esc(student_name)}\n"
            f"🎓 {esc(course_name)}"
        )