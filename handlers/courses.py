from aiogram import F, Router
from aiogram.types import CallbackQuery, Message
from sqlalchemy import select

from database.db import async_session
from database.models import Course, CourseCategory
from keyboards.courses import categories_keyboard
from services.text import answer_long, esc

router = Router()


async def get_categories_with_courses():
    """Faol va kamida bitta faol kursi bor yo'nalishlar."""
    async with async_session() as session:
        result = await session.execute(
            select(CourseCategory)
            .where(
                CourseCategory.is_active == True,
                CourseCategory.id.in_(
                    select(Course.category_id).where(
                        Course.is_active == True
                    )
                ),
            )
            .order_by(CourseCategory.name)
        )
        return result.scalars().all()


# "Kurslar" tugmasi: yo'nalishlar ro'yxati
@router.message(F.text == "📚 Kurslar")
async def show_courses(message: Message):
    categories = await get_categories_with_courses()

    if not categories:
        await message.answer(
            "Hozircha faol kurslar mavjud emas."
        )
        return

    await message.answer(
        "📚 <b>Kurs yo'nalishini tanlang:</b>",
        reply_markup=categories_keyboard(categories),
    )


# Yo'nalish tanlanganda: shu yo'nalishdagi kurslar (batafsil)
@router.callback_query(F.data.regexp(r"^category_\d+$"))
async def show_category_courses(callback: CallbackQuery):
    category_id = int(callback.data.split("_")[1])

    async with async_session() as session:
        category = await session.get(CourseCategory, category_id)

        if category is None or not category.is_active:
            await callback.answer(
                "Bu yo'nalish topilmadi yoki faol emas.",
                show_alert=True,
            )
            return

        result = await session.execute(
            select(Course)
            .where(
                Course.category_id == category_id,
                Course.is_active == True,
            )
            .order_by(Course.level, Course.name)
        )
        courses = result.scalars().all()

    if not courses:
        await callback.message.answer(
            f"📚 <b>{esc(category.name)}</b> yo'nalishida "
            "hozircha faol kurslar mavjud emas."
        )
        await callback.answer()
        return

    text = f"📚 <b>{esc(category.name)} yo'nalishidagi kurslar</b>"

    for course in courses:
        total_price = course.duration_months * course.monthly_price

        text += (
            f"\n\n🎓 <b>{esc(course.name)}</b>\n"
            f"{esc(course.description or '')}\n\n"
            f"⏳ Davomiyligi: {course.duration_months} oy\n"
            f"💳 Oylik to'lov: {course.monthly_price:,} so'm\n"
            f"💰 Umumiy narxi: {total_price:,} so'm\n"
            "━━━━━━━━━━━━━━"
        )

    await answer_long(callback.message, text)
    await callback.answer()