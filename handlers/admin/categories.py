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

from config import ADMIN_IDS
from database.db import async_session
from database.models import (
    CategoryManager,
    Course,
    CourseCategory,
    Enrollment,
)
from handlers.admin.common import ADMIN_MENU_BUTTONS, short
from keyboards.admin_menu import categories_management_keyboard
from services.messaging import safe_send
from services.permissions import SuperAdminFilter
from services.text import esc
from states.admin import (
    AdminCategoryEditStates,
    AdminCategoryStates,
    AdminManagerStates,
)

logger = logging.getLogger(__name__)

# Yo'nalishlar va menejerlar faqat bosh administrator uchun
router = Router()
router.message.filter(SuperAdminFilter())
router.callback_query.filter(SuperAdminFilter())

TEXT_INPUT = (F.text, ~F.text.in_(ADMIN_MENU_BUTTONS))


async def _name_taken(session, name: str, exclude_id: int | None = None):
    """Nom band emasligini tekshiradi (katta-kichik harfga qaramasdan)."""
    result = await session.execute(select(CourseCategory))

    return any(
        category.name.casefold() == name.casefold()
        and category.id != exclude_id
        for category in result.scalars()
    )


# ---------------------------------------------------------------
# Menyu va ro'yxat
# ---------------------------------------------------------------

@router.callback_query(F.data == "manage_categories")
async def manage_categories(callback: CallbackQuery):
    await callback.message.answer(
        "📚 <b>YO'NALISHLARNI BOSHQARISH</b>\n\nKerakli amalni tanlang:",
        reply_markup=categories_management_keyboard()
    )
    await callback.answer()


def _card_keyboard(category: CourseCategory):
    cid = category.id
    level_text = (
        "💻 Kompyuter darajasi: ✅ so'raladi"
        if category.ask_computer_level
        else "💻 Kompyuter darajasi: ❌ so'ralmaydi"
    )

    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="✏️ Nomi",
                    callback_data=f"category_edit_name:{cid}"
                ),
                InlineKeyboardButton(
                    text="📝 Tavsifi",
                    callback_data=f"category_edit_description:{cid}"
                ),
            ],
            [InlineKeyboardButton(
                text=level_text,
                callback_data=f"category_toggle_level:{cid}"
            )],
            [InlineKeyboardButton(
                text="👤 Menejerlar",
                callback_data=f"category_managers:{cid}"
            )],
            [InlineKeyboardButton(
                text=(
                    "🔴 Nofaol qilish"
                    if category.is_active else "🟢 Faollashtirish"
                ),
                callback_data=f"category_toggle:{cid}"
            )],
        ]
    )


async def _send_category_card(message: Message, category_id: int):
    async with async_session() as session:
        category = await session.get(CourseCategory, category_id)

        if category is None:
            await message.answer("Yo'nalish topilmadi.")
            return

        courses = (await session.execute(
            select(func.count(Course.id)).where(
                Course.category_id == category_id,
                Course.is_active == True
            )
        )).scalar_one()

        managers = (await session.execute(
            select(func.count(CategoryManager.id)).where(
                CategoryManager.category_id == category_id
            )
        )).scalar_one()

    status = "🟢 Faol" if category.is_active else "🔴 Nofaol"

    await message.answer(
        f"📂 <b>{esc(category.name)}</b>\n\n"
        f"🆔 ID: {category.id}\n"
        f"📝 Tavsif: {esc(category.description or 'Mavjud emas')}\n"
        f"📚 Faol kurslar: {courses} ta\n"
        f"👤 Menejerlar: {managers} ta\n"
        f"📌 Holati: {status}",
        reply_markup=_card_keyboard(category)
    )


@router.callback_query(F.data == "admin_category_list")
async def show_all_categories(callback: CallbackQuery):
    async with async_session() as session:
        result = await session.execute(
            select(CourseCategory).order_by(CourseCategory.name)
        )
        categories = result.scalars().all()

    if not categories:
        await callback.message.answer("Hozircha yo'nalishlar mavjud emas.")
        await callback.answer()
        return

    await callback.message.answer(
        f"📚 <b>YO'NALISHLAR: {len(categories)} ta</b>"
    )

    for category in categories:
        await _send_category_card(callback.message, category.id)

    await callback.answer()


# ---------------------------------------------------------------
# Yangi yo'nalish
# ---------------------------------------------------------------

@router.callback_query(F.data == "admin_category_create")
async def start_category_create(callback: CallbackQuery, state: FSMContext):
    await state.clear()
    await state.set_state(AdminCategoryStates.category_name)

    await callback.message.answer(
        "📚 Yangi yo'nalish nomini kiriting:\n\n"
        "Masalan: Ingliz tili, Matematika, Tarix, IT"
    )
    await callback.answer()


@router.message(AdminCategoryStates.category_name, *TEXT_INPUT)
async def process_category_name(message: Message, state: FSMContext):
    name = message.text.strip()

    if not name or len(name) > 100:
        await message.answer(
            "❌ Yo'nalish nomi bo'sh bo'lmasligi va 100 ta belgidan "
            "oshmasligi kerak."
        )
        return

    async with async_session() as session:
        if await _name_taken(session, name):
            await message.answer(
                "❌ Bu nomdagi yo'nalish allaqachon mavjud. "
                "Boshqa nom kiriting."
            )
            return

    await state.update_data(category_name=name)
    await state.set_state(AdminCategoryStates.category_description)

    await message.answer(
        "📝 Yo'nalish haqida qisqacha tavsif kiriting.\n\n"
        "Tavsif kiritishni istamasangiz, <code>-</code> yuboring."
    )


@router.message(AdminCategoryStates.category_description, *TEXT_INPUT)
async def process_category_description(message: Message, state: FSMContext):
    description = message.text.strip()

    if len(description) > 1000:
        await message.answer("Tavsif juda uzun (1000 belgigacha).")
        return

    await state.update_data(
        category_description=None if description == "-" else description
    )
    await state.set_state(AdminCategoryStates.category_ask_level)

    await message.answer(
        "💻 Ro'yxatdan o'tishda o'quvchidan <b>kompyuter bilim "
        "darajasi</b> so'ralsinmi?\n\n"
        "Odatda faqat IT yo'nalishi uchun kerak.",
        reply_markup=InlineKeyboardMarkup(
            inline_keyboard=[[
                InlineKeyboardButton(
                    text="✅ Ha", callback_data="category_new_level:1"
                ),
                InlineKeyboardButton(
                    text="❌ Yo'q", callback_data="category_new_level:0"
                ),
            ]]
        )
    )


@router.callback_query(
    AdminCategoryStates.category_ask_level,
    F.data.startswith("category_new_level:")
)
async def process_category_ask_level(
    callback: CallbackQuery,
    state: FSMContext
):
    ask_level = callback.data.split(":")[1] == "1"
    data = await state.get_data()

    if "category_name" not in data:
        await state.clear()
        await callback.answer("Ma'lumot topilmadi. Qaytadan boshlang.",
                              show_alert=True)
        return

    try:
        async with async_session() as session:
            if await _name_taken(session, data["category_name"]):
                await callback.answer(
                    "Bu nomdagi yo'nalish allaqachon mavjud!",
                    show_alert=True
                )
                await state.clear()
                return

            category = CourseCategory(
                name=data["category_name"],
                description=data.get("category_description"),
                is_active=True,
                ask_computer_level=ask_level
            )
            session.add(category)
            await session.commit()
            category_id = category.id
    except IntegrityError:
        await callback.answer("Bu nom band!", show_alert=True)
        await state.clear()
        return

    await state.clear()

    try:
        await callback.message.edit_reply_markup(reply_markup=None)
    except Exception:
        pass

    await callback.message.answer(
        "✅ <b>Yangi yo'nalish muvaffaqiyatli qo'shildi!</b>"
    )
    await _send_category_card(callback.message, category_id)
    await callback.answer()


# ---------------------------------------------------------------
# Tahrirlash
# ---------------------------------------------------------------

async def _start_edit(callback, state, edit_state, prompt):
    category_id = int(callback.data.split(":")[1])

    async with async_session() as session:
        category = await session.get(CourseCategory, category_id)

    if category is None:
        await callback.answer("Yo'nalish topilmadi!", show_alert=True)
        return

    await state.clear()
    await state.update_data(edit_category_id=category_id)
    await state.set_state(edit_state)

    await callback.message.answer(prompt)
    await callback.answer()


@router.callback_query(F.data.startswith("category_edit_name:"))
async def category_edit_name_start(
    callback: CallbackQuery, state: FSMContext
):
    await _start_edit(
        callback, state, AdminCategoryEditStates.waiting_for_name,
        "✏️ Yo'nalishning yangi nomini kiriting:"
    )


@router.message(AdminCategoryEditStates.waiting_for_name, *TEXT_INPUT)
async def category_edit_name_save(message: Message, state: FSMContext):
    name = message.text.strip()

    if not name or len(name) > 100:
        await message.answer(
            "Nom bo'sh bo'lmasligi va 100 ta belgidan oshmasligi kerak."
        )
        return

    data = await state.get_data()
    category_id = data.get("edit_category_id")

    async with async_session() as session:
        category = await session.get(CourseCategory, category_id)

        if category is None:
            await message.answer("Yo'nalish topilmadi!")
            await state.clear()
            return

        if await _name_taken(session, name, exclude_id=category_id):
            await message.answer(
                "❌ Bu nomdagi yo'nalish allaqachon mavjud. "
                "Boshqa nom kiriting."
            )
            return

        category.name = name
        await session.commit()

    await state.clear()
    await message.answer("✅ Yo'nalish nomi yangilandi.")
    await _send_category_card(message, category_id)


@router.callback_query(F.data.startswith("category_edit_description:"))
async def category_edit_description_start(
    callback: CallbackQuery, state: FSMContext
):
    await _start_edit(
        callback, state, AdminCategoryEditStates.waiting_for_description,
        "📝 Yangi tavsifni kiriting (o'chirish uchun <code>-</code>):"
    )


@router.message(
    AdminCategoryEditStates.waiting_for_description, *TEXT_INPUT
)
async def category_edit_description_save(
    message: Message, state: FSMContext
):
    description = message.text.strip()

    if len(description) > 1000:
        await message.answer("Tavsif juda uzun (1000 belgigacha).")
        return

    data = await state.get_data()
    category_id = data.get("edit_category_id")

    async with async_session() as session:
        category = await session.get(CourseCategory, category_id)

        if category is None:
            await message.answer("Yo'nalish topilmadi!")
            await state.clear()
            return

        category.description = None if description == "-" else description
        await session.commit()

    await state.clear()
    await message.answer("✅ Tavsif yangilandi.")
    await _send_category_card(message, category_id)


@router.callback_query(F.data.startswith("category_toggle_level:"))
async def category_toggle_level(callback: CallbackQuery):
    category_id = int(callback.data.split(":")[1])

    async with async_session() as session:
        category = await session.get(CourseCategory, category_id)

        if category is None:
            await callback.answer("Yo'nalish topilmadi!", show_alert=True)
            return

        category.ask_computer_level = not category.ask_computer_level
        new_value = category.ask_computer_level
        await session.commit()

    try:
        await callback.message.edit_reply_markup(reply_markup=None)
    except Exception:
        pass

    await callback.message.answer(
        "✅ Ro'yxatdan o'tishda kompyuter darajasi endi "
        f"<b>{'so‘raladi' if new_value else 'so‘ralmaydi'}</b>."
    )
    await _send_category_card(callback.message, category_id)
    await callback.answer()


# ---------------------------------------------------------------
# Holatini o'zgartirish (tasdiq bilan)
# ---------------------------------------------------------------

@router.callback_query(F.data.startswith("category_toggle:"))
async def category_toggle_start(callback: CallbackQuery):
    category_id = int(callback.data.split(":")[1])

    async with async_session() as session:
        category = await session.get(CourseCategory, category_id)

        if category is None:
            await callback.answer("Yo'nalish topilmadi!", show_alert=True)
            return

        courses = (await session.execute(
            select(func.count(Course.id)).where(
                Course.category_id == category_id,
                Course.is_active == True
            )
        )).scalar_one()

        students = (await session.execute(
            select(func.count(Enrollment.id))
            .join(Course, Enrollment.course_id == Course.id)
            .where(
                Course.category_id == category_id,
                Enrollment.status == "active"
            )
        )).scalar_one()

    if category.is_active:
        text = (
            f"⚠️ <b>{esc(category.name)}</b> yo'nalishini nofaol "
            "qilmoqchimisiz?\n\n"
            f"📚 Faol kurslar: {courses} ta\n"
            f"👨‍🎓 Hozir o'qiyotganlar: {students} ta\n\n"
            "Yo'nalish va uning kurslari o'quvchilarga ko'rinmaydi, "
            "yangi arizalar qabul qilinmaydi. Hozir o'qiyotganlar "
            "o'qishda davom etadi."
        )
        yes = "✅ Ha, nofaol qilish"
    else:
        text = (
            f"🟢 <b>{esc(category.name)}</b> yo'nalishini qayta "
            "faollashtirasizmi?"
        )
        yes = "✅ Ha, faollashtirish"

    await callback.message.answer(
        text,
        reply_markup=InlineKeyboardMarkup(
            inline_keyboard=[
                [InlineKeyboardButton(
                    text=yes,
                    callback_data=f"category_toggle_ok:{category_id}"
                )],
                [InlineKeyboardButton(
                    text="❌ Bekor qilish",
                    callback_data="category_action_cancel"
                )],
            ]
        )
    )
    await callback.answer()


@router.callback_query(F.data.startswith("category_toggle_ok:"))
async def category_toggle_ok(callback: CallbackQuery):
    category_id = int(callback.data.split(":")[1])

    async with async_session() as session:
        category = await session.get(CourseCategory, category_id)

        if category is None:
            await callback.answer("Yo'nalish topilmadi!", show_alert=True)
            return

        category.is_active = not category.is_active
        await session.commit()

    try:
        await callback.message.edit_reply_markup(reply_markup=None)
    except Exception:
        pass

    await _send_category_card(callback.message, category_id)
    await callback.answer("Holat yangilandi!")


@router.callback_query(F.data == "category_action_cancel")
async def category_action_cancel(callback: CallbackQuery):
    try:
        await callback.message.edit_reply_markup(reply_markup=None)
    except Exception:
        pass

    await callback.message.answer("❌ Amal bekor qilindi.")
    await callback.answer()


# ---------------------------------------------------------------
# Yo'nalish menejerlari
# ---------------------------------------------------------------

async def _show_managers(message: Message, category_id: int):
    async with async_session() as session:
        category = await session.get(CourseCategory, category_id)

        if category is None:
            await message.answer("Yo'nalish topilmadi.")
            return

        result = await session.execute(
            select(CategoryManager)
            .where(CategoryManager.category_id == category_id)
            .order_by(CategoryManager.id)
        )
        managers = result.scalars().all()

    text = f"👤 <b>{esc(category.name)}: menejerlar</b>\n\n"

    if managers:
        for manager in managers:
            text += (
                f"• {esc(manager.full_name or 'Ism kiritilmagan')} "
                f"— <code>{manager.telegram_id}</code>\n"
            )
        text += "\nOlib tashlash uchun menejerni tanlang."
    else:
        text += "Hozircha menejer tayinlanmagan."

    rows = [
        [InlineKeyboardButton(
            text=short(
                f"❌ {manager.full_name or manager.telegram_id}"
            ),
            callback_data=f"category_manager_remove:{category_id}:{manager.id}"
        )]
        for manager in managers
    ]
    rows.append([InlineKeyboardButton(
        text="➕ Menejer qo'shish",
        callback_data=f"category_manager_add:{category_id}"
    )])

    await message.answer(
        text, reply_markup=InlineKeyboardMarkup(inline_keyboard=rows)
    )


@router.callback_query(F.data.startswith("category_managers:"))
async def show_category_managers(callback: CallbackQuery):
    await _show_managers(callback.message, int(callback.data.split(":")[1]))
    await callback.answer()


@router.callback_query(F.data.startswith("category_manager_add:"))
async def manager_add_start(callback: CallbackQuery, state: FSMContext):
    category_id = int(callback.data.split(":")[1])

    async with async_session() as session:
        category = await session.get(CourseCategory, category_id)

    if category is None:
        await callback.answer("Yo'nalish topilmadi!", show_alert=True)
        return

    await state.clear()
    await state.update_data(manager_category_id=category_id)
    await state.set_state(AdminManagerStates.telegram_id)

    await callback.message.answer(
        f"➕ <b>{esc(category.name)}</b> yo'nalishi uchun menejer.\n\n"
        "Menejerning <b>Telegram ID</b> raqamini yuboring (faqat raqamlar).\n"
        "U botga kamida bir marta /start yozgan bo'lishi kerak.\n"
        "ID ni o'quvchi kartochkasidan yoki @userinfobot orqali "
        "bilib olish mumkin."
    )
    await callback.answer()


@router.message(AdminManagerStates.telegram_id, *TEXT_INPUT)
async def manager_telegram_id(message: Message, state: FSMContext):
    text = message.text.strip()

    if not text.isdigit():
        await message.answer("Telegram ID faqat raqamlardan iborat bo'lishi kerak.")
        return

    telegram_id = int(text)

    if telegram_id in ADMIN_IDS:
        await message.answer(
            "Bu foydalanuvchi bosh administrator, unga alohida "
            "tayinlash kerak emas. Boshqa ID kiriting."
        )
        return

    await state.update_data(manager_telegram_id=telegram_id)
    await state.set_state(AdminManagerStates.full_name)

    await message.answer(
        "Menejerning ismini kiriting (ro'yxatda ko'rinishi uchun) "
        "yoki o'tkazib yuborish uchun <code>-</code> yuboring."
    )


@router.message(AdminManagerStates.full_name, *TEXT_INPUT)
async def manager_full_name(message: Message, state: FSMContext):
    name = message.text.strip()

    if len(name) > 200:
        await message.answer("Ism juda uzun. Qisqaroq kiriting.")
        return

    data = await state.get_data()
    category_id = data.get("manager_category_id")
    telegram_id = data.get("manager_telegram_id")

    if category_id is None or telegram_id is None:
        await state.clear()
        await message.answer("Ma'lumot topilmadi. Qaytadan boshlang.")
        return

    try:
        async with async_session() as session:
            category = await session.get(CourseCategory, category_id)

            if category is None:
                await message.answer("Yo'nalish topilmadi.")
                await state.clear()
                return

            session.add(
                CategoryManager(
                    telegram_id=telegram_id,
                    category_id=category_id,
                    full_name=None if name == "-" else name
                )
            )
            await session.commit()
            category_name = category.name
    except IntegrityError:
        await state.clear()
        await message.answer(
            "Bu foydalanuvchi shu yo'nalishga allaqachon menejer."
        )
        return

    await state.clear()

    delivered = await safe_send(
        message.bot,
        telegram_id,
        f"🛠 Siz <b>{esc(category_name)}</b> yo'nalishi menejeri etib "
        "tayinlandingiz.\n\nPanelni ochish uchun /start ni bosing."
    )

    text = f"✅ Menejer tayinlandi: <b>{esc(category_name)}</b>"

    if not delivered:
        text += (
            "\n⚠️ Unga xabar yuborilmadi (botga /start yozmagan "
            "bo'lishi mumkin). /start yozgach panel ochiladi."
        )

    await message.answer(text)
    await _show_managers(message, category_id)


@router.callback_query(F.data.startswith("category_manager_remove:"))
async def manager_remove(callback: CallbackQuery):
    try:
        _, category_id, manager_id = callback.data.split(":")
        category_id = int(category_id)
        manager_id = int(manager_id)
    except ValueError:
        await callback.answer("Noto'g'ri ma'lumot!", show_alert=True)
        return

    async with async_session() as session:
        manager = await session.get(CategoryManager, manager_id)

        if manager is None or manager.category_id != category_id:
            await callback.answer("Menejer topilmadi!", show_alert=True)
            return

        await session.delete(manager)
        await session.commit()

    try:
        await callback.message.edit_reply_markup(reply_markup=None)
    except Exception:
        pass

    await callback.message.answer("✅ Menejer olib tashlandi.")
    await _show_managers(callback.message, category_id)
    await callback.answer()