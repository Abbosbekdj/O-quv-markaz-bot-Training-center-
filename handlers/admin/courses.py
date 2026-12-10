import logging

from aiogram import F, Router
from aiogram.fsm.context import FSMContext
from aiogram.types import (
    CallbackQuery,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    Message,
)
from sqlalchemy import func, or_, select

from config import TEST_TOTAL_QUESTIONS
from database.db import async_session
from database.models import (
    Course,
    CourseCategory,
    Enrollment,
    StudyGroup,
    TestQuestion,
)
from handlers.admin.common import (
    ADMIN_MENU_BUTTONS,
    clamp_page,
    pagination_row,
    total_pages,
)
from keyboards.admin_menu import courses_management_keyboard
from services.permissions import AdminFilter, AdminScope
from services.text import esc
from states.admin import AdminCourseEditStates, AdminCourseStates

logger = logging.getLogger(__name__)

router = Router()
router.message.filter(AdminFilter())
router.callback_query.filter(AdminFilter())

PAGE_SIZE = 5
MAX_DURATION = 60
MAX_PRICE = 100_000_000

TEXT_INPUT = (F.text, ~F.text.in_(ADMIN_MENU_BUTTONS))


# ---------------------------------------------------------------
# Yordamchilar
# ---------------------------------------------------------------

async def _load_course(session, course_id: int, scope: AdminScope):
    course = await session.get(Course, course_id)

    if course is None or not scope.allows(course.category_id):
        return None

    return course


async def _name_taken(
    session, category_id: int, name: str, exclude_id: int | None = None
) -> bool:
    result = await session.execute(
        select(Course).where(Course.category_id == category_id)
    )

    return any(
        course.name.casefold() == name.casefold() and course.id != exclude_id
        for course in result.scalars()
    )


def _parse_int(text: str | None, minimum: int, maximum: int):
    text = (text or "").strip().replace(" ", "")

    if text.isdigit() and minimum <= int(text) <= maximum:
        return int(text)

    return None


async def _test_question_count(session, category_id: int) -> int:
    result = await session.execute(
        select(func.count(TestQuestion.id)).where(
            TestQuestion.is_active == True,
            or_(
                TestQuestion.category_id == category_id,
                TestQuestion.category_id.is_(None)
            )
        )
    )
    return result.scalar_one()


async def _test_warning(session, course: Course) -> str:
    """Test talab qilinadigan kursda savollar yetarli bo'lmasa, ogohlantirish."""
    if not course.requires_test:
        return ""

    count = await _test_question_count(session, course.category_id)

    if count >= TEST_TOTAL_QUESTIONS:
        return ""

    return (
        f"\n\n⚠️ <b>Diqqat:</b> bu yo'nalishda test savollari yetarli emas "
        f"({count}/{TEST_TOTAL_QUESTIONS}). Savollar qo'shilmaguncha "
        "o'quvchilar bu kursga testdan o'ta olmaydi."
    )


# ---------------------------------------------------------------
# Menyu
# ---------------------------------------------------------------

@router.message(F.text == "📚 Kurslarni boshqarish")
async def open_courses_menu(
    message: Message,
    state: FSMContext,
    scope: AdminScope
):
    await state.clear()

    await message.answer(
        "📚 <b>KURSLARNI BOSHQARISH</b>\n\nKerakli amalni tanlang:",
        reply_markup=courses_management_keyboard(scope.is_super)
    )


# ---------------------------------------------------------------
# Kurs kartochkasi va ro'yxat
# ---------------------------------------------------------------

def _card_keyboard(course: Course):
    cid = course.id

    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="✏️ Nomi",
                    callback_data=f"course_edit_name:{cid}"
                ),
                InlineKeyboardButton(
                    text="📝 Tavsifi",
                    callback_data=f"course_edit_description:{cid}"
                ),
            ],
            [
                InlineKeyboardButton(
                    text="⏳ Davomiyligi",
                    callback_data=f"course_edit_duration:{cid}"
                ),
                InlineKeyboardButton(
                    text="💰 Narxi",
                    callback_data=f"course_edit_price:{cid}"
                ),
            ],
            [
                InlineKeyboardButton(
                    text=f"📊 Bosqich: {course.level} (almashtirish)",
                    callback_data=f"course_toggle_level:{cid}"
                )
            ],
            [
                InlineKeyboardButton(
                    text=(
                        "🧪 Test: ✅ kerak (almashtirish)"
                        if course.requires_test
                        else "🧪 Test: ❌ kerak emas (almashtirish)"
                    ),
                    callback_data=f"course_toggle_test:{cid}"
                )
            ],
            [
                InlineKeyboardButton(
                    text=(
                        "🔴 Nofaol qilish"
                        if course.is_active else "🟢 Faollashtirish"
                    ),
                    callback_data=f"course_toggle:{cid}"
                )
            ],
        ]
    )


async def _card_text(session, course: Course) -> str:
    category = await session.get(CourseCategory, course.category_id)

    students = (await session.execute(
        select(func.count(Enrollment.id)).where(
            Enrollment.course_id == course.id,
            Enrollment.status == "active"
        )
    )).scalar_one()

    groups = (await session.execute(
        select(func.count(StudyGroup.id)).where(
            StudyGroup.course_id == course.id,
            StudyGroup.is_active == True
        )
    )).scalar_one()

    total = course.duration_months * course.monthly_price

    return (
        f"📌 <b>{esc(course.name)}</b>\n\n"
        f"🆔 ID: <code>{course.id}</code>\n"
        f"📂 Yo'nalish: {esc(category.name if category else '—')}\n"
        f"📝 {esc(course.description or 'Tavsif mavjud emas')}\n\n"
        f"⏳ Davomiyligi: {course.duration_months} oy\n"
        f"💰 Oylik to'lov: {course.monthly_price:,} so'm\n"
        f"💵 Umumiy narx: {total:,} so'm\n"
        f"📊 Bosqich: {course.level}\n"
        f"🧪 Test: {'kerak' if course.requires_test else 'kerak emas'}\n"
        f"👥 Faol guruhlar: {groups} ta\n"
        f"👨‍🎓 Hozir o'qiyotganlar: {students} ta\n"
        f"📌 Holati: {'🟢 Faol' if course.is_active else '🔴 Nofaol'}"
    )


async def _send_course_card(message: Message, course_id: int, scope: AdminScope):
    async with async_session() as session:
        course = await _load_course(session, course_id, scope)

        if course is None:
            await message.answer("Kurs topilmadi.")
            return

        text = await _card_text(session, course)
        text += await _test_warning(session, course)

    await message.answer(text, reply_markup=_card_keyboard(course))


async def _send_courses_page(message: Message, scope: AdminScope, page: int):
    async with async_session() as session:
        count_query = scope.limit(
            select(func.count(Course.id)), Course.category_id
        )
        total = (await session.execute(count_query)).scalar_one()

        if total == 0:
            await message.answer("📭 Hozircha bazada kurslar mavjud emas.")
            return

        pages = total_pages(total, PAGE_SIZE)
        page = clamp_page(page, pages)

        result = await session.execute(
            scope.limit(
                select(Course)
                .outerjoin(
                    CourseCategory,
                    Course.category_id == CourseCategory.id
                ),
                Course.category_id
            ).order_by(
                CourseCategory.name, Course.level, Course.name
            ).limit(PAGE_SIZE).offset(page * PAGE_SIZE)
        )
        courses = result.scalars().all()

        cards = []

        for course in courses:
            cards.append((course, await _card_text(session, course)))

    await message.answer(f"📚 <b>KURSLAR: {total} ta</b>")

    for course, text in cards:
        await message.answer(text, reply_markup=_card_keyboard(course))

    nav = pagination_row("courses_page", page, pages)

    if nav:
        await message.answer(
            "Boshqa sahifalar:",
            reply_markup=InlineKeyboardMarkup(inline_keyboard=[nav])
        )


@router.callback_query(F.data == "course_list")
async def show_courses(callback: CallbackQuery, scope: AdminScope):
    await _send_courses_page(callback.message, scope, 0)
    await callback.answer()


@router.callback_query(F.data.startswith("courses_page:"))
async def change_courses_page(callback: CallbackQuery, scope: AdminScope):
    page = int(callback.data.split(":")[1])

    try:
        await callback.message.edit_reply_markup(reply_markup=None)
    except Exception:
        pass

    await _send_courses_page(callback.message, scope, page)
    await callback.answer()


# ---------------------------------------------------------------
# Yangi kurs yaratish
# ---------------------------------------------------------------

@router.callback_query(F.data == "course_create")
async def start_course_creation(
    callback: CallbackQuery,
    state: FSMContext,
    scope: AdminScope
):
    await state.clear()

    async with async_session() as session:
        result = await session.execute(
            scope.limit(
                select(CourseCategory)
                .where(CourseCategory.is_active == True),
                CourseCategory.id
            ).order_by(CourseCategory.name)
        )
        categories = result.scalars().all()

    if not categories:
        await callback.message.answer(
            "⚠️ Hozircha faol yo'nalishlar mavjud emas.\n\n"
            "Avval kurs yo'nalishini yaratish kerak."
        )
        await callback.answer()
        return

    await state.set_state(AdminCourseStates.course_category)

    await callback.message.answer(
        "➕ <b>YANGI KURS YARATISH</b>\n\n"
        "Avval yangi kurs qaysi yo'nalishga tegishli ekanini tanlang:",
        reply_markup=InlineKeyboardMarkup(
            inline_keyboard=[
                [InlineKeyboardButton(
                    text=f"📚 {category.name}",
                    callback_data=f"course_category_select:{category.id}"
                )]
                for category in categories
            ]
        )
    )
    await callback.answer()


@router.callback_query(
    AdminCourseStates.course_category,
    F.data.startswith("course_category_select:")
)
async def select_course_category(
    callback: CallbackQuery,
    state: FSMContext,
    scope: AdminScope
):
    category_id = int(callback.data.split(":")[1])

    async with async_session() as session:
        category = await session.get(CourseCategory, category_id)

    if (
        category is None
        or not category.is_active
        or not scope.allows(category.id)
    ):
        await callback.answer(
            "Bu yo'nalish topilmadi yoki faol emas!", show_alert=True
        )
        return

    await state.update_data(course_category_id=category_id)
    await state.set_state(AdminCourseStates.course_name)

    try:
        await callback.message.edit_reply_markup(reply_markup=None)
    except Exception:
        pass

    await callback.message.answer(
        f"✅ Tanlangan yo'nalish: <b>{esc(category.name)}</b>\n\n"
        "1️⃣ Yangi kurs nomini kiriting:\n\n"
        "Masalan: Python dasturlash"
    )
    await callback.answer()


@router.message(AdminCourseStates.course_name, *TEXT_INPUT)
async def process_course_name(message: Message, state: FSMContext):
    name = message.text.strip()

    if not name or len(name) > 150:
        await message.answer(
            "Kurs nomi bo'sh bo'lmasligi va 150 belgidan oshmasligi kerak."
        )
        return

    data = await state.get_data()

    async with async_session() as session:
        if await _name_taken(session, data["course_category_id"], name):
            await message.answer(
                "Bu yo'nalishda bunday nomli kurs allaqachon mavjud. "
                "Boshqa nom kiriting."
            )
            return

    await state.update_data(course_name=name)
    await state.set_state(AdminCourseStates.course_description)

    await message.answer("2️⃣ Kurs haqida qisqacha tavsif kiriting:")


@router.message(AdminCourseStates.course_description, *TEXT_INPUT)
async def process_course_description(message: Message, state: FSMContext):
    description = message.text.strip()

    if not description:
        await message.answer("Tavsif bo'sh bo'lmasligi kerak.")
        return

    if len(description) > 2000:
        await message.answer("Tavsif juda uzun (2000 belgigacha).")
        return

    await state.update_data(course_description=description)
    await state.set_state(AdminCourseStates.course_duration)

    await message.answer(
        "3️⃣ Kurs davomiyligini oy hisobida kiriting.\n\nMasalan: 3"
    )


@router.message(AdminCourseStates.course_duration, *TEXT_INPUT)
async def process_course_duration(message: Message, state: FSMContext):
    duration = _parse_int(message.text, 1, MAX_DURATION)

    if duration is None:
        await message.answer(
            f"Davomiylikni 1 dan {MAX_DURATION} gacha butun son bilan "
            "kiriting.\nMasalan: 3"
        )
        return

    await state.update_data(course_duration=duration)
    await state.set_state(AdminCourseStates.course_price)

    await message.answer(
        "4️⃣ Kursning bir oylik to'lov miqdorini so'mda kiriting.\n\n"
        "Masalan: 150000"
    )


@router.message(AdminCourseStates.course_price, *TEXT_INPUT)
async def process_course_price(message: Message, state: FSMContext):
    price = _parse_int(message.text, 0, MAX_PRICE)

    if price is None:
        await message.answer(
            "Narxni 0 dan 100 000 000 gacha butun son bilan kiriting.\n"
            "Masalan: 150000"
        )
        return

    await state.update_data(course_price=price)
    await state.set_state(AdminCourseStates.course_level)

    await message.answer(
        "5️⃣ Kurs bosqichini tanlang:",
        reply_markup=InlineKeyboardMarkup(
            inline_keyboard=[[
                InlineKeyboardButton(
                    text="1 — Birinchi bosqich",
                    callback_data="course_level_pick:1"
                ),
                InlineKeyboardButton(
                    text="2 — Ikkinchi bosqich",
                    callback_data="course_level_pick:2"
                ),
            ]]
        )
    )


@router.callback_query(
    AdminCourseStates.course_level,
    F.data.startswith("course_level_pick:")
)
async def process_course_level(callback: CallbackQuery, state: FSMContext):
    level = int(callback.data.split(":")[1])

    await state.update_data(course_level=level)
    await state.set_state(AdminCourseStates.course_requires_test)

    try:
        await callback.message.edit_reply_markup(reply_markup=None)
    except Exception:
        pass

    await callback.message.answer(
        "6️⃣ Bu kursga yozilish uchun <b>bilim testi</b> kerakmi?\n\n"
        "Test topshirishi shart bo'lgan o'quvchi testdan o'tmasa, "
        "ariza yubora olmaydi. Quyi bosqich kursini tugatganlar "
        "testsiz o'tadi.",
        reply_markup=InlineKeyboardMarkup(
            inline_keyboard=[[
                InlineKeyboardButton(
                    text="✅ Ha, test kerak",
                    callback_data="course_test_pick:1"
                ),
                InlineKeyboardButton(
                    text="❌ Yo'q",
                    callback_data="course_test_pick:0"
                ),
            ]]
        )
    )
    await callback.answer()


@router.callback_query(
    AdminCourseStates.course_requires_test,
    F.data.startswith("course_test_pick:")
)
async def process_course_requires_test(
    callback: CallbackQuery,
    state: FSMContext,
    scope: AdminScope
):
    requires_test = callback.data.split(":")[1] == "1"
    data = await state.get_data()

    required = (
        "course_category_id", "course_name", "course_description",
        "course_duration", "course_price", "course_level"
    )

    if any(key not in data for key in required):
        await state.clear()
        await callback.answer(
            "Ma'lumotlar topilmadi. Qaytadan boshlang.", show_alert=True
        )
        return

    async with async_session() as session:
        category = await session.get(CourseCategory, data["course_category_id"])

        if (
            category is None
            or not category.is_active
            or not scope.allows(category.id)
        ):
            await state.clear()
            await callback.answer("Yo'nalish topilmadi!", show_alert=True)
            return

        if await _name_taken(
            session, category.id, data["course_name"]
        ):
            await state.clear()
            await callback.answer(
                "Bu nomli kurs allaqachon mavjud!", show_alert=True
            )
            return

        course = Course(
            category_id=category.id,
            name=data["course_name"],
            description=data["course_description"],
            duration_months=data["course_duration"],
            monthly_price=data["course_price"],
            level=data["course_level"],
            requires_test=requires_test,
            is_active=True
        )
        session.add(course)
        await session.commit()
        course_id = course.id

    await state.clear()

    try:
        await callback.message.edit_reply_markup(reply_markup=None)
    except Exception:
        pass

    await callback.message.answer("🎉 <b>Yangi kurs yaratildi!</b>")
    await _send_course_card(callback.message, course_id, scope)
    await callback.answer()


# ---------------------------------------------------------------
# Tahrirlash: matn maydonlari
# ---------------------------------------------------------------

async def _start_edit(
    callback: CallbackQuery,
    state: FSMContext,
    scope: AdminScope,
    edit_state,
    prompt: str,
    note: str = ""
):
    course_id = int(callback.data.split(":")[1])

    async with async_session() as session:
        course = await _load_course(session, course_id, scope)

    if course is None:
        await callback.answer("Kurs topilmadi!", show_alert=True)
        return

    await state.clear()
    await state.update_data(edit_course_id=course_id)
    await state.set_state(edit_state)

    await callback.message.answer(prompt + note)
    await callback.answer()


PRICE_NOTE = (
    "\n\nℹ️ O'zgarish faqat <b>yangi</b> guruhga biriktiriladigan "
    "o'quvchilar uchun amal qiladi. Mavjud o'quvchilarning "
    "to'lovlari o'zgarmaydi."
)


@router.callback_query(F.data.startswith("course_edit_name:"))
async def course_edit_name_start(
    callback: CallbackQuery, state: FSMContext, scope: AdminScope
):
    await _start_edit(
        callback, state, scope, AdminCourseEditStates.waiting_for_name,
        "✏️ Kursning yangi nomini kiriting:"
    )


@router.message(AdminCourseEditStates.waiting_for_name, *TEXT_INPUT)
async def course_edit_name_save(
    message: Message, state: FSMContext, scope: AdminScope
):
    name = message.text.strip()

    if not name or len(name) > 150:
        await message.answer(
            "Kurs nomi bo'sh bo'lmasligi va 150 belgidan oshmasligi kerak."
        )
        return

    data = await state.get_data()
    course_id = data.get("edit_course_id")

    async with async_session() as session:
        course = await _load_course(session, course_id, scope)

        if course is None:
            await message.answer("Kurs topilmadi!")
            await state.clear()
            return

        if await _name_taken(
            session, course.category_id, name, exclude_id=course.id
        ):
            await message.answer(
                "Bu yo'nalishda bunday nomli kurs bor. Boshqa nom kiriting."
            )
            return

        course.name = name
        await session.commit()

    await state.clear()
    await message.answer("✅ Kurs nomi yangilandi.")
    await _send_course_card(message, course_id, scope)


@router.callback_query(F.data.startswith("course_edit_description:"))
async def course_edit_description_start(
    callback: CallbackQuery, state: FSMContext, scope: AdminScope
):
    await _start_edit(
        callback, state, scope,
        AdminCourseEditStates.waiting_for_description,
        "📝 Kursning yangi tavsifini kiriting:"
    )


@router.message(AdminCourseEditStates.waiting_for_description, *TEXT_INPUT)
async def course_edit_description_save(
    message: Message, state: FSMContext, scope: AdminScope
):
    description = message.text.strip()

    if not description or len(description) > 2000:
        await message.answer(
            "Tavsif bo'sh bo'lmasligi va 2000 belgidan oshmasligi kerak."
        )
        return

    data = await state.get_data()
    course_id = data.get("edit_course_id")

    async with async_session() as session:
        course = await _load_course(session, course_id, scope)

        if course is None:
            await message.answer("Kurs topilmadi!")
            await state.clear()
            return

        course.description = description
        await session.commit()

    await state.clear()
    await message.answer("✅ Tavsif yangilandi.")
    await _send_course_card(message, course_id, scope)


@router.callback_query(F.data.startswith("course_edit_duration:"))
async def course_edit_duration_start(
    callback: CallbackQuery, state: FSMContext, scope: AdminScope
):
    await _start_edit(
        callback, state, scope, AdminCourseEditStates.waiting_for_duration,
        "⏳ Yangi davomiylikni oy hisobida kiriting:", PRICE_NOTE
    )


@router.message(AdminCourseEditStates.waiting_for_duration, *TEXT_INPUT)
async def course_edit_duration_save(
    message: Message, state: FSMContext, scope: AdminScope
):
    duration = _parse_int(message.text, 1, MAX_DURATION)

    if duration is None:
        await message.answer(
            f"Davomiylikni 1 dan {MAX_DURATION} gacha butun son bilan kiriting."
        )
        return

    data = await state.get_data()
    course_id = data.get("edit_course_id")

    async with async_session() as session:
        course = await _load_course(session, course_id, scope)

        if course is None:
            await message.answer("Kurs topilmadi!")
            await state.clear()
            return

        course.duration_months = duration
        await session.commit()

    await state.clear()
    await message.answer("✅ Davomiylik yangilandi.")
    await _send_course_card(message, course_id, scope)


@router.callback_query(F.data.startswith("course_edit_price:"))
async def course_edit_price_start(
    callback: CallbackQuery, state: FSMContext, scope: AdminScope
):
    await _start_edit(
        callback, state, scope, AdminCourseEditStates.waiting_for_price,
        "💰 Yangi oylik to'lovni so'mda kiriting:", PRICE_NOTE
    )


@router.message(AdminCourseEditStates.waiting_for_price, *TEXT_INPUT)
async def course_edit_price_save(
    message: Message, state: FSMContext, scope: AdminScope
):
    price = _parse_int(message.text, 0, MAX_PRICE)

    if price is None:
        await message.answer(
            "Narxni 0 dan 100 000 000 gacha butun son bilan kiriting."
        )
        return

    data = await state.get_data()
    course_id = data.get("edit_course_id")

    async with async_session() as session:
        course = await _load_course(session, course_id, scope)

        if course is None:
            await message.answer("Kurs topilmadi!")
            await state.clear()
            return

        course.monthly_price = price
        await session.commit()

    await state.clear()
    await message.answer("✅ Narx yangilandi.")
    await _send_course_card(message, course_id, scope)


# ---------------------------------------------------------------
# Tahrirlash: bosqich, test, holat
# ---------------------------------------------------------------

@router.callback_query(F.data.startswith("course_toggle_level:"))
async def course_toggle_level(callback: CallbackQuery, scope: AdminScope):
    course_id = int(callback.data.split(":")[1])

    async with async_session() as session:
        course = await _load_course(session, course_id, scope)

        if course is None:
            await callback.answer("Kurs topilmadi!", show_alert=True)
            return

        course.level = 2 if course.level == 1 else 1
        await session.commit()

    try:
        await callback.message.edit_reply_markup(reply_markup=None)
    except Exception:
        pass

    await _send_course_card(callback.message, course_id, scope)
    await callback.answer("Bosqich o'zgartirildi!")


@router.callback_query(F.data.startswith("course_toggle_test:"))
async def course_toggle_test(callback: CallbackQuery, scope: AdminScope):
    course_id = int(callback.data.split(":")[1])

    async with async_session() as session:
        course = await _load_course(session, course_id, scope)

        if course is None:
            await callback.answer("Kurs topilmadi!", show_alert=True)
            return

        course.requires_test = not course.requires_test
        await session.commit()

    try:
        await callback.message.edit_reply_markup(reply_markup=None)
    except Exception:
        pass

    await _send_course_card(callback.message, course_id, scope)
    await callback.answer("Test sozlamasi o'zgartirildi!")


@router.callback_query(F.data.startswith("course_toggle:"))
async def course_toggle_start(callback: CallbackQuery, scope: AdminScope):
    course_id = int(callback.data.split(":")[1])

    async with async_session() as session:
        course = await _load_course(session, course_id, scope)

        if course is None:
            await callback.answer("Kurs topilmadi!", show_alert=True)
            return

        students = (await session.execute(
            select(func.count(Enrollment.id)).where(
                Enrollment.course_id == course_id,
                Enrollment.status == "active"
            )
        )).scalar_one()

    if course.is_active:
        text = (
            f"⚠️ <b>{esc(course.name)}</b> kursini nofaol qilmoqchimisiz?\n\n"
            f"👨‍🎓 Hozir o'qiyotganlar: {students} ta\n\n"
            "Kurs o'quvchilarga ko'rinmaydi va yangi arizalar "
            "qabul qilinmaydi. Hozir o'qiyotganlar o'qishda davom etadi."
        )
        yes = "✅ Ha, nofaol qilish"
    else:
        text = f"🟢 <b>{esc(course.name)}</b> kursini qayta faollashtirasizmi?"
        yes = "✅ Ha, faollashtirish"

    await callback.message.answer(
        text,
        reply_markup=InlineKeyboardMarkup(
            inline_keyboard=[
                [InlineKeyboardButton(
                    text=yes,
                    callback_data=f"course_toggle_ok:{course_id}"
                )],
                [InlineKeyboardButton(
                    text="❌ Bekor qilish",
                    callback_data="course_action_cancel"
                )],
            ]
        )
    )
    await callback.answer()


@router.callback_query(F.data.startswith("course_toggle_ok:"))
async def course_toggle_ok(callback: CallbackQuery, scope: AdminScope):
    course_id = int(callback.data.split(":")[1])

    async with async_session() as session:
        course = await _load_course(session, course_id, scope)

        if course is None:
            await callback.answer("Kurs topilmadi!", show_alert=True)
            return

        course.is_active = not course.is_active
        await session.commit()

    try:
        await callback.message.edit_reply_markup(reply_markup=None)
    except Exception:
        pass

    await _send_course_card(callback.message, course_id, scope)
    await callback.answer("Kurs holati o'zgartirildi!")


@router.callback_query(F.data == "course_action_cancel")
async def course_action_cancel(callback: CallbackQuery):
    try:
        await callback.message.edit_reply_markup(reply_markup=None)
    except Exception:
        pass

    await callback.message.answer("❌ Amal bekor qilindi.")
    await callback.answer()

# admin_legacy.py ni to'liq ochiramiz