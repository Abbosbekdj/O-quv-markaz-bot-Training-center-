from aiogram import F, Router
from aiogram.types import Message
from sqlalchemy import select

from config import ACADEMY_NAME
from database.db import async_session
from database.models import Course, CourseCategory
from services.text import answer_long, esc

router = Router()


# "Kurs narxlari": barcha kurslarning ixcham narxlar jadvali,
# yo'nalishlar bo'yicha guruhlangan
@router.message(F.text == "💳 Kurs narxlari")
async def show_prices(message: Message):
    async with async_session() as session:
        result = await session.execute(
            select(Course, CourseCategory.name)
            .join(
                CourseCategory,
                Course.category_id == CourseCategory.id,
            )
            .where(
                Course.is_active == True,
                CourseCategory.is_active == True,
            )
            .order_by(CourseCategory.name, Course.level, Course.name)
        )
        records = result.all()

    if not records:
        await message.answer("Hozircha faol kurslar mavjud emas.")
        return

    text = f"💳 <b>{esc(ACADEMY_NAME)} kurslari narxlari</b>"
    current_category = None

    for course, category_name in records:
        if category_name != current_category:
            current_category = category_name
            text += f"\n\n📂 <b>{esc(category_name)}</b>"

        total_price = course.duration_months * course.monthly_price

        text += (
            f"\n\n🎓 <b>{esc(course.name)}</b>\n"
            f"💰 {course.monthly_price:,} so'm/oy × "
            f"{course.duration_months} oy = "
            f"<b>{total_price:,} so'm</b>"
        )

    text += (
        "\n\n📌 <i>To'lov har oy amalga oshiriladi.</i>\n"
        "Kurs haqida batafsil: «📚 Kurslar» bo'limida.\n"
        "Qo'shimcha ma'lumot uchun administrator bilan bog'laning."
    )

    await answer_long(message, text)