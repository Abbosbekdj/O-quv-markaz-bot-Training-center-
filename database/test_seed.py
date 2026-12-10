import asyncio

from sqlalchemy import func, select

from database.db import async_session, init_db
from database.models import CourseCategory, TestQuestion

# Qaysi yo'nalish uchun savollar qo'shiladi
CATEGORY_NAME = "IT"

# (savol, A, B, C, D, to'g'ri javob)
QUESTIONS = [
    ("Kompyuterning asosiy hisoblash qurilmasi qaysi?",
     "Monitor", "Protsessor (CPU)", "Klaviatura", "Printer", "B"),
    ("Operativ xotira (RAM) qanday vazifani bajaradi?",
     "Ma'lumotlarni vaqtincha saqlaydi", "Hujjatlarni chop etadi",
     "Internetga ulaydi", "Elektr energiyasini ishlab chiqaradi", "A"),
    ("Qaysi biri operatsion tizim hisoblanadi?",
     "Microsoft Word", "Google Chrome", "Linux", "Python", "C"),
    ("Fayl va papkalar bilan ishlash uchun qaysi dastur ishlatiladi?",
     "File Manager", "Calculator", "Paint", "Media Player", "A"),
    ("Internet nima?",
     "Faqat bitta kompyuter dasturi",
     "Butun dunyo bo'ylab kompyuter tarmoqlari tizimi",
     "Faqat matn yozish vositasi", "Operatsion tizim", "B"),
    ("Veb-saytlarni ochish uchun qaysi dasturdan foydalaniladi?",
     "Brauzer", "Arxivator", "Antivirus", "Kalkulyator", "A"),
    ("IP-manzil nima uchun kerak?",
     "Kompyuter ekranini sozlash uchun",
     "Tarmoqdagi qurilmani aniqlash uchun",
     "Matnni tahrirlash uchun", "Fayllarni siqish uchun", "B"),
    ("LAN atamasi nimani anglatadi?",
     "Mahalliy kompyuter tarmog'i", "Global internet tarmog'i",
     "Operatsion tizim", "Dasturlash tili", "A"),
    ("Router qurilmasining asosiy vazifasi nima?",
     "Hujjatlarni chop etish",
     "Tarmoqlar o'rtasida ma'lumotlarni yo'naltirish",
     "Kompyuterni sovitish", "Matn yozish", "B"),
    ("HTTPS protokoli nimani ta'minlaydi?",
     "Veb-sayt bilan shifrlangan aloqa",
     "Kompyuter tezligini oshirish",
     "Fayllarni avtomatik o'chirish", "Printer bilan aloqa", "A"),
    ("Python dasturlash tilida ekranga ma'lumot chiqarish buyrug'i qaysi?",
     "input()", "print()", "int()", "type()", "B"),
    ("Python tilida o'zgaruvchi qanday yaratiladi?",
     "var x == 10", "x = 10", "int x := 10", "create x = 10", "B"),
    ("Python tilida foydalanuvchidan ma'lumot olish funksiyasi qaysi?",
     "print()", "input()", "range()", "len()", "B"),
    ("Python tilida 10 > 5 ifodasi qanday natija qaytaradi?",
     "False", "10", "True", "5", "C"),
    ("Python tilida ro'yxat (list) qaysi belgilar bilan yoziladi?",
     "()", "{}", "[]", "<>", "C"),
]


async def seed_test_questions():
    await init_db()

    async with async_session() as session:
        result = await session.execute(
            select(CourseCategory).where(
                func.lower(CourseCategory.name) == CATEGORY_NAME.lower()
            )
        )
        category = result.scalar_one_or_none()

        if category is None:
            print(
                f"'{CATEGORY_NAME}' yo'nalishi topilmadi. "
                "Avval seed.py ni ishga tushiring."
            )
            return

        result = await session.execute(
            select(func.count(TestQuestion.id)).where(
                TestQuestion.category_id == category.id
            )
        )
        existing = result.scalar_one()

        if existing > 0:
            print(
                f"{CATEGORY_NAME} yo'nalishida {existing} ta test savoli "
                "mavjud. Yangi savollar qo'shilmadi."
            )
            return

        session.add_all([
            TestQuestion(
                category_id=category.id,
                question=question,
                option_a=a,
                option_b=b,
                option_c=c,
                option_d=d,
                correct_option=correct,
            )
            for question, a, b, c, d, correct in QUESTIONS
        ])
        await session.commit()

        print(
            f"{len(QUESTIONS)} ta test savoli {CATEGORY_NAME} "
            "yo'nalishiga qo'shildi."
        )


if __name__ == "__main__":
    asyncio.run(seed_test_questions())