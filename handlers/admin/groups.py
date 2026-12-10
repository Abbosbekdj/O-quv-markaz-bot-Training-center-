import logging

from aiogram import F, Router
from aiogram.fsm.context import FSMContext
from aiogram.types import (
    CallbackQuery,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    Message,
)
from sqlalchemy import and_, func, select

from database.db import async_session
from database.models import (
    Course,
    CourseCategory,
    Enrollment,
    Student,
    StudyGroup,
    Teacher,
)
from handlers.admin.common import (
    ADMIN_MENU_BUTTONS,
    clamp_page,
    pagination_row,
    short,
    total_pages,
)
from keyboards.admin_menu import groups_management_keyboard
from services.enrollments import group_member_count
from services.permissions import AdminFilter, AdminScope
from services.text import answer_long, esc
from states.admin import AdminGroupEditStates, AdminGroupStates

logger = logging.getLogger(__name__)

router = Router()
router.message.filter(AdminFilter())
router.callback_query.filter(AdminFilter())

PAGE_SIZE = 5
MAX_CAPACITY = 500

# Holat kutayotgan matn handlerlari menyu tugmalarini kiritma deb olmasin
TEXT_INPUT = (F.text, ~F.text.in_(ADMIN_MENU_BUTTONS))


# ---------------------------------------------------------------
# Yordamchilar
# ---------------------------------------------------------------

async def _load_group(session, group_id: int, scope: AdminScope):
    """Guruh va kursini qaytaradi. Topilmasa yoki ruxsat bo'lmasa None."""
    result = await session.execute(
        select(StudyGroup, Course)
        .join(Course, StudyGroup.course_id == Course.id)
        .where(StudyGroup.id == group_id)
    )
    record = result.first()

    if record is None or not scope.allows(record[1].category_id):
        return None

    return record


async def _active_teachers(session):
    result = await session.execute(
        select(Teacher)
        .where(Teacher.is_active == True)
        .order_by(Teacher.full_name)
    )
    return result.scalars().all()


def _teachers_keyboard(teachers, prefix: str, extra: str = ""):
    rows = [
        [
            InlineKeyboardButton(
                text=short(teacher.full_name),
                callback_data=f"{prefix}:{extra}{teacher.id}"
            )
        ]
        for teacher in teachers
    ]
    rows.append([
        InlineKeyboardButton(
            text="Biriktirmaslik",
            callback_data=f"{prefix}:{extra}0"
        )
    ])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def _parse_capacity(text: str):
    """
    '-' -> (True, None): cheklanmagan.
    1..MAX_CAPACITY -> (True, son). Noto'g'ri bo'lsa (False, None).
    """
    text = text.strip()

    if text == "-":
        return True, None

    if text.isdigit() and 1 <= int(text) <= MAX_CAPACITY:
        return True, int(text)

    return False, None


CAPACITY_PROMPT = (
    "👥 Guruhda maksimal nechta o'quvchi bo'lishi mumkin?\n\n"
    f"1 dan {MAX_CAPACITY} gacha son kiriting yoki cheklovsiz uchun "
    "<code>-</code> yuboring."
)


# ---------------------------------------------------------------
# Guruhlar menyusi
# ---------------------------------------------------------------

@router.message(F.text == "👥 Guruhlar")
async def open_groups_menu(message: Message, state: FSMContext):
    await state.clear()

    await message.answer(
        "👥 <b>Guruhlarni boshqarish</b>\n\n"
        "Kerakli amalni tanlang:",
        reply_markup=groups_management_keyboard()
    )


# ---------------------------------------------------------------
# Yangi guruh yaratish
# ---------------------------------------------------------------

@router.callback_query(F.data == "group_create")
async def start_group_creation(callback: CallbackQuery, state: FSMContext):
    await state.clear()
    await state.set_state(AdminGroupStates.group_name)

    await callback.message.answer(
        "➕ <b>Yangi guruh yaratish</b>\n\n"
        "Guruh nomini kiriting.\n\n"
        "Masalan: <code>Python-01</code>"
    )
    await callback.answer()


@router.message(AdminGroupStates.group_name, *TEXT_INPUT)
async def process_group_name(
    message: Message,
    state: FSMContext,
    scope: AdminScope
):
    group_name = message.text.strip()

    if not group_name:
        await message.answer("Iltimos, guruh nomini matn ko'rinishida kiriting.")
        return

    if len(group_name) > 100:
        await message.answer("Guruh nomi 100 ta belgidan oshmasligi kerak.")
        return

    async with async_session() as session:
        result = await session.execute(
            select(StudyGroup.id).where(
                func.lower(StudyGroup.name) == group_name.lower()
            ).limit(1)
        )

        if result.scalar_one_or_none() is not None:
            await message.answer(
                "Bunday nomli guruh allaqachon mavjud. "
                "Boshqa nom kiriting."
            )
            return

        query = scope.limit(
            select(Course, CourseCategory.name)
            .join(CourseCategory, Course.category_id == CourseCategory.id)
            .where(
                Course.is_active == True,
                CourseCategory.is_active == True
            ),
            Course.category_id
        ).order_by(CourseCategory.name, Course.level, Course.name)

        courses = (await session.execute(query)).all()

    if not courses:
        await message.answer("Hozircha faol kurslar mavjud emas.")
        await state.clear()
        return

    await state.update_data(group_name=group_name)
    await state.set_state(AdminGroupStates.group_course)

    keyboard = InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text=short(f"{category_name} — {course.name}"),
                    callback_data=f"group_course:{course.id}"
                )
            ]
            for course, category_name in courses
        ]
    )

    await message.answer(
        f"✅ Guruh nomi: <b>{esc(group_name)}</b>\n\n"
        "📚 Guruh uchun kursni tanlang:",
        reply_markup=keyboard
    )


@router.callback_query(
    AdminGroupStates.group_course,
    F.data.startswith("group_course:")
)
async def process_group_course(
    callback: CallbackQuery,
    state: FSMContext,
    scope: AdminScope
):
    course_id = int(callback.data.split(":")[1])

    async with async_session() as session:
        course = await session.get(Course, course_id)

    if (
        course is None
        or not course.is_active
        or not scope.allows(course.category_id)
    ):
        await callback.answer(
            "Kurs topilmadi yoki faol emas!",
            show_alert=True
        )
        return

    await state.update_data(course_id=course.id, course_name=course.name)
    await state.set_state(AdminGroupStates.group_schedule)

    try:
        await callback.message.edit_reply_markup(reply_markup=None)
    except Exception:
        pass

    await callback.message.answer(
        f"✅ Tanlangan kurs: <b>{esc(course.name)}</b>\n\n"
        "🗓 Endi guruhning dars jadvalini kiriting.\n\n"
        "Masalan:\n"
        "<code>Dushanba, Chorshanba, Juma — 14:00–16:00</code>"
    )
    await callback.answer()


@router.message(AdminGroupStates.group_schedule, *TEXT_INPUT)
async def process_group_schedule(message: Message, state: FSMContext):
    schedule = message.text.strip()

    if not schedule:
        await message.answer("Iltimos, dars jadvalini matn ko'rinishida kiriting.")
        return

    if len(schedule) > 200:
        await message.answer(
            "Dars jadvali 200 ta belgidan oshmasligi kerak. "
            "Qisqaroq shaklda qayta kiriting."
        )
        return

    await state.update_data(group_schedule=schedule)
    await state.set_state(AdminGroupStates.group_capacity)

    await message.answer(CAPACITY_PROMPT)


@router.message(AdminGroupStates.group_capacity, *TEXT_INPUT)
async def process_group_capacity(message: Message, state: FSMContext):
    valid, capacity = _parse_capacity(message.text)

    if not valid:
        await message.answer(
            f"Iltimos, 1 dan {MAX_CAPACITY} gacha butun son yoki "
            "cheklovsiz uchun <code>-</code> kiriting."
        )
        return

    await state.update_data(group_capacity=capacity)

    async with async_session() as session:
        teachers = await _active_teachers(session)

    # O'qituvchilar hali kiritilmagan bo'lsa, shu bosqich o'tkazib yuboriladi
    if not teachers:
        await _create_group(message, state, teacher_id=None)
        return

    await state.set_state(AdminGroupStates.group_teacher)

    await message.answer(
        "👨‍🏫 Guruh o'qituvchisini tanlang:",
        reply_markup=_teachers_keyboard(teachers, "group_new_teacher")
    )


@router.callback_query(
    AdminGroupStates.group_teacher,
    F.data.startswith("group_new_teacher:")
)
async def process_group_teacher(callback: CallbackQuery, state: FSMContext):
    teacher_id = int(callback.data.split(":")[1]) or None

    try:
        await callback.message.edit_reply_markup(reply_markup=None)
    except Exception:
        pass

    await _create_group(callback.message, state, teacher_id)
    await callback.answer()


async def _create_group(message: Message, state: FSMContext, teacher_id):
    data = await state.get_data()

    required = ("group_name", "course_id", "group_schedule")

    if any(key not in data for key in required):
        await message.answer(
            "Guruh ma'lumotlari topilmadi. "
            "Iltimos, jarayonni qaytadan boshlang."
        )
        await state.clear()
        return

    async with async_session() as session:
        course = await session.get(Course, data["course_id"])

        if course is None or not course.is_active:
            await message.answer(
                "Tanlangan kurs topilmadi yoki faol emas. "
                "Jarayonni qaytadan boshlang."
            )
            await state.clear()
            return

        teacher_name = None

        if teacher_id is not None:
            teacher = await session.get(Teacher, teacher_id)

            if teacher is None or not teacher.is_active:
                await message.answer("O'qituvchi topilmadi. Qaytadan boshlang.")
                await state.clear()
                return

            teacher_name = teacher.full_name

        group = StudyGroup(
            name=data["group_name"],
            course_id=course.id,
            schedule=data["group_schedule"],
            is_active=True,
            max_students=data.get("group_capacity"),
            teacher_id=teacher_id
        )
        session.add(group)
        await session.commit()

        group_id = group.id
        course_name = course.name

    await state.clear()

    capacity = data.get("group_capacity")

    await message.answer(
        "🎉 <b>Yangi guruh muvaffaqiyatli yaratildi!</b>\n\n"
        f"🆔 Guruh ID: <code>{group_id}</code>\n"
        f"👥 Guruh nomi: <b>{esc(data['group_name'])}</b>\n"
        f"📚 Kurs: <b>{esc(course_name)}</b>\n"
        f"🗓 Dars jadvali: <b>{esc(data['group_schedule'])}</b>\n"
        f"👨‍🎓 Sig'im: <b>{capacity if capacity else 'cheklanmagan'}</b>\n"
        f"👨‍🏫 O'qituvchi: <b>{esc(teacher_name or 'biriktirilmagan')}</b>"
    )


# ---------------------------------------------------------------
# Guruhlar ro'yxati (sahifalab)
# ---------------------------------------------------------------

def _group_card_keyboard(group: StudyGroup):
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="👨‍🎓 O'quvchilar ro'yxati",
                    callback_data=f"group_students:{group.id}"
                )
            ],
            [
                InlineKeyboardButton(
                    text="✏️ Guruhni tahrirlash",
                    callback_data=f"group_edit:{group.id}"
                )
            ],
            [
                InlineKeyboardButton(
                    text=(
                        "🔴 Guruhni yopish"
                        if group.is_active
                        else "🟢 Guruhni faollashtirish"
                    ),
                    callback_data=f"group_toggle:{group.id}"
                )
            ]
        ]
    )


async def _send_groups_page(message: Message, scope: AdminScope, page: int):
    async with async_session() as session:
        count_query = scope.limit(
            select(func.count(StudyGroup.id))
            .join(Course, Course.id == StudyGroup.course_id),
            Course.category_id
        )
        total = (await session.execute(count_query)).scalar_one()

        if total == 0:
            await message.answer("📋 Hozircha birorta ham guruh yaratilmagan.")
            return

        pages = total_pages(total, PAGE_SIZE)
        page = clamp_page(page, pages)

        query = scope.limit(
            select(
                StudyGroup,
                Course,
                Teacher.full_name,
                func.count(Enrollment.id)
            )
            .join(Course, Course.id == StudyGroup.course_id)
            .outerjoin(Teacher, Teacher.id == StudyGroup.teacher_id)
            .outerjoin(
                Enrollment,
                and_(
                    Enrollment.group_id == StudyGroup.id,
                    Enrollment.status == "active"
                )
            ),
            Course.category_id
        ).group_by(StudyGroup.id, Course.id, Teacher.id) \
         .order_by(StudyGroup.is_active.desc(), StudyGroup.id.desc()) \
         .limit(PAGE_SIZE).offset(page * PAGE_SIZE)

        records = (await session.execute(query)).all()

    await message.answer(
        f"👥 <b>GURUHLAR RO'YXATI: {total} ta</b>"
    )

    for group, course, teacher_name, member_count in records:
        status = "🟢 Faol" if group.is_active else "🔴 Nofaol"

        if group.max_students:
            members = f"{member_count} / {group.max_students}"
        else:
            members = f"{member_count} (cheklanmagan)"

        await message.answer(
            f"👥 <b>{esc(group.name)}</b>\n\n"
            f"🆔 Guruh ID: {group.id}\n"
            f"📚 Kurs: {esc(course.name)}\n"
            f"🗓 Jadval: {esc(group.schedule or 'Kiritilmagan')}\n"
            f"👨‍🏫 O'qituvchi: {esc(teacher_name or 'biriktirilmagan')}\n"
            f"👨‍🎓 O'quvchilar: <b>{members}</b>\n"
            f"📌 Holati: {status}",
            reply_markup=_group_card_keyboard(group)
        )

    nav = pagination_row("groups_page", page, pages)

    if nav:
        await message.answer(
            "Boshqa sahifalar:",
            reply_markup=InlineKeyboardMarkup(inline_keyboard=[nav])
        )


@router.callback_query(F.data == "group_list")
async def show_groups(callback: CallbackQuery, scope: AdminScope):
    await _send_groups_page(callback.message, scope, 0)
    await callback.answer()


@router.callback_query(F.data.startswith("groups_page:"))
async def change_groups_page(callback: CallbackQuery, scope: AdminScope):
    page = int(callback.data.split(":")[1])

    try:
        await callback.message.edit_reply_markup(reply_markup=None)
    except Exception:
        pass

    await _send_groups_page(callback.message, scope, page)
    await callback.answer()


# ---------------------------------------------------------------
# Guruh o'quvchilari
# ---------------------------------------------------------------

@router.callback_query(F.data.startswith("group_students:"))
async def show_group_students(callback: CallbackQuery, scope: AdminScope):
    group_id = int(callback.data.split(":")[1])

    async with async_session() as session:
        record = await _load_group(session, group_id, scope)

        if record is None:
            await callback.answer("Guruh topilmadi!", show_alert=True)
            return

        group, course = record

        result = await session.execute(
            select(Student)
            .join(Enrollment, Enrollment.student_id == Student.id)
            .where(
                Enrollment.group_id == group_id,
                Enrollment.status == "active"
            )
            .order_by(Student.full_name)
        )
        students = result.scalars().all()

        group_name = group.name
        group_schedule = group.schedule
        group_active = group.is_active
        capacity = group.max_students
        course_name = course.name

    if not students:
        await callback.message.answer(
            f"👥 Guruh: <b>{esc(group_name)}</b>\n\n"
            "Hozircha ushbu guruhda faol o'quvchilar mavjud emas."
        )
        await callback.answer()
        return

    count_text = f"{len(students)}" + (f" / {capacity}" if capacity else "")

    text = (
        f"👥 <b>{esc(group_name)}</b>\n"
        f"📚 Kurs: {esc(course_name)}\n"
        f"🗓 Jadval: {esc(group_schedule or 'Kiritilmagan')}\n"
        f"📌 Holati: {'Faol' if group_active else 'Nofaol'}\n"
        f"👨‍🎓 O'quvchilar: {count_text} ta\n\n"
        "━━━━━━━━━━━━━━━━━━"
    )

    for number, student in enumerate(students, start=1):
        text += (
            f"\n\n<b>{number}. {esc(student.full_name)}</b>\n"
            f"📱 Telefon: {esc(student.phone)}\n"
            f"🆔 O'quvchi ID: {student.id}"
        )

    await answer_long(callback.message, text)
    await callback.answer()


# ---------------------------------------------------------------
# Guruhni tahrirlash
# ---------------------------------------------------------------

@router.callback_query(F.data.startswith("group_edit:"))
async def group_edit_menu(callback: CallbackQuery, scope: AdminScope):
    group_id = int(callback.data.split(":")[1])

    async with async_session() as session:
        record = await _load_group(session, group_id, scope)

        if record is None:
            await callback.answer("Guruh topilmadi!", show_alert=True)
            return

        group, _ = record

        teacher_name = None

        if group.teacher_id:
            teacher = await session.get(Teacher, group.teacher_id)
            teacher_name = teacher.full_name if teacher else None

        group_name = group.name
        group_schedule = group.schedule
        capacity = group.max_students

    keyboard = InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(
                text="✏️ Guruh nomini o'zgartirish",
                callback_data=f"group_edit_name:{group_id}"
            )],
            [InlineKeyboardButton(
                text="🗓 Dars jadvalini o'zgartirish",
                callback_data=f"group_edit_schedule:{group_id}"
            )],
            [InlineKeyboardButton(
                text="👨‍🎓 Sig'imni o'zgartirish",
                callback_data=f"group_edit_capacity:{group_id}"
            )],
            [InlineKeyboardButton(
                text="👨‍🏫 O'qituvchini o'zgartirish",
                callback_data=f"group_edit_teacher:{group_id}"
            )],
        ]
    )

    await callback.message.answer(
        "✏️ <b>GURUHNI TAHRIRLASH</b>\n\n"
        f"👥 Guruh: {esc(group_name)}\n"
        f"🗓 Jadval: {esc(group_schedule or 'Kiritilmagan')}\n"
        f"👨‍🎓 Sig'im: {capacity if capacity else 'cheklanmagan'}\n"
        f"👨‍🏫 O'qituvchi: {esc(teacher_name or 'biriktirilmagan')}\n\n"
        "Qaysi ma'lumotni o'zgartirmoqchisiz?",
        reply_markup=keyboard
    )
    await callback.answer()


async def _start_group_edit(
    callback: CallbackQuery,
    state: FSMContext,
    scope: AdminScope,
    edit_state,
    prompt: str
):
    group_id = int(callback.data.split(":")[1])

    async with async_session() as session:
        record = await _load_group(session, group_id, scope)

    if record is None:
        await callback.answer("Guruh topilmadi!", show_alert=True)
        return

    await state.clear()
    await state.update_data(group_id=group_id)
    await state.set_state(edit_state)

    await callback.message.answer(prompt)
    await callback.answer()


@router.callback_query(F.data.startswith("group_edit_name:"))
async def group_edit_name_start(
    callback: CallbackQuery,
    state: FSMContext,
    scope: AdminScope
):
    await _start_group_edit(
        callback, state, scope,
        AdminGroupEditStates.waiting_for_name,
        "✏️ Guruhning yangi nomini kiriting:"
    )


@router.message(AdminGroupEditStates.waiting_for_name, *TEXT_INPUT)
async def group_edit_name_save(
    message: Message,
    state: FSMContext,
    scope: AdminScope
):
    new_name = message.text.strip()

    if not new_name:
        await message.answer("Guruh nomini matn ko'rinishida kiriting.")
        return

    if len(new_name) > 100:
        await message.answer("Guruh nomi 100 ta belgidan oshmasligi kerak.")
        return

    data = await state.get_data()

    async with async_session() as session:
        record = await _load_group(session, data.get("group_id"), scope)

        if record is None:
            await message.answer("Guruh topilmadi!")
            await state.clear()
            return

        group, _ = record

        result = await session.execute(
            select(StudyGroup.id).where(
                func.lower(StudyGroup.name) == new_name.lower(),
                StudyGroup.id != group.id
            ).limit(1)
        )

        if result.scalar_one_or_none() is not None:
            await message.answer(
                "Bunday nomli guruh allaqachon mavjud. Boshqa nom kiriting."
            )
            return

        group.name = new_name
        await session.commit()

    await state.clear()
    await message.answer(
        "✅ Guruh nomi muvaffaqiyatli o'zgartirildi!\n\n"
        f"👥 Yangi nom: <b>{esc(new_name)}</b>"
    )


@router.callback_query(F.data.startswith("group_edit_schedule:"))
async def group_edit_schedule_start(
    callback: CallbackQuery,
    state: FSMContext,
    scope: AdminScope
):
    await _start_group_edit(
        callback, state, scope,
        AdminGroupEditStates.waiting_for_schedule,
        "🗓 Yangi dars jadvalini kiriting.\n\n"
        "Masalan:\n"
        "<code>Dushanba, Chorshanba, Juma — 14:00–16:00</code>"
    )


@router.message(AdminGroupEditStates.waiting_for_schedule, *TEXT_INPUT)
async def group_edit_schedule_save(
    message: Message,
    state: FSMContext,
    scope: AdminScope
):
    new_schedule = message.text.strip()

    if not new_schedule:
        await message.answer("Dars jadvalini matn ko'rinishida kiriting.")
        return

    if len(new_schedule) > 200:
        await message.answer("Dars jadvali 200 ta belgidan oshmasligi kerak.")
        return

    data = await state.get_data()

    async with async_session() as session:
        record = await _load_group(session, data.get("group_id"), scope)

        if record is None:
            await message.answer("Guruh topilmadi!")
            await state.clear()
            return

        group, _ = record
        group.schedule = new_schedule
        await session.commit()

    await state.clear()
    await message.answer(
        "✅ Dars jadvali muvaffaqiyatli yangilandi!\n\n"
        f"🗓 Yangi jadval: <b>{esc(new_schedule)}</b>"
    )


@router.callback_query(F.data.startswith("group_edit_capacity:"))
async def group_edit_capacity_start(
    callback: CallbackQuery,
    state: FSMContext,
    scope: AdminScope
):
    await _start_group_edit(
        callback, state, scope,
        AdminGroupEditStates.waiting_for_capacity,
        CAPACITY_PROMPT
    )


@router.message(AdminGroupEditStates.waiting_for_capacity, *TEXT_INPUT)
async def group_edit_capacity_save(
    message: Message,
    state: FSMContext,
    scope: AdminScope
):
    valid, capacity = _parse_capacity(message.text)

    if not valid:
        await message.answer(
            f"Iltimos, 1 dan {MAX_CAPACITY} gacha butun son yoki "
            "cheklovsiz uchun <code>-</code> kiriting."
        )
        return

    data = await state.get_data()

    async with async_session() as session:
        record = await _load_group(session, data.get("group_id"), scope)

        if record is None:
            await message.answer("Guruh topilmadi!")
            await state.clear()
            return

        group, _ = record
        members = await group_member_count(session, group.id)

        if capacity is not None and capacity < members:
            await message.answer(
                f"Guruhda hozir {members} ta o'quvchi bor. "
                f"Sig'im {members} dan kam bo'lishi mumkin emas."
            )
            return

        group.max_students = capacity
        await session.commit()

    await state.clear()
    await message.answer(
        "✅ Guruh sig'imi yangilandi!\n\n"
        f"👨‍🎓 Yangi sig'im: <b>{capacity if capacity else 'cheklanmagan'}</b>"
    )


@router.callback_query(F.data.startswith("group_edit_teacher:"))
async def group_edit_teacher_start(callback: CallbackQuery, scope: AdminScope):
    group_id = int(callback.data.split(":")[1])

    async with async_session() as session:
        record = await _load_group(session, group_id, scope)

        if record is None:
            await callback.answer("Guruh topilmadi!", show_alert=True)
            return

        teachers = await _active_teachers(session)

    if not teachers:
        await callback.message.answer(
            "Hozircha faol o'qituvchilar yo'q. Avval «👥 Guruhlar» → "
            "«👨‍🏫 O'qituvchilar» bo'limida o'qituvchi qo'shing."
        )
        await callback.answer()
        return

    await callback.message.answer(
        "👨‍🏫 Guruh uchun o'qituvchini tanlang:",
        reply_markup=_teachers_keyboard(
            teachers, "group_set_teacher", extra=f"{group_id}:"
        )
    )
    await callback.answer()


@router.callback_query(F.data.startswith("group_set_teacher:"))
async def group_set_teacher(callback: CallbackQuery, scope: AdminScope):
    try:
        _, group_id, teacher_id = callback.data.split(":")
        group_id = int(group_id)
        teacher_id = int(teacher_id) or None
    except ValueError:
        await callback.answer("Noto'g'ri ma'lumot!", show_alert=True)
        return

    async with async_session() as session:
        record = await _load_group(session, group_id, scope)

        if record is None:
            await callback.answer("Guruh topilmadi!", show_alert=True)
            return

        group, _ = record
        teacher_name = None

        if teacher_id is not None:
            teacher = await session.get(Teacher, teacher_id)

            if teacher is None or not teacher.is_active:
                await callback.answer(
                    "O'qituvchi topilmadi!", show_alert=True
                )
                return

            teacher_name = teacher.full_name

        group.teacher_id = teacher_id
        group_name = group.name
        await session.commit()

    try:
        await callback.message.edit_reply_markup(reply_markup=None)
    except Exception:
        pass

    await callback.message.answer(
        f"✅ <b>{esc(group_name)}</b> guruhi o'qituvchisi: "
        f"<b>{esc(teacher_name or 'biriktirilmagan')}</b>"
    )
    await callback.answer("O'qituvchi yangilandi!")


# ---------------------------------------------------------------
# Guruh holatini o'zgartirish
# ---------------------------------------------------------------

@router.callback_query(F.data.startswith("group_toggle:"))
async def group_toggle_start(callback: CallbackQuery, scope: AdminScope):
    group_id = int(callback.data.split(":")[1])

    async with async_session() as session:
        record = await _load_group(session, group_id, scope)

        if record is None:
            await callback.answer("Guruh topilmadi!", show_alert=True)
            return

        group, _ = record
        group_name = group.name
        closing = group.is_active
        members = await group_member_count(session, group_id)

    action = "yopishni" if closing else "faollashtirishni"

    text = (
        "⚠️ <b>GURUH HOLATINI O'ZGARTIRISH</b>\n\n"
        f"👥 Guruh: <b>{esc(group_name)}</b>\n\n"
        f"Ushbu guruhni {action} tasdiqlaysizmi?\n\n"
    )

    if closing and members:
        text += (
            f"⚠️ Guruhda hozir <b>{members} ta</b> faol o'quvchi bor. "
            "Ular guruhda qoladi, lekin yangi o'quvchi biriktirib "
            "bo'lmaydi.\n"
        )

    text += "Eslatma: o'quvchilar va to'lovlar tarixi saqlanadi."

    await callback.message.answer(
        text,
        reply_markup=InlineKeyboardMarkup(
            inline_keyboard=[
                [InlineKeyboardButton(
                    text="✅ Tasdiqlash",
                    callback_data=f"group_toggle_confirm:{group_id}"
                )],
                [InlineKeyboardButton(
                    text="❌ Bekor qilish",
                    callback_data="group_toggle_cancel"
                )],
            ]
        )
    )
    await callback.answer()


@router.callback_query(F.data.startswith("group_toggle_confirm:"))
async def group_toggle_confirm(callback: CallbackQuery, scope: AdminScope):
    group_id = int(callback.data.split(":")[1])

    async with async_session() as session:
        record = await _load_group(session, group_id, scope)

        if record is None:
            await callback.answer("Guruh topilmadi!", show_alert=True)
            return

        group, _ = record
        group.is_active = not group.is_active
        new_status = group.is_active
        group_name = group.name
        await session.commit()

    try:
        await callback.message.edit_reply_markup(reply_markup=None)
    except Exception:
        pass

    result_text = (
        "🟢 Guruh qayta faollashtirildi!"
        if new_status
        else "🔴 Guruh muvaffaqiyatli yopildi!"
    )

    await callback.message.answer(
        f"{result_text}\n\n"
        f"👥 Guruh: <b>{esc(group_name)}</b>\n\n"
        "📌 O'quvchilar va to'lovlar tarixi saqlab qolindi."
    )
    await callback.answer("Guruh holati yangilandi!")


@router.callback_query(F.data == "group_toggle_cancel")
async def group_toggle_cancel(callback: CallbackQuery):
    try:
        await callback.message.edit_reply_markup(reply_markup=None)
    except Exception:
        pass

    await callback.message.answer(
        "❌ Guruh holatini o'zgartirish bekor qilindi."
    )
    await callback.answer()