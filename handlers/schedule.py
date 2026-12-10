from aiogram import F, Router
from aiogram.types import Message
from sqlalchemy import or_, select

from config import ACADEMY_NAME
from database.db import async_session
from database.models import (
    Course,
    CourseCategory,
    StudyGroup,
    Teacher,
)
from services.text import answer_long, esc

router = Router()


@router.message(F.text == "📅 Dars jadvali")
async def show_schedule(message: Message):
    async with async_session() as session:
        result = await session.execute(
            select(StudyGroup, Course, CourseCategory.name, Teacher.full_name)
            .join(Course, StudyGroup.course_id == Course.id)
            .outerjoin(
                CourseCategory, Course.category_id == CourseCategory.id
            )
            .outerjoin(Teacher, StudyGroup.teacher_id == Teacher.id)
            .where(
                StudyGroup.is_active == True,
                Course.is_active == True,
                or_(
                    CourseCategory.id.is_(None),
                    CourseCategory.is_active == True,
                ),
            )
            .order_by(CourseCategory.name, Course.name, StudyGroup.name)
        )
        records = result.all()

    title = f"📅 <b>{esc(ACADEMY_NAME)} dars jadvali</b>"

    if not records:
        await message.answer(
            f"{title}\n\n"
            "Hozircha dars jadvali shakllantirilmagan.\n"
            "Yangi guruhlar ochilgach, jadval shu yerda ko'rinadi."
        )
        return

    text = title
    current_category = object()  # birinchi yo'nalishda ham sarlavha chiqsin

    for group, course, category_name, teacher_name in records:
        if category_name != current_category:
            current_category = category_name
            text += f"\n\n📂 <b>{esc(category_name or 'Boshqa')}</b>"

        schedule = group.schedule or "Jadval hali belgilanmagan"

        text += (
            f"\n\n👥 <b>{esc(group.name)}</b>\n"
            f"🎓 Kurs: {esc(course.name)}\n"
            f"🕒 Dars vaqti: {esc(schedule)}"
        )

        if teacher_name:
            text += f"\n👨‍🏫 O'qituvchi: {esc(teacher_name)}"

    await answer_long(message, text)