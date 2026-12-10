import asyncio

from sqlalchemy import func, select

from database.db import async_session, init_db
from database.models import Course, CourseCategory


async def seed_courses():
    """
    Bo'sh bazaga boshlang'ich IT yo'nalishi va 2 ta kursni qo'shadi.
    Yo'nalishda kurs allaqachon bo'lsa, hech narsa o'zgartirilmaydi.
    """
    await init_db()

    async with async_session() as session:

        # IT yo'nalishini olish yoki yaratish
        result = await session.execute(
            select(CourseCategory).where(
                func.lower(CourseCategory.name) == "it"
            )
        )
        it_category = result.scalar_one_or_none()

        if it_category is None:
            it_category = CourseCategory(
                name="IT",
                description=(
                    "Axborot texnologiyalari va dasturlash kurslari."
                ),
                is_active=True,
                ask_computer_level=True,
            )
            session.add(it_category)
            await session.flush()
            print("IT yo'nalishi yaratildi.")

        # Yo'nalishda kurslar bormi
        result = await session.execute(
            select(func.count(Course.id)).where(
                Course.category_id == it_category.id
            )
        )

        if result.scalar_one() > 0:
            await session.commit()
            print("IT yo'nalishida kurslar mavjud. Yangi kurs qo'shilmadi.")
            return

        session.add_all([
            Course(
                category_id=it_category.id,
                name="Kompyuter savodxonligi",
                description=(
                    "Kompyuter qurilmalari, operatsion tizim "
                    "va Microsoft Office dasturlari."
                ),
                duration_months=3,
                monthly_price=150000,
                level=1,
                requires_test=False,
            ),
            Course(
                category_id=it_category.id,
                name="Internet, tarmoqlar va Python",
                description=(
                    "Internet, kompyuter tarmoqlari va "
                    "Python dasturlash."
                ),
                duration_months=6,
                monthly_price=250000,
                level=2,
                requires_test=True,
            ),
        ])

        await session.commit()
        print("IT yo'nalishi va kurslar muvaffaqiyatli yaratildi.")


if __name__ == "__main__":
    asyncio.run(seed_courses())