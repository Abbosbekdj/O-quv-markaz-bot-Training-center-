import logging
from datetime import date, datetime

from aiogram import F, Router
from aiogram.fsm.context import FSMContext
from aiogram.types import (
    CallbackQuery,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    Message,
)
from sqlalchemy import func, select

from config import ACADEMY_NAME
from database.db import async_session
from database.models import (
    Course,
    CourseCategory,
    Enrollment,
    Payment,
    Student,
    StudyGroup,
)
from handlers.admin.common import (
    ADMIN_MENU_BUTTONS,
    clamp_page,
    pagination_row,
    short,
    total_pages,
)
from keyboards.admin_menu import students_management_keyboard
from services.enrollments import groups_with_counts, is_group_full
from services.messaging import safe_send
from services.permissions import AdminFilter, AdminScope
from services.text import esc
from states.admin import AdminStudentStates

logger = logging.getLogger(__name__)

router = Router()
router.message.filter(AdminFilter())
router.callback_query.filter(AdminFilter())

PAGE_SIZE = 8
SEARCH_LIMIT = 10

TEXT_INPUT = (F.text, ~F.text.in_(ADMIN_MENU_BUTTONS))

STATUS_NAMES = {
    "active": "🟢 Faol",
    "completed": "🎓 Kursni tugatgan",
    "dropped": "🚪 Kursdan chiqqan",
}


# ---------------------------------------------------------------
# Yordamchilar
# ---------------------------------------------------------------

async def _load_enrollment(session, enrollment_id: int, scope: AdminScope):
    """(Enrollment, Student, Course) yoki None (topilmasa / ruxsat yo'q)."""
    result = await session.execute(
        select(Enrollment, Student, Course)
        .join(Student, Enrollment.student_id == Student.id)
        .join(Course, Enrollment.course_id == Course.id)
        .where(Enrollment.id == enrollment_id)
    )
    record = result.first()

    if record is None or not scope.allows(record[2].category_id):
        return None

    return record


def _format_date(value: str | None) -> str:
    if not value:
        return "Kiritilmagan"

    try:
        return date.fromisoformat(value).strftime("%d.%m.%Y")
    except ValueError:
        return value


async def _payment_summary(session, enrollment_id: int) -> str:
    result = await session.execute(
        select(Payment).where(Payment.enrollment_id == enrollment_id)
    )
    payments = result.scalars().all()

    if not payments:
        return "To'lovlar shakllantirilmagan"

    today = date.today().isoformat()
    paid = sum(1 for p in payments if p.status == "paid")
    active = [p for p in payments if p.status != "cancelled"]
    unpaid = [p for p in payments if p.status == "unpaid"]
    overdue = [p for p in unpaid if p.due_date and p.due_date < today]

    text = f"{paid}/{len(active)} oy to'langan"

    if unpaid:
        debt = sum(p.amount for p in unpaid)
        text += f"\n   ⏳ To'lanmagan: {len(unpaid)} oy ({debt:,} so'm)"

    if overdue:
        text += f"\n   ⚠️ Muddati o'tgan: {len(overdue)} oy"

    return text


def _card_keyboard(enrollment: Enrollment):
    eid = enrollment.id
    rows = [
        [
            InlineKeyboardButton(
                text="👤 Ismini o'zgartirish",
                callback_data=f"student_edit_name:{eid}"
            ),
            InlineKeyboardButton(
                text="📱 Telefonini o'zgartirish",
                callback_data=f"student_edit_phone:{eid}"
            ),
        ]
    ]

    rows.append([
        InlineKeyboardButton(
            text="💳 To'lovlari",
            callback_data=f"payment_student_select:{eid}"
        )
    ])

    if enrollment.status == "active":
        if enrollment.group_id is None:
            rows.append([
                InlineKeyboardButton(
                    text="👥 Guruhga biriktirish",
                    callback_data=f"assign_student:{eid}"
                )
            ])
        else:
            rows.append([
                InlineKeyboardButton(
                    text="🔄 Guruhini o'zgartirish",
                    callback_data=f"student_change_group:{eid}"
                ),
                InlineKeyboardButton(
                    text="➖ Guruhdan chiqarish",
                    callback_data=f"student_remove_group:{eid}"
                ),
            ])

        rows.append([
            InlineKeyboardButton(
                text="🎓 Kursni tugatdi",
                callback_data=f"student_complete:{eid}"
            ),
            InlineKeyboardButton(
                text="🚪 Kursdan chiqarish",
                callback_data=f"student_drop:{eid}"
            ),
        ])

    return InlineKeyboardMarkup(inline_keyboard=rows)


async def _send_card(message: Message, enrollment_id: int, scope: AdminScope):
    async with async_session() as session:
        record = await _load_enrollment(session, enrollment_id, scope)

        if record is None:
            await message.answer("O'quvchi yozuvi topilmadi.")
            return

        enrollment, student, course = record

        category = await session.get(CourseCategory, course.category_id)
        group = (
            await session.get(StudyGroup, enrollment.group_id)
            if enrollment.group_id else None
        )
        payments = await _payment_summary(session, enrollment.id)

    group_text = "biriktirilmagan"

    if group:
        group_text = f"{group.name} ({group.schedule or 'jadval yo‘q'})"

    text = (
        f"👤 <b>{esc(student.full_name)}</b>\n\n"
        f"🆔 O'quvchi ID: {student.id}\n"
        f"✈️ Telegram ID: <code>{student.telegram_id}</code>\n"
        f"📱 Telefon: {esc(student.phone)}\n"
        f"🎂 Tug'ilgan sana: {esc(_format_date(student.birth_date))}\n"
        f"📍 Hudud: {esc(student.region or 'Kiritilmagan')}\n\n"
        f"📂 Yo'nalish: {esc(category.name if category else '—')}\n"
        f"📚 Kurs: {esc(course.name)}\n"
        f"👥 Guruh: {esc(group_text)}\n"
        f"📅 Boshlangan sana: {esc(_format_date(enrollment.start_date))}\n"
        f"📌 Holati: {STATUS_NAMES.get(enrollment.status, enrollment.status)}\n"
        f"💳 To'lovlar: {payments}"
    )

    await message.answer(text, reply_markup=_card_keyboard(enrollment))


# ---------------------------------------------------------------
# Menyu va faol o'quvchilar ro'yxati
# ---------------------------------------------------------------

@router.message(F.text == "👨‍🎓 Talabalar")
async def open_students_menu(message: Message, state: FSMContext):
    await state.clear()

    await message.answer(
        "👨‍🎓 <b>O'QUVCHILARNI BOSHQARISH</b>\n\n"
        "Kerakli amalni tanlang:",
        reply_markup=students_management_keyboard()
    )


async def _show_students_page(
    message: Message,
    scope: AdminScope,
    page: int
):
    async with async_session() as session:
        count_query = scope.limit(
            select(func.count(Enrollment.id))
            .join(Course, Enrollment.course_id == Course.id)
            .where(Enrollment.status == "active"),
            Course.category_id
        )
        total = (await session.execute(count_query)).scalar_one()

        if total == 0:
            await message.answer("👨‍🎓 Hozircha faol o'quvchilar mavjud emas.")
            return

        pages = total_pages(total, PAGE_SIZE)
        page = clamp_page(page, pages)

        query = scope.limit(
            select(Enrollment, Student, Course, StudyGroup.name)
            .join(Student, Enrollment.student_id == Student.id)
            .join(Course, Enrollment.course_id == Course.id)
            .outerjoin(StudyGroup, Enrollment.group_id == StudyGroup.id)
            .where(Enrollment.status == "active"),
            Course.category_id
        ).order_by(Student.full_name) \
         .limit(PAGE_SIZE).offset(page * PAGE_SIZE)

        records = (await session.execute(query)).all()

    rows = [
        [
            InlineKeyboardButton(
                text=short(
                    f"{student.full_name} — {course.name} "
                    f"({group_name or 'guruhsiz'})"
                ),
                callback_data=f"student_card:{enrollment.id}"
            )
        ]
        for enrollment, student, course, group_name in records
    ]

    nav = pagination_row("students_page", page, pages)

    if nav:
        rows.append(nav)

    await message.answer(
        f"👨‍🎓 <b>Faol o'quvchilar: {total} ta</b>\n\n"
        "Ma'lumotini ko'rish va boshqarish uchun o'quvchini tanlang:",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=rows)
    )


@router.callback_query(F.data == "students_list")
async def show_students(callback: CallbackQuery, scope: AdminScope):
    await _show_students_page(callback.message, scope, 0)
    await callback.answer()


@router.callback_query(F.data.startswith("students_page:"))
async def change_students_page(callback: CallbackQuery, scope: AdminScope):
    page = int(callback.data.split(":")[1])

    try:
        await callback.message.delete()
    except Exception:
        pass

    await _show_students_page(callback.message, scope, page)
    await callback.answer()


@router.callback_query(F.data.startswith("student_card:"))
async def open_student_card(callback: CallbackQuery, scope: AdminScope):
    await _send_card(
        callback.message, int(callback.data.split(":")[1]), scope
    )
    await callback.answer()


# ---------------------------------------------------------------
# Qidirish (ism yoki telefon bo'yicha)
# ---------------------------------------------------------------

@router.callback_query(F.data == "student_search")
async def start_search(callback: CallbackQuery, state: FSMContext):
    await state.clear()
    await state.set_state(AdminStudentStates.search)

    await callback.message.answer(
        "🔍 O'quvchining <b>ismi</b> yoki <b>telefon raqamining</b> "
        "bir qismini yozing.\n\n"
        "Masalan: <code>Ali</code> yoki <code>9012</code>"
    )
    await callback.answer()


@router.message(AdminStudentStates.search, *TEXT_INPUT)
async def process_search(
    message: Message,
    state: FSMContext,
    scope: AdminScope
):
    query_text = message.text.strip()

    if len(query_text) < 2:
        await message.answer("Kamida 2 ta belgi kiriting.")
        return

    needle = query_text.casefold()
    digits = "".join(c for c in query_text if c.isdigit())

    async with async_session() as session:
        result = await session.execute(
            scope.limit(
                select(Enrollment, Student, Course)
                .join(Student, Enrollment.student_id == Student.id)
                .join(Course, Enrollment.course_id == Course.id),
                Course.category_id
            ).order_by(Student.full_name, Enrollment.id.desc())
        )
        records = result.all()

    matches = []

    for enrollment, student, course in records:
        phone_digits = "".join(c for c in student.phone if c.isdigit())

        if (
            needle in student.full_name.casefold()
            or (len(digits) >= 3 and digits in phone_digits)
        ):
            matches.append((enrollment, student, course))

    await state.clear()

    if not matches:
        await message.answer(
            "Hech narsa topilmadi. Boshqacha yozib ko'ring.\n"
            "(Faqat kursga yozilgan o'quvchilar qidiriladi.)"
        )
        return

    shown = matches[:SEARCH_LIMIT]

    rows = [
        [
            InlineKeyboardButton(
                text=short(
                    f"{STATUS_NAMES[enrollment.status][0]} "
                    f"{student.full_name} — {course.name}"
                    if enrollment.status in STATUS_NAMES
                    else f"{student.full_name} — {course.name}"
                ),
                callback_data=f"student_card:{enrollment.id}"
            )
        ]
        for enrollment, student, course in shown
    ]

    text = f"🔍 Topildi: <b>{len(matches)} ta</b>"

    if len(matches) > SEARCH_LIMIT:
        text += (
            f"\nBirinchi {SEARCH_LIMIT} tasi ko'rsatilmoqda, "
            "aniqroq yozing."
        )

    await message.answer(
        text, reply_markup=InlineKeyboardMarkup(inline_keyboard=rows)
    )


# ---------------------------------------------------------------
# Ism va telefonni tahrirlash
# ---------------------------------------------------------------

async def _start_edit(
    callback: CallbackQuery,
    state: FSMContext,
    scope: AdminScope,
    edit_state,
    prompt: str
):
    enrollment_id = int(callback.data.split(":")[1])

    async with async_session() as session:
        record = await _load_enrollment(session, enrollment_id, scope)

    if record is None:
        await callback.answer("O'quvchi topilmadi!", show_alert=True)
        return

    await state.clear()
    await state.update_data(edit_enrollment_id=enrollment_id)
    await state.set_state(edit_state)

    await callback.message.answer(prompt)
    await callback.answer()


@router.callback_query(F.data.startswith("student_edit_name:"))
async def student_edit_name_start(
    callback: CallbackQuery,
    state: FSMContext,
    scope: AdminScope
):
    await _start_edit(
        callback, state, scope,
        AdminStudentStates.waiting_for_name,
        "✏️ O'quvchining yangi ism-familiyasini kiriting:"
    )


@router.message(AdminStudentStates.waiting_for_name, *TEXT_INPUT)
async def student_edit_name_save(
    message: Message,
    state: FSMContext,
    scope: AdminScope
):
    new_name = message.text.strip()

    if len(new_name.split()) < 2:
        await message.answer(
            "Ism va familiyani to'liq kiriting.\nMasalan: Ali Valiyev"
        )
        return

    if len(new_name) > 200:
        await message.answer("Ism juda uzun. Qaytadan kiriting.")
        return

    data = await state.get_data()
    enrollment_id = data.get("edit_enrollment_id")

    async with async_session() as session:
        record = await _load_enrollment(session, enrollment_id, scope)

        if record is None:
            await message.answer("O'quvchi topilmadi!")
            await state.clear()
            return

        _, student, _ = record
        student.full_name = new_name
        await session.commit()

    await state.clear()
    await message.answer("✅ Ism-familiya yangilandi.")
    await _send_card(message, enrollment_id, scope)


@router.callback_query(F.data.startswith("student_edit_phone:"))
async def student_edit_phone_start(
    callback: CallbackQuery,
    state: FSMContext,
    scope: AdminScope
):
    await _start_edit(
        callback, state, scope,
        AdminStudentStates.waiting_for_phone,
        "📱 O'quvchining yangi telefon raqamini kiriting:\n\n"
        "Masalan: +998901234567"
    )


@router.message(AdminStudentStates.waiting_for_phone, *TEXT_INPUT)
async def student_edit_phone_save(
    message: Message,
    state: FSMContext,
    scope: AdminScope
):
    new_phone = message.text.strip()

    if len(new_phone) > 30 or len([c for c in new_phone if c.isdigit()]) < 7:
        await message.answer(
            "Telefon raqami noto'g'ri. Masalan: +998901234567"
        )
        return

    data = await state.get_data()
    enrollment_id = data.get("edit_enrollment_id")

    async with async_session() as session:
        record = await _load_enrollment(session, enrollment_id, scope)

        if record is None:
            await message.answer("O'quvchi topilmadi!")
            await state.clear()
            return

        _, student, _ = record
        student.phone = new_phone
        await session.commit()

    await state.clear()
    await message.answer("✅ Telefon raqami yangilandi.")
    await _send_card(message, enrollment_id, scope)


# ---------------------------------------------------------------
# Guruhni o'zgartirish (sig'im tekshiruvi bilan)
# ---------------------------------------------------------------

@router.callback_query(F.data.startswith("student_change_group:"))
async def student_change_group(callback: CallbackQuery, scope: AdminScope):
    enrollment_id = int(callback.data.split(":")[1])

    async with async_session() as session:
        record = await _load_enrollment(session, enrollment_id, scope)

        if record is None or record[0].status != "active":
            await callback.answer(
                "Faol o'quvchi yozuvi topilmadi!", show_alert=True
            )
            return

        enrollment, student, course = record
        groups = await groups_with_counts(
            session, course.id, exclude_group_id=enrollment.group_id
        )

    rows = []

    for group, count in groups:
        if is_group_full(group, count):
            continue

        capacity = group.max_students if group.max_students else "∞"
        rows.append([
            InlineKeyboardButton(
                text=short(
                    f"👥 {group.name} | {group.schedule or 'jadval yo‘q'} "
                    f"({count}/{capacity})"
                ),
                callback_data=f"student_set_group:{enrollment_id}:{group.id}"
            )
        ])

    if not rows:
        await callback.message.answer(
            "Bu kurs uchun bo'sh joyi bor boshqa faol guruh yo'q."
        )
        await callback.answer()
        return

    await callback.message.answer(
        f"👤 O'quvchi: <b>{esc(student.full_name)}</b>\n"
        f"📚 Kurs: {esc(course.name)}\n\n"
        "Yangi guruhni tanlang:",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=rows)
    )
    await callback.answer()


@router.callback_query(F.data.startswith("student_set_group:"))
async def student_set_group(callback: CallbackQuery, scope: AdminScope):
    try:
        _, enrollment_id, group_id = callback.data.split(":")
        enrollment_id = int(enrollment_id)
        group_id = int(group_id)
    except ValueError:
        await callback.answer("Noto'g'ri ma'lumot!", show_alert=True)
        return

    async with async_session() as session:
        record = await _load_enrollment(session, enrollment_id, scope)

        if record is None or record[0].status != "active":
            await callback.answer(
                "Faol o'quvchi yozuvi topilmadi!", show_alert=True
            )
            return

        enrollment, student, course = record
        group = await session.get(StudyGroup, group_id)

        if not group or not group.is_active:
            await callback.answer(
                "Tanlangan guruh faol emas!", show_alert=True
            )
            return

        if group.course_id != enrollment.course_id:
            await callback.answer(
                "Bu guruh o'quvchining kursiga mos emas!", show_alert=True
            )
            return

        groups = await groups_with_counts(session, course.id)
        count = next((c for g, c in groups if g.id == group.id), 0)

        if is_group_full(group, count):
            await callback.answer(
                "Bu guruh to'lib qoldi. Boshqa guruhni tanlang.",
                show_alert=True
            )
            return

        enrollment.group_id = group.id

        if not enrollment.start_date:
            enrollment.start_date = date.today().isoformat()

        await session.commit()

        student_name = student.full_name
        student_telegram_id = student.telegram_id
        group_name = group.name
        group_schedule = group.schedule or "Kiritilmagan"

    try:
        await callback.message.edit_reply_markup(reply_markup=None)
    except Exception:
        pass

    await callback.message.answer(
        "✅ <b>O'quvchining guruhi o'zgartirildi!</b>\n\n"
        f"👤 O'quvchi: {esc(student_name)}\n"
        f"👥 Yangi guruh: {esc(group_name)}"
    )

    await safe_send(
        callback.bot,
        student_telegram_id,
        f"🔄 <b>{esc(student_name)}</b>, sizning guruhingiz o'zgartirildi.\n\n"
        f"👥 Yangi guruh: <b>{esc(group_name)}</b>\n"
        f"🗓 Dars jadvali: <b>{esc(group_schedule)}</b>"
    )
    await callback.answer("Guruh o'zgartirildi!")


# ---------------------------------------------------------------
# Guruhdan chiqarish
# ---------------------------------------------------------------

def _confirm_keyboard(yes_data: str, yes_text: str):
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text=yes_text, callback_data=yes_data)],
            [InlineKeyboardButton(
                text="❌ Bekor qilish",
                callback_data="student_action_cancel"
            )],
        ]
    )


@router.callback_query(F.data == "student_action_cancel")
async def student_action_cancel(callback: CallbackQuery):
    try:
        await callback.message.edit_reply_markup(reply_markup=None)
    except Exception:
        pass

    await callback.message.answer("❌ Amal bekor qilindi.")
    await callback.answer()


@router.callback_query(F.data.startswith("student_remove_group:"))
async def student_remove_group(callback: CallbackQuery, scope: AdminScope):
    enrollment_id = int(callback.data.split(":")[1])

    async with async_session() as session:
        record = await _load_enrollment(session, enrollment_id, scope)

        if (
            record is None
            or record[0].status != "active"
            or record[0].group_id is None
        ):
            await callback.answer(
                "Guruhga biriktirilgan faol yozuv topilmadi!",
                show_alert=True
            )
            return

        enrollment, student, _ = record
        group = await session.get(StudyGroup, enrollment.group_id)

    await callback.message.answer(
        "⚠️ <b>DIQQAT!</b>\n\n"
        f"👤 O'quvchi: {esc(student.full_name)}\n"
        f"👥 Guruh: {esc(group.name if group else 'Noma’lum')}\n\n"
        "O'quvchi guruhdan chiqariladi, lekin kursda qoladi "
        "(keyin boshqa guruhga biriktirish mumkin).\n"
        "To'lovlar tarixi saqlanadi.",
        reply_markup=_confirm_keyboard(
            f"student_remove_group_ok:{enrollment_id}",
            "✅ Ha, guruhdan chiqarish"
        )
    )
    await callback.answer()


@router.callback_query(F.data.startswith("student_remove_group_ok:"))
async def student_remove_group_ok(callback: CallbackQuery, scope: AdminScope):
    enrollment_id = int(callback.data.split(":")[1])

    async with async_session() as session:
        record = await _load_enrollment(session, enrollment_id, scope)

        if (
            record is None
            or record[0].status != "active"
            or record[0].group_id is None
        ):
            await callback.answer(
                "O'quvchi guruhga biriktirilmagan yoki yozuv topilmadi!",
                show_alert=True
            )
            return

        enrollment, student, _ = record
        group = await session.get(StudyGroup, enrollment.group_id)
        student_name = student.full_name
        group_name = group.name if group else "Noma'lum"

        enrollment.group_id = None
        await session.commit()

    try:
        await callback.message.edit_reply_markup(reply_markup=None)
    except Exception:
        pass

    await callback.message.answer(
        "✅ <b>O'quvchi guruhdan chiqarildi!</b>\n\n"
        f"👤 O'quvchi: {esc(student_name)}\n"
        f"👥 Avvalgi guruh: {esc(group_name)}\n\n"
        "📌 Kursga yozilganligi va to'lovlar tarixi saqlandi."
    )
    await callback.answer("O'quvchi guruhdan chiqarildi!")


# ---------------------------------------------------------------
# Kursni tugatish va kursdan chiqarish
# ---------------------------------------------------------------

@router.callback_query(F.data.startswith("student_complete:"))
async def student_complete(callback: CallbackQuery, scope: AdminScope):
    enrollment_id = int(callback.data.split(":")[1])

    async with async_session() as session:
        record = await _load_enrollment(session, enrollment_id, scope)

        if record is None or record[0].status != "active":
            await callback.answer(
                "Faol o'quvchi yozuvi topilmadi!", show_alert=True
            )
            return

        _, student, course = record
        payments = await _payment_summary(session, enrollment_id)

    await callback.message.answer(
        "🎓 <b>KURSNI TUGATISH</b>\n\n"
        f"👤 O'quvchi: {esc(student.full_name)}\n"
        f"📚 Kurs: {esc(course.name)}\n"
        f"💳 To'lovlar: {payments}\n\n"
        "O'quvchi kursni tugatgan deb belgilanadi. Bu keyingi "
        "bosqich kursiga testsiz yozilish huquqini beradi.",
        reply_markup=_confirm_keyboard(
            f"student_complete_ok:{enrollment_id}",
            "✅ Ha, kursni tugatdi"
        )
    )
    await callback.answer()


@router.callback_query(F.data.startswith("student_complete_ok:"))
async def student_complete_ok(callback: CallbackQuery, scope: AdminScope):
    enrollment_id = int(callback.data.split(":")[1])

    async with async_session() as session:
        record = await _load_enrollment(session, enrollment_id, scope)

        if record is None or record[0].status != "active":
            await callback.answer(
                "Faol o'quvchi yozuvi topilmadi!", show_alert=True
            )
            return

        enrollment, student, course = record
        enrollment.status = "completed"
        enrollment.finished_at = datetime.now()
        await session.commit()

        student_name = student.full_name
        student_telegram_id = student.telegram_id
        course_name = course.name

    try:
        await callback.message.edit_reply_markup(reply_markup=None)
    except Exception:
        pass

    await callback.message.answer(
        "🎓 <b>Kurs tugatildi!</b>\n\n"
        f"👤 {esc(student_name)}\n"
        f"📚 {esc(course_name)}"
    )

    await safe_send(
        callback.bot,
        student_telegram_id,
        f"🎓 <b>Tabriklaymiz, {esc(student_name)}!</b>\n\n"
        f"Siz {esc(ACADEMY_NAME)}dagi <b>{esc(course_name)}</b> "
        "kursini muvaffaqiyatli tugatdingiz.\n"
        "Keyingi bosqich kurslari bilan «📚 Kurslar» bo'limida "
        "tanishishingiz mumkin."
    )
    await callback.answer("Kurs tugatildi!")


@router.callback_query(F.data.startswith("student_drop:"))
async def student_drop(callback: CallbackQuery, scope: AdminScope):
    enrollment_id = int(callback.data.split(":")[1])

    async with async_session() as session:
        record = await _load_enrollment(session, enrollment_id, scope)

        if record is None or record[0].status != "active":
            await callback.answer(
                "Faol o'quvchi yozuvi topilmadi!", show_alert=True
            )
            return

        _, student, course = record
        payments = await _payment_summary(session, enrollment_id)

    await callback.message.answer(
        "🚪 <b>KURSDAN CHIQARISH</b>\n\n"
        f"👤 O'quvchi: {esc(student.full_name)}\n"
        f"📚 Kurs: {esc(course.name)}\n"
        f"💳 To'lovlar: {payments}\n\n"
        "O'quvchi kursni tark etgan deb belgilanadi.\n"
        "• Muddati hali kelmagan to'lanmagan oylar <b>bekor qilinadi</b>\n"
        "• Muddati o'tgan qarzlar saqlanadi\n"
        "• To'langan to'lovlar o'zgarmaydi",
        reply_markup=_confirm_keyboard(
            f"student_drop_ok:{enrollment_id}",
            "✅ Ha, kursdan chiqarish"
        )
    )
    await callback.answer()


@router.callback_query(F.data.startswith("student_drop_ok:"))
async def student_drop_ok(callback: CallbackQuery, scope: AdminScope):
    enrollment_id = int(callback.data.split(":")[1])

    async with async_session() as session:
        record = await _load_enrollment(session, enrollment_id, scope)

        if record is None or record[0].status != "active":
            await callback.answer(
                "Faol o'quvchi yozuvi topilmadi!", show_alert=True
            )
            return

        enrollment, student, course = record
        enrollment.status = "dropped"
        enrollment.finished_at = datetime.now()

        # Muddati hali kelmagan (yoki muddati yo'q) to'lanmagan oylar bekor
        today = date.today().isoformat()
        result = await session.execute(
            select(Payment).where(
                Payment.enrollment_id == enrollment_id,
                Payment.status == "unpaid"
            )
        )
        cancelled = 0

        for payment in result.scalars():
            if payment.due_date is None or payment.due_date > today:
                payment.status = "cancelled"
                cancelled += 1

        await session.commit()

        student_name = student.full_name
        course_name = course.name

    try:
        await callback.message.edit_reply_markup(reply_markup=None)
    except Exception:
        pass

    await callback.message.answer(
        "🚪 <b>O'quvchi kursdan chiqarildi.</b>\n\n"
        f"👤 {esc(student_name)}\n"
        f"📚 {esc(course_name)}\n"
        f"💳 Bekor qilingan to'lovlar: {cancelled} ta"
    )
    await callback.answer("O'quvchi kursdan chiqarildi!")