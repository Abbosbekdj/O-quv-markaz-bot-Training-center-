import logging
from io import BytesIO

from aiogram import F, Router
from aiogram.fsm.context import FSMContext
from aiogram.types import (
    CallbackQuery,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    Message,
)
from sqlalchemy import func, select

from config import TEST_TOTAL_QUESTIONS
from database.db import async_session
from database.models import CourseCategory, Course, TestQuestion
from handlers.admin.common import (
    ADMIN_MENU_BUTTONS,
    clamp_page,
    pagination_row,
    short,
    total_pages,
)
from services.permissions import AdminFilter, AdminScope
from services.test_import import (
    FORMAT_HELP,
    MAX_OPTION_LENGTH,
    MAX_QUESTION_LENGTH,
    parse_questions,
    validate_question,
)
from services.text import esc
from states.admin import AdminTestStates

logger = logging.getLogger(__name__)

router = Router()
router.message.filter(AdminFilter())
router.callback_query.filter(AdminFilter())

PAGE_SIZE = 6
MAX_FILE_BYTES = 200 * 1024
TEXT_INPUT = (F.text, ~F.text.in_(ADMIN_MENU_BUTTONS))
LETTERS = ("A", "B", "C", "D")
OPTION_FIELDS = {
    "A": "option_a", "B": "option_b", "C": "option_c", "D": "option_d"
}


# ---------------------------------------------------------------
# Yordamchilar
# ---------------------------------------------------------------

def _can_use(scope: AdminScope, category_id: int | None) -> bool:
    """Umumiy savollar (category_id=None) faqat bosh administratorga."""
    if category_id is None:
        return scope.is_super

    return scope.allows(category_id)


async def _category_title(session, category_id: int | None) -> str:
    if category_id is None:
        return "Umumiy (barcha yo'nalishlar uchun)"

    category = await session.get(CourseCategory, category_id)
    return category.name if category else "—"


async def _norm_exists(
    session, category_id: int | None, question: str, exclude_id: int | None = None
) -> bool:
    condition = (
        TestQuestion.category_id.is_(None)
        if category_id is None
        else TestQuestion.category_id == category_id
    )
    result = await session.execute(select(TestQuestion).where(condition))

    return any(
        q.question.strip().casefold() == question.strip().casefold()
        and q.id != exclude_id
        for q in result.scalars()
    )


def _cid(value: str) -> int | None:
    """Callback ichidagi '0' umumiy savollarni bildiradi."""
    number = int(value)
    return number or None


def _cb(category_id: int | None) -> int:
    return category_id or 0


# ---------------------------------------------------------------
# Asosiy ekran: yo'nalishlar va savollar soni
# ---------------------------------------------------------------

async def _send_main(message: Message, scope: AdminScope):
    async with async_session() as session:
        result = await session.execute(
            scope.limit(
                select(CourseCategory)
                .where(CourseCategory.is_active == True),
                CourseCategory.id
            ).order_by(CourseCategory.name)
        )
        categories = result.scalars().all()

        rows_count = (await session.execute(
            select(TestQuestion.category_id, func.count(TestQuestion.id))
            .where(TestQuestion.is_active == True)
            .group_by(TestQuestion.category_id)
        )).all()
        counts = dict(rows_count)

        needs_test = set((await session.execute(
            select(Course.category_id).where(
                Course.is_active == True, Course.requires_test == True
            )
        )).scalars().all())

    general = counts.get(None, 0)

    text = (
        "🧪 <b>TEST SAVOLLARI</b>\n\n"
        f"Test uchun har safar <b>{TEST_TOTAL_QUESTIONS} ta</b> savol "
        "tasodifiy tanlanadi (yo'nalish savollari + umumiy savollar).\n"
    )
    rows = []

    for category in categories:
        own = counts.get(category.id, 0)
        total = own + general

        if total >= TEST_TOTAL_QUESTIONS:
            mark = "✅"
        elif category.id in needs_test:
            mark = "⚠️"
        else:
            mark = "▫️"

        text += f"\n{mark} <b>{esc(category.name)}</b>: {own} + {general} umumiy = {total}"

        if category.id in needs_test and total < TEST_TOTAL_QUESTIONS:
            text += f" (kerak: {TEST_TOTAL_QUESTIONS})"

        rows.append([InlineKeyboardButton(
            text=short(f"{mark} {category.name} ({own})"),
            callback_data=f"tq_cat:{category.id}"
        )])

    if scope.is_super:
        rows.append([InlineKeyboardButton(
            text=f"🌐 Umumiy savollar ({general})",
            callback_data="tq_cat:0"
        )])

    text += (
        "\n\n⚠️ — test talab qilinadigan kursi bor, lekin savollar yetarli emas."
    )

    await message.answer(
        text, reply_markup=InlineKeyboardMarkup(inline_keyboard=rows)
    )


@router.callback_query(F.data == "tq_menu")
async def open_menu(
    callback: CallbackQuery, state: FSMContext, scope: AdminScope
):
    await state.clear()
    await _send_main(callback.message, scope)
    await callback.answer()


@router.callback_query(F.data.startswith("tq_cat:"))
async def open_category(
    callback: CallbackQuery, state: FSMContext, scope: AdminScope
):
    category_id = _cid(callback.data.split(":")[1])

    if not _can_use(scope, category_id):
        await callback.answer("Bu bo'lim sizga mavjud emas.", show_alert=True)
        return

    await state.clear()

    async with async_session() as session:
        title = await _category_title(session, category_id)
        active = (await session.execute(
            select(func.count(TestQuestion.id)).where(
                TestQuestion.is_active == True,
                TestQuestion.category_id.is_(None)
                if category_id is None
                else TestQuestion.category_id == category_id
            )
        )).scalar_one()
        inactive = (await session.execute(
            select(func.count(TestQuestion.id)).where(
                TestQuestion.is_active == False,
                TestQuestion.category_id.is_(None)
                if category_id is None
                else TestQuestion.category_id == category_id
            )
        )).scalar_one()

    cid = _cb(category_id)

    await callback.message.answer(
        f"🧪 <b>{esc(title)}</b>\n\n"
        f"🟢 Faol savollar: <b>{active}</b>\n"
        f"🔴 Nofaol savollar: {inactive}",
        reply_markup=InlineKeyboardMarkup(
            inline_keyboard=[
                [InlineKeyboardButton(
                    text="📋 Savollar ro'yxati",
                    callback_data=f"tq_list:{cid}:0"
                )],
                [InlineKeyboardButton(
                    text="➕ Savol qo'shish",
                    callback_data=f"tq_add:{cid}"
                )],
                [InlineKeyboardButton(
                    text="📥 Ko'p savolni birdan qo'shish",
                    callback_data=f"tq_bulk:{cid}"
                )],
            ]
        )
    )
    await callback.answer()


# ---------------------------------------------------------------
# Bitta savol qo'shish
# ---------------------------------------------------------------

@router.callback_query(F.data.startswith("tq_add:"))
async def start_add(
    callback: CallbackQuery, state: FSMContext, scope: AdminScope
):
    category_id = _cid(callback.data.split(":")[1])

    if not _can_use(scope, category_id):
        await callback.answer("Bu bo'lim sizga mavjud emas.", show_alert=True)
        return

    await state.clear()
    await state.update_data(tq_category=_cb(category_id))
    await state.set_state(AdminTestStates.question)

    await callback.message.answer(
        "➕ <b>Yangi test savoli</b>\n\n"
        "1️⃣ Savol matnini kiriting:"
    )
    await callback.answer()


@router.message(AdminTestStates.question, *TEXT_INPUT)
async def add_question_text(message: Message, state: FSMContext):
    text = message.text.strip()

    if not text or len(text) > MAX_QUESTION_LENGTH:
        await message.answer(
            f"Savol matni bo'sh bo'lmasligi va {MAX_QUESTION_LENGTH} "
            "belgidan oshmasligi kerak."
        )
        return

    data = await state.get_data()
    category_id = _cid(str(data["tq_category"]))

    async with async_session() as session:
        if await _norm_exists(session, category_id, text):
            await message.answer(
                "Bunday savol bu bo'limda allaqachon mavjud. "
                "Boshqa savol kiriting."
            )
            return

    await state.update_data(tq_question=text, tq_options={})
    await state.set_state(AdminTestStates.option_a)

    await message.answer("2️⃣ <b>A</b> variantini kiriting:")


async def _add_option(
    message: Message,
    state: FSMContext,
    letter: str,
    next_state,
    next_prompt: str
):
    value = message.text.strip()

    if not value or len(value) > MAX_OPTION_LENGTH:
        await message.answer(
            f"Variant bo'sh bo'lmasligi va {MAX_OPTION_LENGTH} belgidan "
            "oshmasligi kerak."
        )
        return

    data = await state.get_data()
    options = dict(data.get("tq_options", {}))

    if value.casefold() in {v.casefold() for v in options.values()}:
        await message.answer(
            "Bu variant oldin kiritilgan. Variantlar bir-biridan "
            "farq qilishi kerak."
        )
        return

    options[letter] = value
    await state.update_data(tq_options=options)

    if next_state is not None:
        await state.set_state(next_state)
        await message.answer(next_prompt)
        return

    await state.set_state(AdminTestStates.correct)

    await message.answer(
        "✅ Qaysi variant <b>to'g'ri javob</b>?\n\n"
        + "\n".join(f"{l}) {esc(options[l])}" for l in LETTERS),
        reply_markup=InlineKeyboardMarkup(
            inline_keyboard=[[
                InlineKeyboardButton(
                    text=letter, callback_data=f"tq_correct_new:{letter}"
                )
                for letter in LETTERS
            ]]
        )
    )


@router.message(AdminTestStates.option_a, *TEXT_INPUT)
async def add_option_a(message: Message, state: FSMContext):
    await _add_option(
        message, state, "A", AdminTestStates.option_b,
        "3️⃣ <b>B</b> variantini kiriting:"
    )


@router.message(AdminTestStates.option_b, *TEXT_INPUT)
async def add_option_b(message: Message, state: FSMContext):
    await _add_option(
        message, state, "B", AdminTestStates.option_c,
        "4️⃣ <b>C</b> variantini kiriting:"
    )


@router.message(AdminTestStates.option_c, *TEXT_INPUT)
async def add_option_c(message: Message, state: FSMContext):
    await _add_option(
        message, state, "C", AdminTestStates.option_d,
        "5️⃣ <b>D</b> variantini kiriting:"
    )


@router.message(AdminTestStates.option_d, *TEXT_INPUT)
async def add_option_d(message: Message, state: FSMContext):
    await _add_option(message, state, "D", None, "")


@router.callback_query(
    AdminTestStates.correct, F.data.startswith("tq_correct_new:")
)
async def save_new_question(
    callback: CallbackQuery, state: FSMContext, scope: AdminScope
):
    correct = callback.data.split(":")[1]
    data = await state.get_data()
    category_id = _cid(str(data.get("tq_category", 0)))
    options = data.get("tq_options", {})
    question = data.get("tq_question", "")

    problem = validate_question(question, options, correct)

    if problem or not _can_use(scope, category_id):
        await state.clear()
        await callback.answer(
            f"Saqlab bo'lmadi: {problem or 'ruxsat yo‘q'}", show_alert=True
        )
        return

    async with async_session() as session:
        if await _norm_exists(session, category_id, question):
            await state.clear()
            await callback.answer(
                "Bunday savol allaqachon mavjud.", show_alert=True
            )
            return

        item = TestQuestion(
            category_id=category_id,
            question=question,
            option_a=options["A"],
            option_b=options["B"],
            option_c=options["C"],
            option_d=options["D"],
            correct_option=correct,
            is_active=True
        )
        session.add(item)
        await session.commit()
        question_id = item.id

    await state.clear()

    try:
        await callback.message.edit_reply_markup(reply_markup=None)
    except Exception:
        pass

    await callback.message.answer("🎉 <b>Savol saqlandi!</b>")
    await _send_question_card(callback.message, question_id, scope)
    await callback.answer()


# ---------------------------------------------------------------
# Ko'p savolni birdan qo'shish
# ---------------------------------------------------------------

@router.callback_query(F.data.startswith("tq_bulk:"))
async def start_bulk(
    callback: CallbackQuery, state: FSMContext, scope: AdminScope
):
    category_id = _cid(callback.data.split(":")[1])

    if not _can_use(scope, category_id):
        await callback.answer("Bu bo'lim sizga mavjud emas.", show_alert=True)
        return

    await state.clear()
    await state.update_data(tq_category=_cb(category_id))
    await state.set_state(AdminTestStates.bulk_text)

    await callback.message.answer(
        "📥 <b>Ko'p savolni birdan qo'shish</b>\n\n"
        "Savollarni quyidagi shaklda <b>bitta xabarda</b> yuboring yoki "
        "<b>.txt fayl</b> (UTF-8) qilib yuklang. Savollar orasida "
        "<b>bo'sh qator</b> bo'lsin:\n\n"
        f"<pre>{esc(FORMAT_HELP)}</pre>\n"
        "Variantlar A, B, C, D harflari bilan, oxirida «Javob: harf» "
        "yoziladi. Birinchi bo'lib qaysi savollar to'g'ri tushunilgani "
        "ko'rsatiladi, saqlashni siz tasdiqlaysiz."
    )
    await callback.answer()


async def _handle_bulk_content(
    message: Message, state: FSMContext, content: str
):
    questions, errors = parse_questions(content)

    if not questions:
        text = "❌ Birorta ham to'g'ri savol topilmadi."

        if errors:
            text += "\n\n" + "\n".join(f"• {esc(e)}" for e in errors[:8])

        text += "\n\nFormatni tekshirib, qaytadan yuboring."
        await message.answer(text)
        return

    await state.update_data(tq_bulk=questions)
    await state.set_state(AdminTestStates.bulk_confirm)

    text = f"✅ To'g'ri tushunilgan savollar: <b>{len(questions)} ta</b>"

    if errors:
        text += f"\n⚠️ Xatoli (o'tkazib yuboriladi): <b>{len(errors)} ta</b>\n"
        text += "\n".join(f"• {esc(e)}" for e in errors[:8])

        if len(errors) > 8:
            text += f"\n… va yana {len(errors) - 8} ta"

    text += "\n\n<b>Birinchi savol:</b>\n"
    first = questions[0]
    text += f"{esc(first['question'])}\n" + "\n".join(
        f"{'✅' if l == first['correct'] else '▫️'} {l}) {esc(first['options'][l])}"
        for l in LETTERS
    )

    await message.answer(
        text,
        reply_markup=InlineKeyboardMarkup(
            inline_keyboard=[
                [InlineKeyboardButton(
                    text=f"✅ {len(questions)} ta savolni saqlash",
                    callback_data="tq_bulk_save"
                )],
                [InlineKeyboardButton(
                    text="❌ Bekor qilish", callback_data="tq_bulk_cancel"
                )],
            ]
        )
    )


@router.message(AdminTestStates.bulk_text, *TEXT_INPUT)
async def receive_bulk_text(message: Message, state: FSMContext):
    await _handle_bulk_content(message, state, message.text)


@router.message(AdminTestStates.bulk_text, F.document)
async def receive_bulk_file(message: Message, state: FSMContext):
    document = message.document

    if document.file_size and document.file_size > MAX_FILE_BYTES:
        await message.answer("Fayl juda katta (200 KB gacha bo'lishi kerak).")
        return

    buffer = BytesIO()
    await message.bot.download(document, destination=buffer)

    try:
        content = buffer.getvalue().decode("utf-8-sig")
    except UnicodeDecodeError:
        await message.answer(
            "Faylni o'qib bo'lmadi. Uni oddiy matn (.txt) va "
            "UTF-8 kodlashda saqlang."
        )
        return

    await _handle_bulk_content(message, state, content)


@router.callback_query(
    AdminTestStates.bulk_confirm, F.data == "tq_bulk_cancel"
)
async def cancel_bulk(callback: CallbackQuery, state: FSMContext):
    await state.clear()

    try:
        await callback.message.edit_reply_markup(reply_markup=None)
    except Exception:
        pass

    await callback.message.answer("❌ Qo'shish bekor qilindi.")
    await callback.answer()


@router.callback_query(
    AdminTestStates.bulk_confirm, F.data == "tq_bulk_save"
)
async def save_bulk(
    callback: CallbackQuery, state: FSMContext, scope: AdminScope
):
    data = await state.get_data()
    category_id = _cid(str(data.get("tq_category", 0)))
    questions = data.get("tq_bulk") or []

    await state.clear()

    if not questions or not _can_use(scope, category_id):
        await callback.answer("Ma'lumot topilmadi.", show_alert=True)
        return

    added = skipped = 0

    async with async_session() as session:
        result = await session.execute(
            select(TestQuestion).where(
                TestQuestion.category_id.is_(None)
                if category_id is None
                else TestQuestion.category_id == category_id
            )
        )
        existing = {q.question.strip().casefold() for q in result.scalars()}

        for item in questions:
            key = item["question"].strip().casefold()

            if key in existing:
                skipped += 1
                continue

            existing.add(key)
            session.add(
                TestQuestion(
                    category_id=category_id,
                    question=item["question"],
                    option_a=item["options"]["A"],
                    option_b=item["options"]["B"],
                    option_c=item["options"]["C"],
                    option_d=item["options"]["D"],
                    correct_option=item["correct"],
                    is_active=True
                )
            )
            added += 1

        await session.commit()

    try:
        await callback.message.edit_reply_markup(reply_markup=None)
    except Exception:
        pass

    text = f"🎉 Qo'shildi: <b>{added} ta</b> savol."

    if skipped:
        text += f"\nTakroriy bo'lgani uchun o'tkazib yuborildi: {skipped} ta."

    await callback.message.answer(text)
    await _send_main(callback.message, scope)
    await callback.answer()


# ---------------------------------------------------------------
# Savollar ro'yxati
# ---------------------------------------------------------------

async def _send_list(
    message: Message, scope: AdminScope, category_id: int | None, page: int
):
    condition = (
        TestQuestion.category_id.is_(None)
        if category_id is None
        else TestQuestion.category_id == category_id
    )

    async with async_session() as session:
        total = (await session.execute(
            select(func.count(TestQuestion.id)).where(condition)
        )).scalar_one()

        title = await _category_title(session, category_id)

        if total == 0:
            await message.answer(
                f"🧪 <b>{esc(title)}</b>\n\nHozircha savollar yo'q."
            )
            return

        pages = total_pages(total, PAGE_SIZE)
        page = clamp_page(page, pages)

        result = await session.execute(
            select(TestQuestion).where(condition)
            .order_by(TestQuestion.id.desc())
            .limit(PAGE_SIZE).offset(page * PAGE_SIZE)
        )
        items = result.scalars().all()

    rows = [
        [InlineKeyboardButton(
            text=short(
                f"{'🟢' if q.is_active else '🔴'} #{q.id} {q.question}"
            ),
            callback_data=f"tq_card:{q.id}"
        )]
        for q in items
    ]

    nav = pagination_row(f"tq_page:{_cb(category_id)}", page, pages)

    if nav:
        rows.append(nav)

    await message.answer(
        f"🧪 <b>{esc(title)}</b>\nSavollar: <b>{total} ta</b>\n\n"
        "Ko'rish yoki tahrirlash uchun savolni tanlang:",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=rows)
    )


@router.callback_query(F.data.startswith("tq_list:"))
async def show_list(callback: CallbackQuery, scope: AdminScope):
    _, category, page = callback.data.split(":")
    category_id = _cid(category)

    if not _can_use(scope, category_id):
        await callback.answer("Bu bo'lim sizga mavjud emas.", show_alert=True)
        return

    await _send_list(callback.message, scope, category_id, int(page))
    await callback.answer()


@router.callback_query(F.data.startswith("tq_page:"))
async def change_page(callback: CallbackQuery, scope: AdminScope):
    _, category, page = callback.data.split(":")
    category_id = _cid(category)

    if not _can_use(scope, category_id):
        await callback.answer("Bu bo'lim sizga mavjud emas.", show_alert=True)
        return

    try:
        await callback.message.delete()
    except Exception:
        pass

    await _send_list(callback.message, scope, category_id, int(page))
    await callback.answer()


# ---------------------------------------------------------------
# Savol kartochkasi va tahrirlash
# ---------------------------------------------------------------

async def _load_question(session, question_id: int, scope: AdminScope):
    item = await session.get(TestQuestion, question_id)

    if item is None or not _can_use(scope, item.category_id):
        return None

    return item


def _options_of(item: TestQuestion) -> dict:
    return {
        "A": item.option_a, "B": item.option_b,
        "C": item.option_c, "D": item.option_d
    }


async def _send_question_card(
    message: Message, question_id: int, scope: AdminScope
):
    async with async_session() as session:
        item = await _load_question(session, question_id, scope)

        if item is None:
            await message.answer("Savol topilmadi.")
            return

        title = await _category_title(session, item.category_id)

    options = _options_of(item)
    qid = item.id

    text = (
        f"🧪 <b>Savol #{qid}</b>\n"
        f"📂 {esc(title)}\n\n"
        f"❓ {esc(item.question)}\n\n"
        + "\n".join(
            f"{'✅' if letter == item.correct_option else '▫️'} "
            f"{letter}) {esc(options[letter])}"
            for letter in LETTERS
        )
        + f"\n\n📌 Holati: {'🟢 Faol' if item.is_active else '🔴 Nofaol'}"
    )

    rows = [
        [InlineKeyboardButton(
            text="✏️ Savol matni", callback_data=f"tq_edit_q:{qid}"
        )],
        [
            InlineKeyboardButton(
                text=f"✏️ {letter}", callback_data=f"tq_edit_opt:{qid}:{letter}"
            )
            for letter in LETTERS
        ],
        [
            InlineKeyboardButton(
                text=(f"✅ {letter}" if letter == item.correct_option
                      else f"{letter}"),
                callback_data=f"tq_set_correct:{qid}:{letter}"
            )
            for letter in LETTERS
        ],
        [InlineKeyboardButton(
            text=(
                "🔴 Nofaol qilish" if item.is_active else "🟢 Faollashtirish"
            ),
            callback_data=f"tq_toggle:{qid}"
        )],
        [InlineKeyboardButton(
            text="🗑 O'chirish", callback_data=f"tq_delete:{qid}"
        )],
        [InlineKeyboardButton(
            text="◀️ Ro'yxatga qaytish",
            callback_data=f"tq_list:{_cb(item.category_id)}:0"
        )],
    ]

    await message.answer(
        text + "\n\n<i>Pastdagi A B C D qatori — to'g'ri javobni belgilash.</i>",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=rows)
    )


@router.callback_query(F.data.startswith("tq_card:"))
async def open_card(callback: CallbackQuery, scope: AdminScope):
    await _send_question_card(
        callback.message, int(callback.data.split(":")[1]), scope
    )
    await callback.answer()


@router.callback_query(F.data.startswith("tq_edit_q:"))
async def edit_question_start(
    callback: CallbackQuery, state: FSMContext, scope: AdminScope
):
    question_id = int(callback.data.split(":")[1])

    async with async_session() as session:
        item = await _load_question(session, question_id, scope)

    if item is None:
        await callback.answer("Savol topilmadi!", show_alert=True)
        return

    await state.clear()
    await state.update_data(tq_edit_id=question_id)
    await state.set_state(AdminTestStates.edit_question)

    await callback.message.answer("✏️ Savolning yangi matnini kiriting:")
    await callback.answer()


@router.message(AdminTestStates.edit_question, *TEXT_INPUT)
async def edit_question_save(
    message: Message, state: FSMContext, scope: AdminScope
):
    text = message.text.strip()

    if not text or len(text) > MAX_QUESTION_LENGTH:
        await message.answer(
            f"Savol matni bo'sh bo'lmasligi va {MAX_QUESTION_LENGTH} "
            "belgidan oshmasligi kerak."
        )
        return

    data = await state.get_data()
    question_id = data.get("tq_edit_id")

    async with async_session() as session:
        item = await _load_question(session, question_id, scope)

        if item is None:
            await state.clear()
            await message.answer("Savol topilmadi!")
            return

        if await _norm_exists(session, item.category_id, text, item.id):
            await message.answer(
                "Bunday savol allaqachon mavjud. Boshqa matn kiriting."
            )
            return

        item.question = text
        await session.commit()

    await state.clear()
    await message.answer("✅ Savol matni yangilandi.")
    await _send_question_card(message, question_id, scope)


@router.callback_query(F.data.startswith("tq_edit_opt:"))
async def edit_option_start(
    callback: CallbackQuery, state: FSMContext, scope: AdminScope
):
    _, question_id, letter = callback.data.split(":")
    question_id = int(question_id)

    if letter not in LETTERS:
        await callback.answer("Noto'g'ri variant!", show_alert=True)
        return

    async with async_session() as session:
        item = await _load_question(session, question_id, scope)

    if item is None:
        await callback.answer("Savol topilmadi!", show_alert=True)
        return

    await state.clear()
    await state.update_data(tq_edit_id=question_id, tq_edit_letter=letter)
    await state.set_state(AdminTestStates.edit_option)

    await callback.message.answer(
        f"✏️ <b>{letter}</b> variantining yangi matnini kiriting:"
    )
    await callback.answer()


@router.message(AdminTestStates.edit_option, *TEXT_INPUT)
async def edit_option_save(
    message: Message, state: FSMContext, scope: AdminScope
):
    value = message.text.strip()

    if not value or len(value) > MAX_OPTION_LENGTH:
        await message.answer(
            f"Variant bo'sh bo'lmasligi va {MAX_OPTION_LENGTH} belgidan "
            "oshmasligi kerak."
        )
        return

    data = await state.get_data()
    question_id = data.get("tq_edit_id")
    letter = data.get("tq_edit_letter")

    async with async_session() as session:
        item = await _load_question(session, question_id, scope)

        if item is None or letter not in LETTERS:
            await state.clear()
            await message.answer("Savol topilmadi!")
            return

        others = {
            l: v.casefold() for l, v in _options_of(item).items() if l != letter
        }

        if value.casefold() in others.values():
            await message.answer(
                "Bunday variant allaqachon bor. Boshqa matn kiriting."
            )
            return

        setattr(item, OPTION_FIELDS[letter], value)
        await session.commit()

    await state.clear()
    await message.answer(f"✅ {letter} varianti yangilandi.")
    await _send_question_card(message, question_id, scope)


@router.callback_query(F.data.startswith("tq_set_correct:"))
async def set_correct(callback: CallbackQuery, scope: AdminScope):
    _, question_id, letter = callback.data.split(":")
    question_id = int(question_id)

    if letter not in LETTERS:
        await callback.answer("Noto'g'ri variant!", show_alert=True)
        return

    async with async_session() as session:
        item = await _load_question(session, question_id, scope)

        if item is None:
            await callback.answer("Savol topilmadi!", show_alert=True)
            return

        if item.correct_option == letter:
            await callback.answer("Bu variant allaqachon to'g'ri javob.")
            return

        item.correct_option = letter
        await session.commit()

    try:
        await callback.message.delete()
    except Exception:
        pass

    await _send_question_card(callback.message, question_id, scope)
    await callback.answer(f"To'g'ri javob: {letter}")


@router.callback_query(F.data.startswith("tq_toggle:"))
async def toggle_question(callback: CallbackQuery, scope: AdminScope):
    question_id = int(callback.data.split(":")[1])

    async with async_session() as session:
        item = await _load_question(session, question_id, scope)

        if item is None:
            await callback.answer("Savol topilmadi!", show_alert=True)
            return

        item.is_active = not item.is_active
        await session.commit()

    try:
        await callback.message.delete()
    except Exception:
        pass

    await _send_question_card(callback.message, question_id, scope)
    await callback.answer("Holat o'zgartirildi!")


@router.callback_query(F.data.startswith("tq_delete:"))
async def delete_start(callback: CallbackQuery, scope: AdminScope):
    question_id = int(callback.data.split(":")[1])

    async with async_session() as session:
        item = await _load_question(session, question_id, scope)

    if item is None:
        await callback.answer("Savol topilmadi!", show_alert=True)
        return

    await callback.message.answer(
        f"🗑 <b>Savol #{item.id}</b> butunlay o'chirilsinmi?\n\n"
        f"❓ {esc(short(item.question, 150))}\n\n"
        "Bu amalni qaytarib bo'lmaydi. Vaqtincha chetlatish uchun "
        "«Nofaol qilish» dan foydalaning.",
        reply_markup=InlineKeyboardMarkup(
            inline_keyboard=[
                [InlineKeyboardButton(
                    text="✅ Ha, o'chirish",
                    callback_data=f"tq_delete_ok:{question_id}"
                )],
                [InlineKeyboardButton(
                    text="❌ Bekor qilish", callback_data="tq_action_cancel"
                )],
            ]
        )
    )
    await callback.answer()


@router.callback_query(F.data.startswith("tq_delete_ok:"))
async def delete_confirm(callback: CallbackQuery, scope: AdminScope):
    question_id = int(callback.data.split(":")[1])

    async with async_session() as session:
        item = await _load_question(session, question_id, scope)

        if item is None:
            await callback.answer("Savol topilmadi!", show_alert=True)
            return

        category_id = item.category_id
        await session.delete(item)
        await session.commit()

    try:
        await callback.message.edit_text("🗑 Savol o'chirildi.")
    except Exception:
        await callback.message.answer("🗑 Savol o'chirildi.")

    await _send_list(callback.message, scope, category_id, 0)
    await callback.answer()


@router.callback_query(F.data == "tq_action_cancel")
async def cancel_action(callback: CallbackQuery):
    try:
        await callback.message.edit_text("❌ Amal bekor qilindi.")
    except Exception:
        await callback.message.answer("❌ Amal bekor qilindi.")

    await callback.answer()