import logging

from aiogram import F, Router
from aiogram.fsm.context import FSMContext
from aiogram.types import (
    CallbackQuery,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    Message,
)
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from config import ACADEMY_NAME
from database.db import async_session
from database.models import (
    Application,
    Course,
    CourseCategory,
    Enrollment,
    Student,
    TestResult,
)
from handlers.admin.common import (
    ADMIN_MENU_BUTTONS,
    clamp_page,
    pagination_row,
    total_pages,
)
from services.messaging import safe_send
from services.permissions import AdminFilter, AdminScope
from services.text import esc
from states.admin import AdminApplicationStates

logger = logging.getLogger(__name__)

router = Router()
router.message.filter(AdminFilter())
router.callback_query.filter(AdminFilter())

PAGE_SIZE = 5


# ---------------------------------------------------------------
# Tugmalar
# ---------------------------------------------------------------

def application_keyboard(application_id: int):
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="✅ Tasdiqlash",
                    callback_data=f"approve_application:{application_id}"
                ),
                InlineKeyboardButton(
                    text="❌ Rad etish",
                    callback_data=f"reject_application:{application_id}"
                ),
            ]
        ]
    )


def reject_reason_keyboard():
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="Sababsiz rad etish",
                    callback_data="reject_noreason"
                )
            ],
            [
                InlineKeyboardButton(
                    text="↩️ Bekor qilish",
                    callback_data="reject_abort"
                )
            ],
        ]
    )


# ---------------------------------------------------------------
# Yangi arizalar ro'yxati (sahifalab)
# ---------------------------------------------------------------

def _application_text(application, student, course, category_name, test):
    text = (
        f"📝 <b>Ariza №{application.id}</b>\n\n"
        f"👤 F.I.Sh.: {esc(student.full_name)}\n"
        f"📞 Telefon: {esc(student.phone)}\n"
        f"📂 Yo'nalish: {esc(category_name or '—')}\n"
        f"📚 Kurs: {esc(course.name)}\n"
        f"🕒 Dars vaqti: "
        f"{esc(application.preferred_time or 'Ko‘rsatilmagan')}\n"
    )

    if application.computer_level:
        text += f"💻 Kompyuter bilimi: {esc(application.computer_level)}\n"

    if test is not None:
        verdict = "✅ o'tgan" if test.passed else "❌ o'tmagan"
        text += (
            f"🧪 Test: {test.score}/{test.total_questions} ({verdict})\n"
        )

    text += (
        f"🎯 Maqsadi: {esc(application.purpose or 'Ko‘rsatilmagan')}\n"
        f"📅 Ariza sanasi: "
        f"{application.created_at.strftime('%d.%m.%Y %H:%M')}\n\n"
        "📌 Holati: Kutilmoqda"
    )

    return text


async def _send_applications_page(
    message: Message,
    scope: AdminScope,
    page: int
):
    async with async_session() as session:
        count_query = scope.limit(
            select(func.count(Application.id))
            .join(Course, Application.course_id == Course.id)
            .where(Application.status == "pending"),
            Course.category_id
        )
        total = (await session.execute(count_query)).scalar_one()

        if total == 0:
            await message.answer("📭 Hozircha yangi arizalar mavjud emas.")
            return

        pages = total_pages(total, PAGE_SIZE)
        page = clamp_page(page, pages)

        query = scope.limit(
            select(Application, Student, Course, CourseCategory.name)
            .join(Student, Application.student_id == Student.id)
            .join(Course, Application.course_id == Course.id)
            .outerjoin(
                CourseCategory, Course.category_id == CourseCategory.id
            )
            .where(Application.status == "pending"),
            Course.category_id
        ).order_by(Application.created_at.desc()) \
         .limit(PAGE_SIZE).offset(page * PAGE_SIZE)

        records = (await session.execute(query)).all()

        # Har bir talabaning oxirgi test natijasi
        student_ids = [student.id for _, student, _, _ in records]
        tests = {}

        if student_ids:
            result = await session.execute(
                select(TestResult)
                .where(TestResult.student_id.in_(student_ids))
                .order_by(TestResult.id)
            )
            for test in result.scalars():
                tests[test.student_id] = test

    await message.answer(
        f"📥 <b>Yangi arizalar: {total} ta</b>"
    )

    for application, student, course, category_name in records:
        await message.answer(
            _application_text(
                application, student, course, category_name,
                tests.get(student.id)
            ),
            reply_markup=application_keyboard(application.id)
        )

    nav = pagination_row("apps_page", page, pages)

    if nav:
        await message.answer(
            "Boshqa sahifalar:",
            reply_markup=InlineKeyboardMarkup(inline_keyboard=[nav])
        )


@router.message(F.text == "📥 Yangi arizalar")
async def show_new_applications(
    message: Message,
    state: FSMContext,
    scope: AdminScope
):
    await state.clear()
    await _send_applications_page(message, scope, 0)


@router.callback_query(F.data.startswith("apps_page:"))
async def change_applications_page(
    callback: CallbackQuery,
    scope: AdminScope
):
    page = int(callback.data.split(":")[1])

    try:
        await callback.message.edit_reply_markup(reply_markup=None)
    except Exception:
        pass

    await _send_applications_page(callback.message, scope, page)
    await callback.answer()


# ---------------------------------------------------------------
# Arizani tasdiqlash
# ---------------------------------------------------------------

async def _load_application(session, application_id: int):
    result = await session.execute(
        select(Application, Student, Course)
        .join(Student, Application.student_id == Student.id)
        .join(Course, Application.course_id == Course.id)
        .where(Application.id == application_id)
    )
    return result.first()


@router.callback_query(F.data.startswith("approve_application:"))
async def approve_application(callback: CallbackQuery, scope: AdminScope):
    application_id = int(callback.data.split(":")[1])

    try:
        async with async_session() as session:
            record = await _load_application(session, application_id)

            if not record:
                await callback.answer("Ariza topilmadi!", show_alert=True)
                return

            application, student, course = record

            if not scope.allows(course.category_id):
                await callback.answer(
                    "Bu yo'nalish sizga biriktirilmagan.",
                    show_alert=True
                )
                return

            if application.status != "pending":
                await callback.answer(
                    "Bu ariza avval ko'rib chiqilgan!",
                    show_alert=True
                )
                return

            # Shu kursda faol yozilish bo'lsa, yangisi yaratilmaydi
            result = await session.execute(
                select(Enrollment).where(
                    Enrollment.student_id == student.id,
                    Enrollment.course_id == course.id,
                    Enrollment.status == "active"
                )
            )
            enrollment = result.scalars().first()

            if enrollment is None:
                enrollment = Enrollment(
                    student_id=student.id,
                    course_id=course.id,
                    group_id=None,
                    status="active"
                )
                session.add(enrollment)
                await session.flush()

            application.status = "approved"
            await session.commit()

            enrollment_id = enrollment.id
            has_group = enrollment.group_id is not None
            student_telegram_id = student.telegram_id
            student_name = student.full_name
            course_name = course.name

    except IntegrityError:
        await callback.answer(
            "Bu ariza hozirgina ko'rib chiqilgan!",
            show_alert=True
        )
        return

    # Talabaga xabar
    delivered = await safe_send(
        callback.bot,
        student_telegram_id,
        f"🎉 Assalomu alaykum, <b>{esc(student_name)}</b>!\n\n"
        f"{esc(ACADEMY_NAME)}dagi <b>{esc(course_name)}</b> "
        "kursiga arizangiz tasdiqlandi!\n\n"
        f"📝 Ariza raqami: <b>#{application_id}</b>\n\n"
        "Tez orada sizni guruhga biriktirib, dars jadvalini "
        "yuboramiz."
    )

    # Ariza kartochkasini yangilash
    status_line = "\n\n✅ <b>Tasdiqlandi</b>"

    if not delivered:
        status_line += "\n⚠️ Talabaga xabar yuborilmadi."

    markup = None

    if not has_group:
        markup = InlineKeyboardMarkup(
            inline_keyboard=[[
                InlineKeyboardButton(
                    text="👥 Guruhga biriktirish",
                    callback_data=f"assign_student:{enrollment_id}"
                )
            ]]
        )

    try:
        await callback.message.edit_text(
            callback.message.html_text.replace(
                "\n\n📌 Holati: Kutilmoqda", ""
            ) + status_line,
            reply_markup=markup
        )
    except Exception:
        logger.warning("Ariza kartochkasini yangilab bo'lmadi")
        await callback.message.answer(
            f"✅ Ariza #{application_id} tasdiqlandi.",
            reply_markup=markup
        )

    await callback.answer("Ariza tasdiqlandi!")


# ---------------------------------------------------------------
# Arizani rad etish (sabab bilan)
# ---------------------------------------------------------------

@router.callback_query(F.data.startswith("reject_application:"))
async def start_rejection(
    callback: CallbackQuery,
    state: FSMContext,
    scope: AdminScope
):
    application_id = int(callback.data.split(":")[1])

    async with async_session() as session:
        record = await _load_application(session, application_id)

    if not record:
        await callback.answer("Ariza topilmadi!", show_alert=True)
        return

    application, student, course = record

    if not scope.allows(course.category_id):
        await callback.answer(
            "Bu yo'nalish sizga biriktirilmagan.",
            show_alert=True
        )
        return

    if application.status != "pending":
        await callback.answer(
            "Bu ariza avval ko'rib chiqilgan!",
            show_alert=True
        )
        return

    await state.set_state(AdminApplicationStates.reject_reason)
    await state.update_data(
        reject_application_id=application_id,
        reject_card_chat_id=callback.message.chat.id,
        reject_card_message_id=callback.message.message_id
    )

    await callback.message.answer(
        f"❌ <b>Ariza №{application_id}</b> ni rad etish.\n\n"
        "Rad etish sababini yozib yuboring. Sabab talabaga ham "
        "ko'rsatiladi.\n"
        "Yoki sababsiz rad etishingiz mumkin:",
        reply_markup=reject_reason_keyboard()
    )
    await callback.answer()


async def _finalize_rejection(
    bot,
    scope: AdminScope,
    data: dict,
    reason: str | None
) -> str:
    """Arizani rad etadi va talabaga xabar yuboradi. Admin uchun matn qaytaradi."""
    application_id = data["reject_application_id"]

    async with async_session() as session:
        record = await _load_application(session, application_id)

        if not record:
            return "Ariza topilmadi."

        application, student, course = record

        if not scope.allows(course.category_id):
            return "Bu yo'nalish sizga biriktirilmagan."

        if application.status != "pending":
            return "Bu ariza avval ko'rib chiqilgan."

        application.status = "rejected"
        application.reject_reason = reason
        await session.commit()

        student_telegram_id = student.telegram_id
        student_name = student.full_name
        course_name = course.name

    text = (
        f"Assalomu alaykum, <b>{esc(student_name)}</b>.\n\n"
        f"Afsuski, {esc(ACADEMY_NAME)}dagi <b>{esc(course_name)}</b> "
        "kursiga yuborgan arizangiz rad etildi.\n"
        f"📝 Ariza raqami: <b>#{application_id}</b>\n"
    )

    if reason:
        text += f"\n💬 <b>Sabab:</b> {esc(reason)}\n"

    text += (
        "\nBatafsil ma'lumot olish uchun administrator "
        "bilan bog'lanishingiz mumkin."
    )

    delivered = await safe_send(bot, student_telegram_id, text)

    # Ariza kartochkasidagi tugmalarni olib tashlash
    try:
        await bot.edit_message_reply_markup(
            chat_id=data["reject_card_chat_id"],
            message_id=data["reject_card_message_id"],
            reply_markup=None
        )
    except Exception:
        pass

    result = (
        f"❌ <b>Ariza №{application_id} rad etildi.</b>\n"
        f"👤 O'quvchi: {esc(student_name)}\n"
        f"📚 Kurs: {esc(course_name)}"
    )

    if reason:
        result += f"\n💬 Sabab: {esc(reason)}"

    if not delivered:
        result += "\n⚠️ Talabaga xabar yuborilmadi."

    return result


@router.message(
    AdminApplicationStates.reject_reason,
    F.text,
    ~F.text.in_(ADMIN_MENU_BUTTONS)
)
async def receive_reject_reason(
    message: Message,
    state: FSMContext,
    scope: AdminScope
):
    reason = message.text.strip()

    if len(reason) > 500:
        await message.answer(
            "Sabab juda uzun (500 belgigacha). Qisqaroq yozing."
        )
        return

    data = await state.get_data()
    await state.clear()

    await message.answer(
        await _finalize_rejection(message.bot, scope, data, reason)
    )


@router.callback_query(
    AdminApplicationStates.reject_reason,
    F.data == "reject_noreason"
)
async def reject_without_reason(
    callback: CallbackQuery,
    state: FSMContext,
    scope: AdminScope
):
    data = await state.get_data()
    await state.clear()

    try:
        await callback.message.edit_reply_markup(reply_markup=None)
    except Exception:
        pass

    await callback.message.answer(
        await _finalize_rejection(callback.bot, scope, data, None)
    )
    await callback.answer()


@router.callback_query(
    AdminApplicationStates.reject_reason,
    F.data == "reject_abort"
)
async def abort_rejection(callback: CallbackQuery, state: FSMContext):
    await state.clear()

    try:
        await callback.message.edit_text("Rad etish bekor qilindi.")
    except Exception:
        pass

    await callback.answer()