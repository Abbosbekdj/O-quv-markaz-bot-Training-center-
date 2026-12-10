import asyncio
import logging
from collections import defaultdict
from datetime import date, datetime, timedelta

from aiogram import F, Router
from aiogram.fsm.context import FSMContext
from aiogram.types import BufferedInputFile, CallbackQuery, Message
from sqlalchemy import func, select

from database.db import async_session
from database.models import (
    Application,
    Course,
    CourseCategory,
    Enrollment,
    Payment,
    Student,
    StudyGroup,
    Teacher,
    TestAttempt,
)
from keyboards.admin_menu import (
    excel_reports_keyboard,
    reports_management_keyboard,
)
from services.excel_reports import (
    create_debtors_excel,
    create_groups_excel,
    create_payments_excel,
    create_students_excel,
    excel_filename,
)
from services.permissions import AdminFilter, AdminScope
from services.text import answer_long, esc

logger = logging.getLogger(__name__)

router = Router()
router.message.filter(AdminFilter())
router.callback_query.filter(AdminFilter())

ENROLLMENT_STATUS = {
    "active": "Faol",
    "completed": "Kursni tugatgan",
    "dropped": "Kursdan chiqqan",
}

PAYMENT_STATUS = {
    "paid": "To'langan",
    "unpaid": "Kutilmoqda",
    "cancelled": "Bekor qilingan",
}


def _today() -> str:
    return date.today().isoformat()


def _money(value: int) -> str:
    return f"{value:,} so'm"


def _title_for(scope: AdminScope) -> str:
    return "" if scope.is_super else "\n<i>(faqat sizning yo'nalishlaringiz)</i>"


# ---------------------------------------------------------------
# Menyu
# ---------------------------------------------------------------

@router.message(F.text == "📊 Hisobotlar")
async def open_reports_menu(message: Message, state: FSMContext):
    await state.clear()

    await message.answer(
        "📊 <b>HISOBOTLAR BO'LIMI</b>\n\n"
        "Kerakli hisobot turini tanlang:",
        reply_markup=reports_management_keyboard()
    )


@router.message(F.text == "📥 Excel hisobotlar")
async def open_excel_reports(message: Message, state: FSMContext):
    await state.clear()

    await message.answer(
        "📥 <b>EXCEL HISOBOTLAR</b>\n\n"
        "Yuklab olmoqchi bo'lgan hisobot turini tanlang:",
        reply_markup=excel_reports_keyboard()
    )


# ---------------------------------------------------------------
# Umumiy hisobot
# ---------------------------------------------------------------

@router.callback_query(F.data == "report_general")
async def report_general(callback: CallbackQuery, scope: AdminScope):
    async with async_session() as session:

        async def enrollments(*conditions):
            return (await session.execute(
                scope.limit(
                    select(func.count(Enrollment.id))
                    .join(Course, Enrollment.course_id == Course.id)
                    .where(*conditions),
                    Course.category_id
                )
            )).scalar_one()

        active = await enrollments(Enrollment.status == "active")
        completed = await enrollments(Enrollment.status == "completed")
        dropped = await enrollments(Enrollment.status == "dropped")
        unassigned = await enrollments(
            Enrollment.status == "active", Enrollment.group_id.is_(None)
        )

        students_total = (await session.execute(
            scope.limit(
                select(func.count(func.distinct(Enrollment.student_id)))
                .join(Course, Enrollment.course_id == Course.id),
                Course.category_id
            )
        )).scalar_one()

        app_rows = (await session.execute(
            scope.limit(
                select(Application.status, func.count(Application.id))
                .join(Course, Application.course_id == Course.id)
                .group_by(Application.status),
                Course.category_id
            )
        )).all()
        apps = dict(app_rows)

        groups_active = (await session.execute(
            scope.limit(
                select(func.count(StudyGroup.id))
                .join(Course, StudyGroup.course_id == Course.id)
                .where(StudyGroup.is_active == True),
                Course.category_id
            )
        )).scalar_one()

        courses_active = (await session.execute(
            scope.limit(
                select(func.count(Course.id))
                .where(Course.is_active == True),
                Course.category_id
            )
        )).scalar_one()

        per_category = (await session.execute(
            scope.limit(
                select(CourseCategory.name, func.count(Enrollment.id))
                .select_from(Enrollment)
                .join(Course, Enrollment.course_id == Course.id)
                .join(CourseCategory, Course.category_id == CourseCategory.id)
                .where(Enrollment.status == "active")
                .group_by(CourseCategory.name),
                Course.category_id
            ).order_by(CourseCategory.name)
        )).all()

    text = (
        "📈 <b>UMUMIY HISOBOT</b>"
        f"{_title_for(scope)}\n\n"
        f"👨‍🎓 Kursga yozilgan o'quvchilar: <b>{students_total}</b>\n"
        f"🟢 Faol: <b>{active}</b> "
        f"(guruhsiz: {unassigned})\n"
        f"🎓 Kursni tugatgan: <b>{completed}</b>\n"
        f"🚪 Kursdan chiqqan: <b>{dropped}</b>\n\n"
        "📥 <b>Arizalar</b>\n"
        f"⏳ Kutilayotgan: <b>{apps.get('pending', 0)}</b>\n"
        f"🟢 Tasdiqlangan: <b>{apps.get('approved', 0)}</b>\n"
        f"🔴 Rad etilgan: <b>{apps.get('rejected', 0)}</b>\n"
        f"⚪ Bekor qilingan: <b>{apps.get('cancelled', 0)}</b>\n\n"
        f"📚 Faol kurslar: <b>{courses_active}</b>\n"
        f"👥 Faol guruhlar: <b>{groups_active}</b>"
    )

    if len(per_category) > 1 or (per_category and scope.is_super):
        text += "\n\n📂 <b>Yo'nalishlar bo'yicha faol o'quvchilar</b>"

        for name, count in per_category:
            text += f"\n• {esc(name)}: <b>{count}</b>"

    await callback.message.answer(text)
    await callback.answer()


# ---------------------------------------------------------------
# Kurslar bo'yicha
# ---------------------------------------------------------------

@router.callback_query(F.data == "report_courses")
async def report_courses(callback: CallbackQuery, scope: AdminScope):
    async with async_session() as session:
        result = await session.execute(
            scope.limit(
                select(
                    Course,
                    CourseCategory.name,
                    func.count(Enrollment.id)
                )
                .outerjoin(
                    CourseCategory, Course.category_id == CourseCategory.id
                )
                .outerjoin(
                    Enrollment,
                    (Enrollment.course_id == Course.id)
                    & (Enrollment.status == "active")
                )
                .group_by(Course.id, CourseCategory.name),
                Course.category_id
            ).order_by(CourseCategory.name, Course.level, Course.name)
        )
        courses = result.all()

        group_rows = (await session.execute(
            select(StudyGroup.course_id, func.count(StudyGroup.id))
            .where(StudyGroup.is_active == True)
            .group_by(StudyGroup.course_id)
        )).all()
        group_counts = dict(group_rows)

    if not courses:
        await callback.message.answer("Hozircha kurslar mavjud emas.")
        await callback.answer()
        return

    text = f"📚 <b>KURSLAR BO'YICHA HISOBOT</b>{_title_for(scope)}"
    current_category = object()
    total_students = 0

    for course, category_name, students in courses:
        total_students += students

        if category_name != current_category:
            current_category = category_name
            text += f"\n\n📂 <b>{esc(category_name or 'Boshqa')}</b>"

        status = "🟢" if course.is_active else "🔴"

        text += (
            f"\n\n{status} <b>{esc(course.name)}</b>\n"
            f"👨‍🎓 O'quvchilar: <b>{students}</b> | "
            f"👥 Guruhlar: {group_counts.get(course.id, 0)}\n"
            f"⏳ {course.duration_months} oy | "
            f"💰 {_money(course.monthly_price)}/oy"
        )

    text += (
        "\n\n━━━━━━━━━━━━━━\n"
        f"👨‍🎓 <b>Jami faol o'quvchilar: {total_students}</b>"
    )

    await answer_long(callback.message, text)
    await callback.answer()


# ---------------------------------------------------------------
# To'lovlar bo'yicha
# ---------------------------------------------------------------

@router.callback_query(F.data == "report_payments")
async def report_payments(callback: CallbackQuery, scope: AdminScope):
    async with async_session() as session:
        result = await session.execute(
            scope.limit(
                select(Payment, Student.full_name, CourseCategory.name)
                .join(Enrollment, Payment.enrollment_id == Enrollment.id)
                .join(Student, Enrollment.student_id == Student.id)
                .join(Course, Enrollment.course_id == Course.id)
                .outerjoin(
                    CourseCategory, Course.category_id == CourseCategory.id
                ),
                Course.category_id
            )
        )
        records = result.all()

    if not records:
        await callback.message.answer("Hozircha to'lovlar mavjud emas.")
        await callback.answer()
        return

    today = _today()
    now = datetime.now()

    paid_count = paid_sum = 0
    month_count = month_sum = 0
    waiting_count = waiting_sum = 0
    overdue_count = overdue_sum = 0
    cancelled_count = 0
    methods = defaultdict(int)
    categories = defaultdict(lambda: [0, 0, 0])  # to'langan, kutilayotgan, o'tgan
    debtors = defaultdict(int)

    for payment, student_name, category_name in records:
        category = categories[category_name or "Boshqa"]

        if payment.status == "paid":
            paid_count += 1
            paid_sum += payment.amount
            category[0] += payment.amount
            methods[payment.payment_method or "ko'rsatilmagan"] += payment.amount

            if (
                payment.paid_at
                and payment.paid_at.year == now.year
                and payment.paid_at.month == now.month
            ):
                month_count += 1
                month_sum += payment.amount

        elif payment.status == "unpaid":
            if payment.due_date and payment.due_date < today:
                overdue_count += 1
                overdue_sum += payment.amount
                category[2] += payment.amount
                debtors[student_name] += payment.amount
            else:
                waiting_count += 1
                waiting_sum += payment.amount
                category[1] += payment.amount

        elif payment.status == "cancelled":
            cancelled_count += 1

    text = (
        "💳 <b>TO'LOVLAR BO'YICHA HISOBOT</b>"
        f"{_title_for(scope)}\n\n"
        f"📅 <b>Shu oy ({now.strftime('%m.%Y')})</b>\n"
        f"✅ Qabul qilingan: {month_count} ta, <b>{_money(month_sum)}</b>\n\n"
        "✅ <b>JAMI TO'LANGAN</b>\n"
        f"{paid_count} ta, <b>{_money(paid_sum)}</b>\n\n"
        "⏳ <b>KUTILAYOTGAN</b> (muddati kelmagan)\n"
        f"{waiting_count} ta, <b>{_money(waiting_sum)}</b>\n\n"
        "⚠️ <b>MUDDATI O'TGAN (QARZ)</b>\n"
        f"{overdue_count} ta, <b>{_money(overdue_sum)}</b>"
    )

    if cancelled_count:
        text += f"\n\n⛔ Bekor qilingan oylar: {cancelled_count} ta"

    if methods:
        text += "\n\n💳 <b>To'lov usullari</b>"

        for method, amount in sorted(methods.items()):
            text += f"\n• {esc(method)}: {_money(amount)}"

    if len(categories) > 1 or scope.is_super:
        text += "\n\n📂 <b>Yo'nalishlar bo'yicha</b>"

        for name in sorted(categories):
            paid, waiting, overdue = categories[name]
            text += (
                f"\n\n<b>{esc(name)}</b>\n"
                f"✅ {_money(paid)}\n"
                f"⏳ {_money(waiting)}\n"
                f"⚠️ {_money(overdue)}"
            )

    if debtors:
        text += "\n\n🔝 <b>Eng katta qarzdorlar</b>"

        for name, amount in sorted(
            debtors.items(), key=lambda item: -item[1]
        )[:5]:
            text += f"\n• {esc(name)}: {_money(amount)}"

    await answer_long(callback.message, text)
    await callback.answer()


# ---------------------------------------------------------------
# Arizalar va testlar
# ---------------------------------------------------------------

@router.callback_query(F.data == "report_applications")
async def report_applications(callback: CallbackQuery, scope: AdminScope):
    since = datetime.now() - timedelta(days=30)

    async with async_session() as session:
        by_status = dict((await session.execute(
            scope.limit(
                select(Application.status, func.count(Application.id))
                .join(Course, Application.course_id == Course.id)
                .group_by(Application.status),
                Course.category_id
            )
        )).all())

        recent = (await session.execute(
            scope.limit(
                select(func.count(Application.id))
                .join(Course, Application.course_id == Course.id)
                .where(Application.created_at >= since),
                Course.category_id
            )
        )).scalar_one()

        per_category = (await session.execute(
            scope.limit(
                select(
                    CourseCategory.name,
                    Application.status,
                    func.count(Application.id)
                )
                .select_from(Application)
                .join(Course, Application.course_id == Course.id)
                .join(CourseCategory, Course.category_id == CourseCategory.id)
                .group_by(CourseCategory.name, Application.status),
                Course.category_id
            ).order_by(CourseCategory.name)
        )).all()

        attempts = (await session.execute(
            scope.limit(
                select(TestAttempt.passed, func.count(TestAttempt.id))
                .join(Course, TestAttempt.course_id == Course.id)
                .group_by(TestAttempt.passed),
                Course.category_id
            )
        )).all()

    total = sum(by_status.values())

    if total == 0 and not attempts:
        await callback.message.answer("Hozircha arizalar mavjud emas.")
        await callback.answer()
        return

    passed = sum(count for ok, count in attempts if ok)
    failed = sum(count for ok, count in attempts if not ok)
    attempts_total = passed + failed

    text = (
        "📥 <b>ARIZALAR VA TESTLAR</b>"
        f"{_title_for(scope)}\n\n"
        f"Jami arizalar: <b>{total}</b>\n"
        f"📅 Oxirgi 30 kunda: <b>{recent}</b>\n\n"
        f"⏳ Kutilayotgan: {by_status.get('pending', 0)}\n"
        f"🟢 Tasdiqlangan: {by_status.get('approved', 0)}\n"
        f"🔴 Rad etilgan: {by_status.get('rejected', 0)}\n"
        f"⚪ Bekor qilingan: {by_status.get('cancelled', 0)}"
    )

    if per_category:
        grouped = defaultdict(dict)

        for name, status, count in per_category:
            grouped[name][status] = count

        text += "\n\n📂 <b>Yo'nalishlar bo'yicha</b>"

        for name, counts in grouped.items():
            text += (
                f"\n• {esc(name)}: jami {sum(counts.values())} "
                f"(kutilmoqda {counts.get('pending', 0)}, "
                f"tasdiqlangan {counts.get('approved', 0)})"
            )

    if attempts_total:
        rate = round(passed * 100 / attempts_total)
        text += (
            "\n\n🧪 <b>Bilim testlari</b>\n"
            f"Urinishlar: {attempts_total}\n"
            f"✅ O'tgan: {passed} | ❌ O'tmagan: {failed}\n"
            f"O'tish ko'rsatkichi: <b>{rate}%</b>"
        )

    await callback.message.answer(text)
    await callback.answer()


# ---------------------------------------------------------------
# Excel hisobotlar
# ---------------------------------------------------------------

async def _send_excel(
    callback: CallbackQuery,
    builder,
    rows: list,
    filename_prefix: str,
    caption: str
):
    excel_data = await asyncio.to_thread(builder, rows)

    await callback.message.answer_document(
        document=BufferedInputFile(
            excel_data, filename=excel_filename(filename_prefix)
        ),
        caption=caption
    )


@router.callback_query(F.data == "excel_students")
async def export_students_excel(callback: CallbackQuery, scope: AdminScope):
    await callback.answer("Excel fayl tayyorlanmoqda...")

    async with async_session() as session:
        result = await session.execute(
            scope.limit(
                select(
                    Enrollment, Student, Course,
                    CourseCategory.name, StudyGroup.name
                )
                .join(Student, Enrollment.student_id == Student.id)
                .join(Course, Enrollment.course_id == Course.id)
                .outerjoin(
                    CourseCategory, Course.category_id == CourseCategory.id
                )
                .outerjoin(StudyGroup, Enrollment.group_id == StudyGroup.id),
                Course.category_id
            ).order_by(Student.full_name, Enrollment.id)
        )
        records = result.all()

        payment_rows = (await session.execute(
            scope.limit(
                select(
                    Payment.enrollment_id,
                    Payment.status,
                    Payment.amount,
                    Payment.due_date
                )
                .join(Enrollment, Payment.enrollment_id == Enrollment.id)
                .join(Course, Enrollment.course_id == Course.id),
                Course.category_id
            )
        )).all()

    today = _today()
    paid_months = defaultdict(int)
    overdue_debt = defaultdict(int)

    for enrollment_id, status, amount, due_date in payment_rows:
        if status == "paid":
            paid_months[enrollment_id] += 1
        elif status == "unpaid" and due_date and due_date < today:
            overdue_debt[enrollment_id] += amount

    rows = []

    for number, (enrollment, student, course, category, group) in enumerate(
        records, start=1
    ):
        rows.append([
            number,
            student.full_name,
            student.phone,
            category or "-",
            course.name,
            group or "Guruhga biriktirilmagan",
            enrollment.start_date or "-",
            ENROLLMENT_STATUS.get(enrollment.status, enrollment.status),
            f"{paid_months[enrollment.id]}/{course.duration_months}",
            overdue_debt[enrollment.id],
        ])

    await _send_excel(
        callback, create_students_excel, rows, "Oquvchilar",
        f"👨‍🎓 O'quvchilar hisoboti\nJami yozuvlar: {len(rows)} ta"
    )


@router.callback_query(F.data == "excel_payments")
async def export_payments_excel(callback: CallbackQuery, scope: AdminScope):
    await callback.answer("Excel fayl tayyorlanmoqda...")

    async with async_session() as session:
        result = await session.execute(
            scope.limit(
                select(Payment, Student, Course, CourseCategory.name)
                .join(Enrollment, Payment.enrollment_id == Enrollment.id)
                .join(Student, Enrollment.student_id == Student.id)
                .join(Course, Enrollment.course_id == Course.id)
                .outerjoin(
                    CourseCategory, Course.category_id == CourseCategory.id
                ),
                Course.category_id
            ).order_by(Student.full_name, Payment.id)
        )
        records = result.all()

    today = _today()
    rows = []

    for number, (payment, student, course, category) in enumerate(
        records, start=1
    ):
        status = PAYMENT_STATUS.get(payment.status, payment.status)

        if (
            payment.status == "unpaid"
            and payment.due_date
            and payment.due_date < today
        ):
            status = "Muddati o'tgan"

        rows.append([
            number,
            student.full_name,
            student.phone,
            category or "-",
            course.name,
            payment.payment_month,
            payment.amount,
            payment.due_date or "-",
            status,
            (
                payment.paid_at.strftime("%d.%m.%Y %H:%M")
                if payment.paid_at else "-"
            ),
            payment.payment_method or "-",
        ])

    await _send_excel(
        callback, create_payments_excel, rows, "Tolovlar",
        f"💳 To'lovlar hisoboti\nJami to'lov yozuvlari: {len(rows)} ta"
    )


@router.callback_query(F.data == "excel_debtors")
async def export_debtors_excel(callback: CallbackQuery, scope: AdminScope):
    await callback.answer("Excel fayl tayyorlanmoqda...")

    today = _today()

    async with async_session() as session:
        result = await session.execute(
            scope.limit(
                select(Payment, Student, Course, CourseCategory.name)
                .join(Enrollment, Payment.enrollment_id == Enrollment.id)
                .join(Student, Enrollment.student_id == Student.id)
                .join(Course, Enrollment.course_id == Course.id)
                .outerjoin(
                    CourseCategory, Course.category_id == CourseCategory.id
                )
                .where(
                    Payment.status == "unpaid",
                    Payment.due_date.is_not(None),
                    Payment.due_date < today
                ),
                Course.category_id
            ).order_by(Payment.due_date, Student.full_name)
        )
        records = result.all()

    if not records:
        await callback.message.answer("🎉 Qarzdorlar yo'q.")
        return

    rows = []

    for number, (payment, student, course, category) in enumerate(
        records, start=1
    ):
        late_days = (
            date.today() - date.fromisoformat(payment.due_date)
        ).days

        rows.append([
            number,
            student.full_name,
            student.phone,
            category or "-",
            course.name,
            payment.payment_month,
            payment.amount,
            payment.due_date,
            late_days,
        ])

    total = sum(row[6] for row in rows)

    await _send_excel(
        callback, create_debtors_excel, rows, "Qarzdorlar",
        f"⚠️ Qarzdorlar ro'yxati\nQarz yozuvlari: {len(rows)} ta\n"
        f"Jami qarz: {total:,} so'm"
    )


@router.callback_query(F.data == "excel_groups")
async def export_groups_excel(callback: CallbackQuery, scope: AdminScope):
    await callback.answer("Excel fayl tayyorlanmoqda...")

    async with async_session() as session:
        result = await session.execute(
            scope.limit(
                select(
                    StudyGroup,
                    Course,
                    CourseCategory.name,
                    Teacher.full_name,
                    func.count(Enrollment.id)
                )
                .join(Course, StudyGroup.course_id == Course.id)
                .outerjoin(
                    CourseCategory, Course.category_id == CourseCategory.id
                )
                .outerjoin(Teacher, StudyGroup.teacher_id == Teacher.id)
                .outerjoin(
                    Enrollment,
                    (Enrollment.group_id == StudyGroup.id)
                    & (Enrollment.status == "active")
                )
                .group_by(
                    StudyGroup.id, Course.id,
                    CourseCategory.name, Teacher.full_name
                ),
                Course.category_id
            ).order_by(StudyGroup.id)
        )
        records = result.all()

    rows = []

    for number, (group, course, category, teacher, count) in enumerate(
        records, start=1
    ):
        rows.append([
            number,
            group.name,
            category or "-",
            course.name,
            group.schedule or "-",
            teacher or "-",
            count,
            group.max_students or "cheklanmagan",
            "Faol" if group.is_active else "Nofaol",
        ])

    await _send_excel(
        callback, create_groups_excel, rows, "Guruhlar",
        f"👥 Guruhlar hisoboti\nJami guruhlar: {len(rows)} ta"
    )