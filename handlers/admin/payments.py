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
from keyboards.admin_menu import payments_management_keyboard
from services.messaging import safe_send
from services.permissions import AdminFilter, AdminScope
from services.text import esc
from states.admin import AdminPaymentStates

logger = logging.getLogger(__name__)

router = Router()
router.message.filter(AdminFilter())
router.callback_query.filter(AdminFilter())

LIST_PAGE_SIZE = 8
HISTORY_PAGE_SIZE = 10
SEARCH_LIMIT = 10

TEXT_INPUT = (F.text, ~F.text.in_(ADMIN_MENU_BUTTONS))

METHODS = {
    "n": "naqd",
    "k": "karta",
    "o": "o'tkazma",
}


# ---------------------------------------------------------------
# Yordamchilar
# ---------------------------------------------------------------

def _today() -> str:
    return date.today().isoformat()


def _fmt_due(value: str | None) -> str:
    if not value:
        return "belgilanmagan"

    try:
        return date.fromisoformat(value).strftime("%d.%m.%Y")
    except ValueError:
        return value


def _is_overdue(payment: Payment) -> bool:
    return (
        payment.status == "unpaid"
        and payment.due_date is not None
        and payment.due_date < _today()
    )


def _overdue_days(payment: Payment) -> int:
    try:
        return (date.today() - date.fromisoformat(payment.due_date)).days
    except (TypeError, ValueError):
        return 0


def _payment_query(scope: AdminScope):
    return scope.limit(
        select(Payment, Enrollment, Student, Course)
        .join(Enrollment, Payment.enrollment_id == Enrollment.id)
        .join(Student, Enrollment.student_id == Student.id)
        .join(Course, Enrollment.course_id == Course.id),
        Course.category_id
    )


async def _load_payment(session, payment_id: int, scope: AdminScope):
    result = await session.execute(
        _payment_query(scope).where(Payment.id == payment_id)
    )
    return result.first()


# ---------------------------------------------------------------
# Menyu
# ---------------------------------------------------------------

@router.message(F.text == "💳 To'lovlar")
async def open_payments_menu(message: Message, state: FSMContext):
    await state.clear()

    await message.answer(
        "💳 <b>TO'LOVLARNI BOSHQARISH</b>\n\nKerakli amalni tanlang:",
        reply_markup=payments_management_keyboard()
    )


# ---------------------------------------------------------------
# Muddati o'tgan va kutilayotgan to'lovlar (sahifalab)
# ---------------------------------------------------------------

async def _send_unpaid_page(
    message: Message,
    scope: AdminScope,
    page: int,
    overdue_only: bool
):
    conditions = [Payment.status == "unpaid"]

    if overdue_only:
        conditions += [
            Payment.due_date.is_not(None),
            Payment.due_date < _today()
        ]

    async with async_session() as session:
        stats = await session.execute(
            scope.limit(
                select(
                    func.count(Payment.id),
                    func.coalesce(func.sum(Payment.amount), 0)
                )
                .join(Enrollment, Payment.enrollment_id == Enrollment.id)
                .join(Course, Enrollment.course_id == Course.id)
                .where(*conditions),
                Course.category_id
            )
        )
        total, amount_sum = stats.one()

        title = (
            "⚠️ <b>MUDDATI O'TGAN TO'LOVLAR</b>"
            if overdue_only else "⏳ <b>KUTILAYOTGAN TO'LOVLAR</b>"
        )

        if total == 0:
            await message.answer(
                "🎉 Muddati o'tgan to'lovlar yo'q."
                if overdue_only
                else "🎉 Kutilayotgan to'lovlar yo'q."
            )
            return

        pages = total_pages(total, LIST_PAGE_SIZE)
        page = clamp_page(page, pages)

        result = await session.execute(
            _payment_query(scope)
            .where(*conditions)
            .order_by(
                Payment.due_date.is_(None),
                Payment.due_date,
                Payment.id
            )
            .limit(LIST_PAGE_SIZE)
            .offset(page * LIST_PAGE_SIZE)
        )
        records = result.all()

    rows = []

    for payment, enrollment, student, course in records:
        if _is_overdue(payment):
            icon = f"⚠️{_overdue_days(payment)}k"
        else:
            icon = "⏳"

        rows.append([
            InlineKeyboardButton(
                text=short(
                    f"{icon} {student.full_name} — "
                    f"{payment.payment_month} ({payment.amount:,})"
                ),
                callback_data=f"payment_mark:{payment.id}"
            )
        ])

    prefix = "payments_overdue_page" if overdue_only else "payments_unpaid_page"
    nav = pagination_row(prefix, page, pages)

    if nav:
        rows.append(nav)

    await message.answer(
        f"{title}\n\n"
        f"Jami: <b>{total} ta</b>, <b>{amount_sum:,} so'm</b>\n\n"
        "To'lovni qabul qilish uchun uni tanlang:",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=rows)
    )


@router.callback_query(F.data == "payment_overdue")
async def show_overdue(callback: CallbackQuery, scope: AdminScope):
    await _send_unpaid_page(callback.message, scope, 0, True)
    await callback.answer()


@router.callback_query(F.data == "payment_unpaid")
async def show_unpaid(callback: CallbackQuery, scope: AdminScope):
    await _send_unpaid_page(callback.message, scope, 0, False)
    await callback.answer()


@router.callback_query(F.data.startswith("payments_overdue_page:"))
async def change_overdue_page(callback: CallbackQuery, scope: AdminScope):
    page = int(callback.data.split(":")[1])

    try:
        await callback.message.delete()
    except Exception:
        pass

    await _send_unpaid_page(callback.message, scope, page, True)
    await callback.answer()


@router.callback_query(F.data.startswith("payments_unpaid_page:"))
async def change_unpaid_page(callback: CallbackQuery, scope: AdminScope):
    page = int(callback.data.split(":")[1])

    try:
        await callback.message.delete()
    except Exception:
        pass

    await _send_unpaid_page(callback.message, scope, page, False)
    await callback.answer()


# ---------------------------------------------------------------
# To'lovlar tarixi (to'langanlar)
# ---------------------------------------------------------------

async def _send_history_page(message: Message, scope: AdminScope, page: int):
    async with async_session() as session:
        stats = await session.execute(
            scope.limit(
                select(
                    func.count(Payment.id),
                    func.coalesce(func.sum(Payment.amount), 0)
                )
                .join(Enrollment, Payment.enrollment_id == Enrollment.id)
                .join(Course, Enrollment.course_id == Course.id)
                .where(Payment.status == "paid"),
                Course.category_id
            )
        )
        total, amount_sum = stats.one()

        if total == 0:
            await message.answer("📭 Hozircha tasdiqlangan to'lovlar yo'q.")
            return

        pages = total_pages(total, HISTORY_PAGE_SIZE)
        page = clamp_page(page, pages)

        result = await session.execute(
            _payment_query(scope)
            .where(Payment.status == "paid")
            .order_by(Payment.paid_at.desc(), Payment.id.desc())
            .limit(HISTORY_PAGE_SIZE)
            .offset(page * HISTORY_PAGE_SIZE)
        )
        records = result.all()

    text = (
        "📋 <b>TO'LOVLAR TARIXI</b>\n\n"
        f"Jami to'langan: <b>{total} ta, {amount_sum:,} so'm</b>\n"
        "━━━━━━━━━━━━━━━━━━"
    )

    for payment, enrollment, student, course in records:
        paid_at = (
            payment.paid_at.strftime("%d.%m.%Y %H:%M")
            if payment.paid_at else "—"
        )
        method = f" ({esc(payment.payment_method)})" if payment.payment_method else ""

        text += (
            f"\n\n✅ <b>{esc(student.full_name)}</b>\n"
            f"📚 {esc(course.name)} — {esc(payment.payment_month)}\n"
            f"💰 {payment.amount:,} so'm{method}\n"
            f"🕒 {paid_at}"
        )

    nav = pagination_row("payments_history_page", page, pages)

    await message.answer(
        text,
        reply_markup=(
            InlineKeyboardMarkup(inline_keyboard=[nav]) if nav else None
        )
    )


@router.callback_query(F.data == "payment_list")
async def show_history(callback: CallbackQuery, scope: AdminScope):
    await _send_history_page(callback.message, scope, 0)
    await callback.answer()


@router.callback_query(F.data.startswith("payments_history_page:"))
async def change_history_page(callback: CallbackQuery, scope: AdminScope):
    page = int(callback.data.split(":")[1])

    try:
        await callback.message.delete()
    except Exception:
        pass

    await _send_history_page(callback.message, scope, page)
    await callback.answer()


# ---------------------------------------------------------------
# O'quvchi tanlash (ro'yxat va qidirish)
# ---------------------------------------------------------------

def _enrollments_with_payments(scope: AdminScope):
    return scope.limit(
        select(Enrollment, Student, Course)
        .join(Student, Enrollment.student_id == Student.id)
        .join(Course, Enrollment.course_id == Course.id)
        .where(Enrollment.id.in_(select(Payment.enrollment_id))),
        Course.category_id
    )


async def _send_student_list(message: Message, scope: AdminScope, page: int):
    async with async_session() as session:
        total = (await session.execute(
            scope.limit(
                select(func.count(Enrollment.id))
                .join(Course, Enrollment.course_id == Course.id)
                .where(Enrollment.id.in_(select(Payment.enrollment_id))),
                Course.category_id
            )
        )).scalar_one()

        if total == 0:
            await message.answer(
                "Hozircha to'lovlari shakllantirilgan o'quvchilar yo'q.\n"
                "O'quvchi guruhga biriktirilgach, to'lovlar avtomatik "
                "yaratiladi."
            )
            return

        pages = total_pages(total, LIST_PAGE_SIZE)
        page = clamp_page(page, pages)

        result = await session.execute(
            _enrollments_with_payments(scope)
            .order_by(Student.full_name, Enrollment.id)
            .limit(LIST_PAGE_SIZE)
            .offset(page * LIST_PAGE_SIZE)
        )
        records = result.all()

    rows = [
        [InlineKeyboardButton(
            text=short(f"{student.full_name} — {course.name}"),
            callback_data=f"payment_student_select:{enrollment.id}"
        )]
        for enrollment, student, course in records
    ]

    nav = pagination_row("payments_students_page", page, pages)

    if nav:
        rows.append(nav)

    rows.append([InlineKeyboardButton(
        text="🔍 Qidirish", callback_data="payment_student_search"
    )])

    await message.answer(
        "👤 <b>O'QUVCHINI TANLANG</b>\n\n"
        "To'lovlarini ko'rmoqchi bo'lgan o'quvchini tanlang yoki "
        "qidiring:",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=rows)
    )


@router.callback_query(F.data == "payment_student")
async def select_student_payment(callback: CallbackQuery, scope: AdminScope):
    await _send_student_list(callback.message, scope, 0)
    await callback.answer()


@router.callback_query(F.data.startswith("payments_students_page:"))
async def change_students_page(callback: CallbackQuery, scope: AdminScope):
    page = int(callback.data.split(":")[1])

    try:
        await callback.message.delete()
    except Exception:
        pass

    await _send_student_list(callback.message, scope, page)
    await callback.answer()


@router.callback_query(F.data == "payment_student_search")
async def start_student_search(callback: CallbackQuery, state: FSMContext):
    await state.clear()
    await state.set_state(AdminPaymentStates.search)

    await callback.message.answer(
        "🔍 O'quvchining <b>ismi</b> yoki <b>telefon raqamining</b> "
        "bir qismini yozing."
    )
    await callback.answer()


@router.message(AdminPaymentStates.search, *TEXT_INPUT)
async def process_student_search(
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
            _enrollments_with_payments(scope)
            .order_by(Student.full_name, Enrollment.id)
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
        await message.answer("Hech narsa topilmadi. Boshqacha yozib ko'ring.")
        return

    rows = [
        [InlineKeyboardButton(
            text=short(f"{student.full_name} — {course.name}"),
            callback_data=f"payment_student_select:{enrollment.id}"
        )]
        for enrollment, student, course in matches[:SEARCH_LIMIT]
    ]

    text = f"🔍 Topildi: <b>{len(matches)} ta</b>"

    if len(matches) > SEARCH_LIMIT:
        text += f"\nBirinchi {SEARCH_LIMIT} tasi ko'rsatilmoqda, aniqroq yozing."

    await message.answer(
        text, reply_markup=InlineKeyboardMarkup(inline_keyboard=rows)
    )


# ---------------------------------------------------------------
# O'quvchi to'lovlari
# ---------------------------------------------------------------

async def _send_student_payments(
    message: Message, enrollment_id: int, scope: AdminScope
):
    async with async_session() as session:
        result = await session.execute(
            scope.limit(
                select(Enrollment, Student, Course)
                .join(Student, Enrollment.student_id == Student.id)
                .join(Course, Enrollment.course_id == Course.id),
                Course.category_id
            ).where(Enrollment.id == enrollment_id)
        )
        record = result.first()

        if not record:
            await message.answer("O'quvchi yozuvi topilmadi.")
            return

        enrollment, student, course = record

        payments = (await session.execute(
            select(Payment)
            .where(Payment.enrollment_id == enrollment_id)
            .order_by(Payment.id)
        )).scalars().all()

        group = (
            await session.get(StudyGroup, enrollment.group_id)
            if enrollment.group_id else None
        )

    if not payments:
        await message.answer(
            f"👤 <b>{esc(student.full_name)}</b>\n\n"
            "Bu o'quvchi uchun hali to'lov yozuvlari yaratilmagan "
            "(guruhga biriktirilganda shakllanadi)."
        )
        return

    paid_total = sum(p.amount for p in payments if p.status == "paid")
    unpaid = [p for p in payments if p.status == "unpaid"]
    unpaid_total = sum(p.amount for p in unpaid)
    overdue = [p for p in unpaid if _is_overdue(p)]
    cancelled = [p for p in payments if p.status == "cancelled"]

    text = (
        f"👤 <b>{esc(student.full_name)}</b>\n"
        f"📚 Kurs: {esc(course.name)}\n"
        f"👥 Guruh: {esc(group.name if group else 'biriktirilmagan')}\n\n"
        "💳 <b>TO'LOVLAR TARIXI</b>\n"
    )

    for payment in payments:
        if payment.status == "paid":
            when = (
                payment.paid_at.strftime("%d.%m.%Y")
                if payment.paid_at else ""
            )
            method = f", {esc(payment.payment_method)}" if payment.payment_method else ""
            line = f"✅ {esc(payment.payment_month)} — {payment.amount:,} ({when}{method})"
        elif payment.status == "cancelled":
            line = f"⛔ {esc(payment.payment_month)} — bekor qilingan"
        elif _is_overdue(payment):
            line = (
                f"⚠️ {esc(payment.payment_month)} — {payment.amount:,} "
                f"(muddati {_fmt_due(payment.due_date)}, "
                f"{_overdue_days(payment)} kun o'tgan)"
            )
        else:
            line = (
                f"⏳ {esc(payment.payment_month)} — {payment.amount:,} "
                f"(muddati {_fmt_due(payment.due_date)})"
            )

        text += f"\n{line}"

    text += (
        "\n\n━━━━━━━━━━━━━━━━━━\n"
        f"✅ To'langan: {paid_total:,} so'm\n"
        f"⏳ To'lanmagan: {unpaid_total:,} so'm"
    )

    if overdue:
        text += f"\n⚠️ Muddati o'tgan: {len(overdue)} oy"

    if cancelled:
        text += f"\n⛔ Bekor qilingan: {len(cancelled)} oy"

    rows = [
        [InlineKeyboardButton(
            text=short(
                f"✅ Qabul qilish: {p.payment_month} ({p.amount:,} so'm)"
            ),
            callback_data=f"payment_mark:{p.id}"
        )]
        for p in unpaid
    ]

    if paid_total:
        rows.append([InlineKeyboardButton(
            text="↩️ Xato tasdiqni qaytarish",
            callback_data=f"payment_revert_list:{enrollment_id}"
        )])

    await message.answer(
        text,
        reply_markup=(
            InlineKeyboardMarkup(inline_keyboard=rows) if rows else None
        )
    )


@router.callback_query(F.data.startswith("payment_student_select:"))
async def show_student_payments(callback: CallbackQuery, scope: AdminScope):
    await _send_student_payments(
        callback.message, int(callback.data.split(":")[1]), scope
    )
    await callback.answer()


# ---------------------------------------------------------------
# To'lovni qabul qilish (usulni tanlash = tasdiqlash)
# ---------------------------------------------------------------

@router.callback_query(F.data.startswith("payment_mark:"))
async def start_payment_confirmation(callback: CallbackQuery, scope: AdminScope):
    payment_id = int(callback.data.split(":")[1])

    async with async_session() as session:
        record = await _load_payment(session, payment_id, scope)

    if not record:
        await callback.answer("To'lov topilmadi!", show_alert=True)
        return

    payment, enrollment, student, course = record

    if payment.status != "unpaid":
        await callback.answer(
            "Bu to'lov allaqachon qabul qilingan yoki bekor qilingan!",
            show_alert=True
        )
        return

    overdue_line = ""

    if _is_overdue(payment):
        overdue_line = f"⚠️ Muddati o'tgan: {_overdue_days(payment)} kun\n"

    await callback.message.answer(
        "⚠️ <b>TO'LOVNI QABUL QILISH</b>\n\n"
        f"👤 O'quvchi: {esc(student.full_name)}\n"
        f"📚 Kurs: {esc(course.name)}\n"
        f"📅 Oy: {esc(payment.payment_month)}\n"
        f"💰 Summa: {payment.amount:,} so'm\n"
        f"⏰ Muddati: {_fmt_due(payment.due_date)}\n"
        f"{overdue_line}\n"
        "To'lov qaysi usulda qabul qilindi? Usulni tanlash to'lovni "
        "tasdiqlaydi va o'quvchiga xabar yuboriladi:",
        reply_markup=InlineKeyboardMarkup(
            inline_keyboard=[
                [
                    InlineKeyboardButton(
                        text="💵 Naqd",
                        callback_data=f"payment_pay:{payment_id}:n"
                    ),
                    InlineKeyboardButton(
                        text="💳 Karta",
                        callback_data=f"payment_pay:{payment_id}:k"
                    ),
                    InlineKeyboardButton(
                        text="🏦 O'tkazma",
                        callback_data=f"payment_pay:{payment_id}:o"
                    ),
                ],
                [InlineKeyboardButton(
                    text="❌ Bekor qilish",
                    callback_data="payment_action_cancel"
                )],
            ]
        )
    )
    await callback.answer()


@router.callback_query(F.data.startswith("payment_pay:"))
async def confirm_payment(callback: CallbackQuery, scope: AdminScope):
    try:
        _, payment_id, method_code = callback.data.split(":")
        payment_id = int(payment_id)
        method = METHODS[method_code]
    except (ValueError, KeyError):
        await callback.answer("Noto'g'ri ma'lumot!", show_alert=True)
        return

    async with async_session() as session:
        record = await _load_payment(session, payment_id, scope)

        if not record:
            await callback.answer("To'lov topilmadi!", show_alert=True)
            return

        payment, enrollment, student, course = record

        if payment.status != "unpaid":
            await callback.answer(
                "Bu to'lov allaqachon qabul qilingan yoki bekor qilingan!",
                show_alert=True
            )
            return

        payment.status = "paid"
        payment.paid_at = datetime.now()
        payment.payment_method = method
        payment.confirmed_by = callback.from_user.id
        await session.commit()

        enrollment_id = enrollment.id
        student_name = student.full_name
        student_telegram_id = student.telegram_id
        course_name = course.name
        month = payment.payment_month
        amount = payment.amount
        paid_at = payment.paid_at
        receipt = payment.id

    try:
        await callback.message.edit_text(
            "🎉 <b>TO'LOV QABUL QILINDI!</b>\n\n"
            f"👤 O'quvchi: {esc(student_name)}\n"
            f"📚 Kurs: {esc(course_name)}\n"
            f"📅 Oy: {esc(month)}\n"
            f"💰 Summa: {amount:,} so'm\n"
            f"💳 Usul: {esc(method)}\n"
            f"🕒 Sana: {paid_at.strftime('%d.%m.%Y %H:%M')}",
            reply_markup=InlineKeyboardMarkup(
                inline_keyboard=[[InlineKeyboardButton(
                    text="💳 O'quvchi to'lovlari",
                    callback_data=f"payment_student_select:{enrollment_id}"
                )]]
            )
        )
    except Exception:
        await callback.message.answer("🎉 To'lov qabul qilindi!")

    delivered = await safe_send(
        callback.bot,
        student_telegram_id,
        "🎉 <b>TO'LOVINGIZ QABUL QILINDI!</b>\n\n"
        f"Hurmatli <b>{esc(student_name)}</b>, {esc(ACADEMY_NAME)} "
        "uchun to'lovingiz qabul qilindi.\n\n"
        f"📚 Kurs: {esc(course_name)}\n"
        f"📅 To'lov oyi: {esc(month)}\n"
        f"💰 Summa: {amount:,} so'm\n"
        f"💳 Usul: {esc(method)}\n"
        f"🕒 Sana: {paid_at.strftime('%d.%m.%Y %H:%M')}\n"
        f"🧾 Chek raqami: #{receipt}\n\n"
        "Rahmat! 🚀"
    )

    if not delivered:
        await callback.message.answer(
            "⚠️ To'lov qabul qilindi, lekin o'quvchiga xabar yuborilmadi "
            "(botni bloklagan bo'lishi mumkin)."
        )

    await callback.answer("To'lov qabul qilindi!")


@router.callback_query(F.data == "payment_action_cancel")
async def cancel_payment_action(callback: CallbackQuery):
    try:
        await callback.message.edit_text(
            "❌ Amal bekor qilindi. To'lov holati o'zgartirilmadi."
        )
    except Exception:
        await callback.message.answer("❌ Amal bekor qilindi.")

    await callback.answer()


# ---------------------------------------------------------------
# Xato tasdiqlangan to'lovni qaytarish
# ---------------------------------------------------------------

@router.callback_query(F.data.startswith("payment_revert_list:"))
async def revert_list(callback: CallbackQuery, scope: AdminScope):
    enrollment_id = int(callback.data.split(":")[1])

    async with async_session() as session:
        result = await session.execute(
            _payment_query(scope).where(
                Payment.enrollment_id == enrollment_id,
                Payment.status == "paid"
            ).order_by(Payment.id)
        )
        records = result.all()

    if not records:
        await callback.answer("To'langan oylar topilmadi!", show_alert=True)
        return

    rows = [
        [InlineKeyboardButton(
            text=short(
                f"↩️ {payment.payment_month} — {payment.amount:,} so'm"
            ),
            callback_data=f"payment_revert:{payment.id}"
        )]
        for payment, _, _, _ in records
    ]

    await callback.message.answer(
        "↩️ <b>TASDIQNI QAYTARISH</b>\n\n"
        "Xato tasdiqlangan to'lovni tanlang. U yana «to'lanmagan» "
        "holatiga qaytadi:",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=rows)
    )
    await callback.answer()


@router.callback_query(F.data.startswith("payment_revert:"))
async def revert_start(callback: CallbackQuery, scope: AdminScope):
    payment_id = int(callback.data.split(":")[1])

    async with async_session() as session:
        record = await _load_payment(session, payment_id, scope)

    if not record:
        await callback.answer("To'lov topilmadi!", show_alert=True)
        return

    payment, _, student, course = record

    if payment.status != "paid":
        await callback.answer("Bu to'lov tasdiqlanmagan!", show_alert=True)
        return

    await callback.message.answer(
        "⚠️ <b>TASDIQNI QAYTARISH</b>\n\n"
        f"👤 {esc(student.full_name)}\n"
        f"📚 {esc(course.name)} — {esc(payment.payment_month)}\n"
        f"💰 {payment.amount:,} so'm\n\n"
        "To'lov «to'lanmagan» holatiga qaytariladi va o'quvchiga "
        "xabar yuboriladi.",
        reply_markup=InlineKeyboardMarkup(
            inline_keyboard=[
                [InlineKeyboardButton(
                    text="✅ Ha, qaytarish",
                    callback_data=f"payment_revert_ok:{payment_id}"
                )],
                [InlineKeyboardButton(
                    text="❌ Bekor qilish",
                    callback_data="payment_action_cancel"
                )],
            ]
        )
    )
    await callback.answer()


@router.callback_query(F.data.startswith("payment_revert_ok:"))
async def revert_confirm(callback: CallbackQuery, scope: AdminScope):
    payment_id = int(callback.data.split(":")[1])

    async with async_session() as session:
        record = await _load_payment(session, payment_id, scope)

        if not record:
            await callback.answer("To'lov topilmadi!", show_alert=True)
            return

        payment, enrollment, student, course = record

        if payment.status != "paid":
            await callback.answer("Bu to'lov tasdiqlanmagan!", show_alert=True)
            return

        payment.status = "unpaid"
        payment.paid_at = None
        payment.payment_method = None
        payment.confirmed_by = None
        await session.commit()

        enrollment_id = enrollment.id
        student_name = student.full_name
        student_telegram_id = student.telegram_id
        course_name = course.name
        month = payment.payment_month

    logger.info(
        "To'lov #%s tasdiqi qaytarildi (admin %s)",
        payment_id, callback.from_user.id
    )

    try:
        await callback.message.edit_text(
            "↩️ <b>Tasdiq qaytarildi.</b>\n\n"
            f"👤 {esc(student_name)}\n"
            f"📅 {esc(month)} — to'lanmagan holatiga qaytdi."
        )
    except Exception:
        await callback.message.answer("↩️ Tasdiq qaytarildi.")

    await safe_send(
        callback.bot,
        student_telegram_id,
        f"ℹ️ <b>{esc(student_name)}</b>, {esc(course_name)} kursi uchun "
        f"<b>{esc(month)}</b> to'lovi xato tasdiqlangani aniqlanib, "
        "bekor qilindi. Savollar bo'lsa, administrator bilan "
        "bog'laning."
    )

    await _send_student_payments(callback.message, enrollment_id, scope)
    await callback.answer("Tasdiq qaytarildi!")