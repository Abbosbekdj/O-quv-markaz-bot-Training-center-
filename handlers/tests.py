import random
from datetime import datetime, timedelta

from aiogram import F, Router
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message
from sqlalchemy import or_, select

from config import (
    TEST_DURATION,
    TEST_PASS_SCORE,
    TEST_RETRY_HOURS,
    TEST_TOTAL_QUESTIONS,
)
from database.db import async_session
from database.models import TestAttempt, TestQuestion
from keyboards.registration import test_answer_keyboard
from services.text import esc
from states.registration import RegistrationStates

router = Router()


def _format_wait(wait: timedelta) -> str:
    total_minutes = max(int(wait.total_seconds() // 60), 1)
    hours, minutes = divmod(total_minutes, 60)

    if hours and minutes:
        return f"{hours} soat {minutes} daqiqa"
    if hours:
        return f"{hours} soat"
    return f"{minutes} daqiqa"


async def _get_retry_wait(user_id: int, course_id: int | None):
    """
    Oxirgi urinish muvaffaqiyatsiz bo'lgan va kutish vaqti
    tugamagan bo'lsa, qolgan vaqtni qaytaradi. Aks holda None.
    """
    if course_id is None or TEST_RETRY_HOURS <= 0:
        return None

    async with async_session() as session:
        result = await session.execute(
            select(TestAttempt)
            .where(
                TestAttempt.telegram_id == user_id,
                TestAttempt.course_id == course_id,
            )
            .order_by(TestAttempt.created_at.desc())
            .limit(1)
        )
        last_attempt = result.scalar_one_or_none()

    if last_attempt is None or last_attempt.passed:
        return None

    available_at = last_attempt.created_at + timedelta(
        hours=TEST_RETRY_HOURS
    )
    wait = available_at - datetime.now()

    return wait if wait.total_seconds() > 0 else None


async def begin_test(
    message: Message,
    state: FSMContext,
    user_id: int | None = None,
):
    """
    Foydalanuvchi uchun yangi testni boshlash.

    Private chatda chat.id foydalanuvchi ID siga teng, shuning uchun
    callback.message bilan chaqirilganda ham user_id to'g'ri aniqlanadi.
    """
    user_id = user_id or message.chat.id

    data = await state.get_data()
    course_id = data.get("course_id")
    category_id = data.get("category_id")

    # Yaqinda o'ta olmagan bo'lsa, kutish vaqtini tekshirish
    wait = await _get_retry_wait(user_id, course_id)

    if wait is not None:
        await message.answer(
            "⏳ <b>Testni qayta topshirish uchun biroz kutish kerak.</b>\n\n"
            f"Keyingi urinish: <b>{_format_wait(wait)}</b> dan keyin.\n"
            "Shu vaqt ichida mavzularni takrorlab chiqing. "
            "Savollaringiz bo'lsa, administrator bilan bog'laning."
        )
        await state.clear()
        return

    # Shu yo'nalishning va umumiy (yo'nalishsiz) savollari
    async with async_session() as session:
        result = await session.execute(
            select(TestQuestion).where(
                TestQuestion.is_active == True,
                or_(
                    TestQuestion.category_id == category_id,
                    TestQuestion.category_id.is_(None),
                ),
            )
        )
        questions = result.scalars().all()

    if len(questions) < TEST_TOTAL_QUESTIONS:
        await message.answer(
            "Hozircha bu yo'nalish uchun test savollari yetarli emas. "
            "Iltimos, administrator bilan bog'laning."
        )
        await state.clear()
        return

    random.shuffle(questions)
    questions = questions[:TEST_TOTAL_QUESTIONS]

    question_data = [
        {
            "id": question.id,
            "question": question.question,
            "options": {
                "A": question.option_a,
                "B": question.option_b,
                "C": question.option_c,
                "D": question.option_d,
            },
            "correct_option": question.correct_option,
        }
        for question in questions
    ]

    await state.update_data(
        test_questions=question_data,
        test_current=0,
        test_score=0,
        test_started_at=datetime.now().timestamp(),
        test_user_id=user_id,
    )

    await state.set_state(RegistrationStates.testing)

    await message.answer(
        "🧪 <b>Bilim testiga xush kelibsiz!</b>\n\n"
        "📌 Test qoidalari:\n"
        f"• {TEST_TOTAL_QUESTIONS} ta savol\n"
        f"• {TEST_DURATION // 60} daqiqa vaqt\n"
        "• Har bir to'g'ri javob uchun 1 ball\n"
        f"• O'tish uchun kamida {TEST_PASS_SCORE} ball kerak\n\n"
        "Javob variantlaridan birini tanlang.\n"
        "Omad tilaymiz! 🍀"
    )

    await send_test_question(message, state)


async def send_test_question(message: Message, state: FSMContext):
    data = await state.get_data()

    current = data["test_current"]
    questions = data["test_questions"]

    if current >= len(questions):
        await finish_test(message, state)
        return

    question = questions[current]
    options = question["options"]

    remaining = TEST_DURATION - (
        datetime.now().timestamp() - data["test_started_at"]
    )
    remaining_minutes = max(int(remaining // 60), 0)

    text = (
        f"🧪 <b>Test: {current + 1}/{len(questions)}</b>"
        f"   ⏱ ~{remaining_minutes} daqiqa qoldi\n\n"
        f"{esc(question['question'])}\n\n"
        f"A) {esc(options['A'])}\n"
        f"B) {esc(options['B'])}\n"
        f"C) {esc(options['C'])}\n"
        f"D) {esc(options['D'])}\n\n"
        "Javobingizni tanlang:"
    )

    await message.answer(
        text,
        reply_markup=test_answer_keyboard(current),
    )


@router.callback_query(
    RegistrationStates.testing,
    F.data.startswith("test_answer:")
)
async def process_test_answer(
    callback: CallbackQuery,
    state: FSMContext
):
    data = await state.get_data()

    try:
        _, index_text, selected_option = callback.data.split(":")
        answered_index = int(index_text)
    except ValueError:
        await callback.answer()
        return

    current = data["test_current"]

    # Eski yoki ikki marta bosilgan tugma: hisobga olinmaydi
    if answered_index != current:
        await callback.answer(
            "Bu savolga javob allaqachon qabul qilingan."
        )
        return

    elapsed = datetime.now().timestamp() - data["test_started_at"]

    if elapsed > TEST_DURATION:
        await callback.answer(
            "Test uchun ajratilgan vaqt tugadi!",
            show_alert=True
        )
        await _remove_buttons(callback)
        await finish_test(callback.message, state)
        return

    question = data["test_questions"][current]
    score = data["test_score"]

    if selected_option == question["correct_option"]:
        score += 1

    await state.update_data(
        test_score=score,
        test_current=current + 1
    )

    await callback.answer("Javob qabul qilindi!")
    await _remove_buttons(callback)

    await send_test_question(callback.message, state)


async def _remove_buttons(callback: CallbackQuery):
    try:
        await callback.message.edit_reply_markup(reply_markup=None)
    except Exception:
        pass


# Test davomida tugma o'rniga matn yozilsa
@router.message(RegistrationStates.testing)
async def testing_text_guard(message: Message):
    await message.answer(
        "Iltimos, javobni savol ostidagi A, B, C, D tugmalaridan "
        "tanlang.\n\nTestdan chiqish uchun /start ni bosing."
    )


async def finish_test(message: Message, state: FSMContext):
    """Test natijasini hisoblash va urinishni saqlash."""

    data = await state.get_data()

    score = data["test_score"]
    passed = score >= TEST_PASS_SCORE

    # Har bir urinish (o'tmaganlar ham) saqlanadi
    async with async_session() as session:
        session.add(
            TestAttempt(
                telegram_id=data["test_user_id"],
                course_id=data.get("course_id"),
                score=score,
                total_questions=TEST_TOTAL_QUESTIONS,
                passed=passed,
            )
        )
        await session.commit()

    # Ro'yxatdan o'tish yakunida TestResult shu qiymatlardan yoziladi
    await state.update_data(
        test_passed=passed,
        test_score=score,
        test_total=TEST_TOTAL_QUESTIONS
    )

    if passed:
        await state.set_state(RegistrationStates.full_name)

        await message.answer(
            "🎉 <b>Tabriklaymiz!</b>\n\n"
            f"🧪 Test natijangiz: <b>{score}/{TEST_TOTAL_QUESTIONS}</b>\n"
            "🟢 Siz testdan muvaffaqiyatli o'tdingiz!\n\n"
            "Endi ro'yxatdan o'tishni davom ettiramiz.\n\n"
            "👤 Iltimos, F.I.Sh.ingizni to'liq kiriting:"
        )

    else:
        await message.answer(
            "❌ <b>Afsuski, testdan o'ta olmadingiz.</b>\n\n"
            f"🧪 Natijangiz: <b>{score}/{TEST_TOTAL_QUESTIONS}</b>\n"
            f"Kerakli ball: <b>{TEST_PASS_SCORE}</b>\n\n"
            f"Testni <b>{TEST_RETRY_HOURS} soatdan</b> keyin qayta "
            "topshirishingiz mumkin.\n"
            "Savollaringiz bo'lsa, administratorga murojaat qiling."
        )

        await state.clear()


#  Keyingi bosqich: handlers/registration.py (requires_test, ask_computer_level, takroriy ariza tekshiruvi,
#  bekor qilish va orqaga tugmalari, eski izoh va keraksiz importlarni tozalash, TestResult saqlash). 
# Tayyor bo'lsangiz "davom" deb yozing.