import logging
from datetime import date

from aiogram import F, Router
from aiogram.types import (
    CallbackQuery,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
)
from sqlalchemy import func, select

from config import ACADEMY_NAME
from database.db import async_session
from database.models import Course, Enrollment, Student, StudyGroup
from handlers.admin.common import (
    clamp_page,
    pagination_row,
    short,
    total_pages,
)
from services.dates import payment_due_date
from services.enrollments import ensure_payments, group_member_count
from services.messaging import safe_send
from services.permissions import AdminFilter, AdminScope
from services.text import esc

logger = logging.getLogger(__name__)

router = Router()
router.message.filter(AdminFilter())
router.callback_query.filter(AdminFilter())

PAGE_SIZE = 8


def _unassigned_query(scope: AdminScope):
    return scope.limit(
        select(Enrollment, Student, Course)
        .join(Student, Enrollment.student_id == Student.id)
        .join(Course, Enrollment.course_id == Course.id)
        .where(
            Enrollment.status == "active",
            Enrollment.group_id.is_(None)
        ),
        Course.category_id
    )


# ---------------------------------------------------------------
# Guruhga biriktirilmagan o'quvchilar ro'yxati (sahifalab)
# ---------------------------------------------------------------

async def _show_unassigned(callback: CallbackQuery, scope: AdminScope, page: int):
    async with async_session() as session:
        count_query = scope.limit(
            select(func.count(Enrollment.id))
            .join(Course, Enrollment.course_id == Course.id)
            .where(
                Enrollment.status == "active",
                Enrollment.group_id.is_(None)
            ),
            Course.category_id
        )
        total = (await session.execute(count_query)).scalar_one()

        if total == 0:
            await callback.message.answer(
                "👨‍🎓 Hozircha guruhga biriktirilmagan "
                "faol o'quvchilar mavjud emas."
            )
            return

        pages = total_pages(total, PAGE_SIZE)
        page = clamp_page(page, pages)

        result = await session.execute(
            _unassigned_query(scope)
            .order_by(Enrollment.id.desc())
            .limit(PAGE_SIZE)
            .offset(page * PAGE_SIZE)
        )
        records = result.all()

    rows = [
        [
            InlineKeyboardButton(
                text=short(f"{student.full_name} — {course.name}"),
                callback_data=f"assign_student:{enrollment.id}"
            )
        ]
        for enrollment, student, course in records
    ]

    nav = pagination_row("assign_list", page, pages)

    if nav:
        rows.append(nav)

    await callback.message.answer(
        "👨‍🎓 <b>GURUHGA BIRIKTIRILMAGAN O‘QUVCHILAR</b>\n"
        f"Jami: {total} ta\n\n"
        "Guruhga biriktirmoqchi bo'lgan o'quvchini tanlang:",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=rows)
    )


@router.callback_query(F.data == "group_assign")
async def show_unassigned_students(callback: CallbackQuery, scope: AdminScope):
    await _show_unassigned(callback, scope, 0)
    await callback.answer()


@router.callback_query(F.data.startswith("assign_list:"))
async def change_unassigned_page(callback: CallbackQuery, scope: AdminScope):
    page = int(callback.data.split(":")[1])

    try:
        await callback.message.delete()
    except Exception:
        pass

    await _show_unassigned(callback, scope, page)
    await callback.answer()


# ---------------------------------------------------------------
# O'quvchi tanlangach: kursning bo'sh joyi bor guruhlari
# ---------------------------------------------------------------

@router.callback_query(F.data.startswith("assign_student:"))
async def select_student_for_group(callback: CallbackQuery, scope: AdminScope):
    enrollment_id = int(callback.data.split(":")[1])

    async with async_session() as session:
        result = await session.execute(
            select(Enrollment, Student, Course)
            .join(Student, Enrollment.student_id == Student.id)
            .join(Course, Enrollment.course_id == Course.id)
            .where(
                Enrollment.id == enrollment_id,
                Enrollment.status == "active",
                Enrollment.group_id.is_(None)
            )
        )
        record = result.first()

        if not record:
            await callback.answer(
                "O'quvchi topilmadi yoki allaqachon guruhga biriktirilgan!",
                show_alert=True
            )
            return

        enrollment, student, course = record

        if not scope.allows(course.category_id):
            await callback.answer(
                "Bu yo'nalish sizga biriktirilmagan.",
                show_alert=True
            )
            return

        # Guruhlar va ulardagi faol o'quvchilar soni
        members = (
            select(
                Enrollment.group_id.label("group_id"),
                func.count(Enrollment.id).label("members")
            )
            .where(
                Enrollment.status == "active",
                Enrollment.group_id.is_not(None)
            )
            .group_by(Enrollment.group_id)
            .subquery()
        )

        result = await session.execute(
            select(StudyGroup, func.coalesce(members.c.members, 0))
            .outerjoin(members, members.c.group_id == StudyGroup.id)
            .where(
                StudyGroup.course_id == course.id,
                StudyGroup.is_active == True
            )
            .order_by(StudyGroup.id.desc())
        )
        groups = result.all()

    if not groups:
        await callback.message.answer(
            f"👤 O'quvchi: <b>{esc(student.full_name)}</b>\n"
            f"📚 Kurs: <b>{esc(course.name)}</b>\n\n"
            "Ushbu kurs uchun hali faol guruh mavjud emas."
        )
        await callback.answer()
        return

    rows = []
    full_count = 0

    for group, member_count in groups:
        if group.max_students is not None and member_count >= group.max_students:
            full_count += 1
            continue

        capacity = group.max_students if group.max_students else "∞"

        rows.append([
            InlineKeyboardButton(
                text=short(
                    f"{group.name} — {group.schedule or 'Jadval yo‘q'} "
                    f"({member_count}/{capacity})"
                ),
                callback_data=f"assign_group:{enrollment.id}:{group.id}"
            )
        ])

    text = (
        f"👤 <b>Tanlangan o'quvchi:</b> {esc(student.full_name)}\n"
        f"📚 <b>Kurs:</b> {esc(course.name)}\n\n"
    )

    if not rows:
        await callback.message.answer(
            text + "Barcha guruhlar to'lgan. Yangi guruh oching "
            "yoki guruh sig'imini oshiring."
        )
        await callback.answer()
        return

    if full_count:
        text += f"🔒 To'lgan guruhlar: {full_count} ta (ko'rsatilmadi)\n\n"

    await callback.message.answer(
        text + "Quyidagi guruhlardan birini tanlang:",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=rows)
    )
    await callback.answer()


# ---------------------------------------------------------------
# Guruhga biriktirish: boshlanish sanasi va to'lovlar
# ---------------------------------------------------------------

@router.callback_query(F.data.startswith("assign_group:"))
async def assign_student_to_group(callback: CallbackQuery, scope: AdminScope):
    try:
        _, enrollment_id, group_id = callback.data.split(":")
        enrollment_id = int(enrollment_id)
        group_id = int(group_id)
    except (ValueError, AttributeError):
        await callback.answer("Noto'g'ri ma'lumot yuborildi!", show_alert=True)
        return

    async with async_session() as session:
        result = await session.execute(
            select(Enrollment, Student, Course)
            .join(Student, Enrollment.student_id == Student.id)
            .join(Course, Enrollment.course_id == Course.id)
            .where(
                Enrollment.id == enrollment_id,
                Enrollment.status == "active",
                Enrollment.group_id.is_(None)
            )
        )
        record = result.first()

        if not record:
            await callback.answer(
                "O'quvchi topilmadi yoki allaqachon guruhga biriktirilgan!",
                show_alert=True
            )
            return

        enrollment, student, course = record

        if not scope.allows(course.category_id):
            await callback.answer(
                "Bu yo'nalish sizga biriktirilmagan.",
                show_alert=True
            )
            return

        result = await session.execute(
            select(StudyGroup).where(
                StudyGroup.id == group_id,
                StudyGroup.course_id == course.id,
                StudyGroup.is_active == True
            )
        )
        group = result.scalar_one_or_none()

        if not group:
            await callback.answer(
                "Guruh topilmadi yoki faol emas!",
                show_alert=True
            )
            return

        # Sig'imni qayta tekshirish (ro'yxat ochilgandan beri to'lgan bo'lishi mumkin)
        if group.max_students is not None:
            if await group_member_count(session, group.id) >= group.max_students:
                await callback.answer(
                    "Bu guruh to'lib qoldi. Boshqa guruhni tanlang.",
                    show_alert=True
                )
                return

        start = date.today()

        enrollment.group_id = group.id
        enrollment.start_date = start.isoformat()

        await ensure_payments(session, enrollment, course, start)
        await session.commit()

        student_name = student.full_name
        student_telegram_id = student.telegram_id
        course_name = course.name
        group_name = group.name
        group_schedule = group.schedule or "Kiritilmagan"
        duration = course.duration_months
        monthly_price = course.monthly_price
        total_price = duration * monthly_price

    first_due = payment_due_date(start, 1).strftime("%d.%m.%Y")

    try:
        await callback.message.edit_reply_markup(reply_markup=None)
    except Exception:
        pass

    await callback.message.answer(
        "🎉 <b>O'quvchi guruhga muvaffaqiyatli biriktirildi!</b>\n\n"
        f"👨‍🎓 <b>O'quvchi:</b> {esc(student_name)}\n"
        f"📚 <b>Kurs:</b> {esc(course_name)}\n"
        f"👥 <b>Guruh:</b> {esc(group_name)}\n"
        f"🗓 <b>Dars jadvali:</b> {esc(group_schedule)}\n\n"
        "💳 <b>To'lovlar avtomatik shakllantirildi:</b>\n"
        f"📅 Davomiyligi: {duration} oy\n"
        f"💰 Oylik to'lov: {monthly_price:,} so'm\n"
        f"💵 Umumiy summa: {total_price:,} so'm\n"
        f"⏰ Birinchi to'lov muddati: {first_due}"
    )

    delivered = await safe_send(
        callback.bot,
        student_telegram_id,
        f"🎉 <b>Tabriklaymiz, {esc(student_name)}!</b>\n\n"
        f"Siz {esc(ACADEMY_NAME)} guruhiga muvaffaqiyatli "
        "biriktirildingiz.\n\n"
        f"📚 <b>Kurs:</b> {esc(course_name)}\n"
        f"👥 <b>Guruh:</b> {esc(group_name)}\n"
        f"🗓 <b>Dars jadvali:</b> {esc(group_schedule)}\n\n"
        "💳 <b>To'lov ma'lumotlari:</b>\n"
        f"📅 Davomiyligi: {duration} oy\n"
        f"💰 Oylik to'lov: {monthly_price:,} so'm\n"
        f"💵 Umumiy summa: {total_price:,} so'm\n"
        f"⏰ Birinchi to'lov muddati: {first_due}\n\n"
        "Darslarda faol ishtirok etishingizni tilaymiz! 🚀"
    )

    if not delivered:
        await callback.message.answer(
            "⚠️ O'quvchiga Telegram xabari yuborilmadi."
        )

    await callback.answer("O'quvchi guruhga biriktirildi!")