import logging

from aiogram import F, Router
from aiogram.fsm.context import FSMContext
from aiogram.types import (
    CallbackQuery,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    Message,
)
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from database.db import async_session
from database.models import StudyGroup, Teacher
from handlers.admin.common import ADMIN_MENU_BUTTONS
from services.permissions import AdminFilter
from services.text import esc
from states.admin import AdminTeacherStates

logger = logging.getLogger(__name__)

router = Router()
router.message.filter(AdminFilter())
router.callback_query.filter(AdminFilter())

TEXT_INPUT = (F.text, ~F.text.in_(ADMIN_MENU_BUTTONS))


def _menu_keyboard():
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(
                text="➕ O'qituvchi qo'shish",
                callback_data="teacher_create"
            )],
            [InlineKeyboardButton(
                text="📋 O'qituvchilar ro'yxati",
                callback_data="teacher_list"
            )],
        ]
    )


@router.callback_query(F.data == "teachers_menu")
async def open_teachers_menu(callback: CallbackQuery):
    await callback.message.answer(
        "👨‍🏫 <b>O'QITUVCHILAR</b>\n\nKerakli amalni tanlang:",
        reply_markup=_menu_keyboard()
    )
    await callback.answer()


# ---------------------------------------------------------------
# O'qituvchi qo'shish
# ---------------------------------------------------------------

@router.callback_query(F.data == "teacher_create")
async def start_teacher_create(callback: CallbackQuery, state: FSMContext):
    await state.clear()
    await state.set_state(AdminTeacherStates.full_name)

    await callback.message.answer(
        "➕ <b>Yangi o'qituvchi</b>\n\n"
        "O'qituvchining F.I.Sh.ini kiriting:"
    )
    await callback.answer()


@router.message(AdminTeacherStates.full_name, *TEXT_INPUT)
async def teacher_full_name(message: Message, state: FSMContext):
    full_name = message.text.strip()

    if len(full_name.split()) < 2:
        await message.answer(
            "Iltimos, ism va familiyani to'liq kiriting.\n"
            "Masalan: Aziza Karimova"
        )
        return

    if len(full_name) > 200:
        await message.answer("Ism juda uzun. Qisqaroq kiriting.")
        return

    await state.update_data(teacher_name=full_name)
    await state.set_state(AdminTeacherStates.phone)

    await message.answer(
        "📱 Telefon raqamini kiriting yoki o'tkazib yuborish uchun "
        "<code>-</code> yuboring.\n"
        "Masalan: +998901234567"
    )


@router.message(AdminTeacherStates.phone, *TEXT_INPUT)
async def teacher_phone(message: Message, state: FSMContext):
    phone = message.text.strip()

    if phone == "-":
        phone = None
    elif len(phone) > 30 or len([c for c in phone if c.isdigit()]) < 7:
        await message.answer(
            "Telefon raqami noto'g'ri. Masalan: +998901234567\n"
            "O'tkazib yuborish uchun <code>-</code> yuboring."
        )
        return

    await state.update_data(teacher_phone=phone)
    await state.set_state(AdminTeacherStates.telegram_id)

    await message.answer(
        "✈️ O'qituvchining Telegram ID raqamini kiriting "
        "(faqat raqamlar) yoki o'tkazib yuborish uchun "
        "<code>-</code> yuboring."
    )


@router.message(AdminTeacherStates.telegram_id, *TEXT_INPUT)
async def teacher_telegram_id(message: Message, state: FSMContext):
    text = message.text.strip()

    if text == "-":
        telegram_id = None
    elif text.isdigit():
        telegram_id = int(text)
    else:
        await message.answer(
            "Telegram ID faqat raqamlardan iborat bo'lishi kerak. "
            "O'tkazib yuborish uchun <code>-</code> yuboring."
        )
        return

    data = await state.get_data()

    try:
        async with async_session() as session:
            session.add(
                Teacher(
                    full_name=data["teacher_name"],
                    phone=data.get("teacher_phone"),
                    telegram_id=telegram_id
                )
            )
            await session.commit()
    except IntegrityError:
        await message.answer(
            "Bu Telegram ID bilan o'qituvchi allaqachon mavjud. "
            "Boshqa ID kiriting yoki <code>-</code> yuboring."
        )
        return

    await state.clear()

    await message.answer(
        "🎉 <b>O'qituvchi qo'shildi!</b>\n\n"
        f"👨‍🏫 {esc(data['teacher_name'])}\n"
        f"📱 {esc(data.get('teacher_phone') or 'kiritilmagan')}"
    )


# ---------------------------------------------------------------
# Ro'yxat va holatini o'zgartirish
# ---------------------------------------------------------------

@router.callback_query(F.data == "teacher_list")
async def show_teachers(callback: CallbackQuery):
    async with async_session() as session:
        result = await session.execute(
            select(Teacher).order_by(Teacher.is_active.desc(), Teacher.full_name)
        )
        teachers = result.scalars().all()

        # Har bir o'qituvchining faol guruhlari soni
        result = await session.execute(
            select(StudyGroup.teacher_id).where(
                StudyGroup.is_active == True,
                StudyGroup.teacher_id.is_not(None)
            )
        )
        group_counts = {}
        for teacher_id in result.scalars():
            group_counts[teacher_id] = group_counts.get(teacher_id, 0) + 1

    if not teachers:
        await callback.message.answer("Hozircha o'qituvchilar qo'shilmagan.")
        await callback.answer()
        return

    await callback.message.answer(
        f"👨‍🏫 <b>O'QITUVCHILAR: {len(teachers)} ta</b>"
    )

    for teacher in teachers:
        status = "🟢 Faol" if teacher.is_active else "🔴 Nofaol"

        await callback.message.answer(
            f"👨‍🏫 <b>{esc(teacher.full_name)}</b>\n"
            f"📱 {esc(teacher.phone or 'kiritilmagan')}\n"
            f"👥 Faol guruhlar: {group_counts.get(teacher.id, 0)} ta\n"
            f"📌 {status}",
            reply_markup=InlineKeyboardMarkup(
                inline_keyboard=[[
                    InlineKeyboardButton(
                        text=(
                            "🔴 Nofaol qilish"
                            if teacher.is_active
                            else "🟢 Faollashtirish"
                        ),
                        callback_data=f"teacher_toggle:{teacher.id}"
                    )
                ]]
            )
        )

    await callback.answer()


@router.callback_query(F.data.startswith("teacher_toggle:"))
async def toggle_teacher(callback: CallbackQuery):
    teacher_id = int(callback.data.split(":")[1])

    async with async_session() as session:
        teacher = await session.get(Teacher, teacher_id)

        if teacher is None:
            await callback.answer("O'qituvchi topilmadi!", show_alert=True)
            return

        teacher.is_active = not teacher.is_active
        new_status = teacher.is_active
        name = teacher.full_name
        await session.commit()

    try:
        await callback.message.edit_reply_markup(reply_markup=None)
    except Exception:
        pass

    await callback.message.answer(
        f"{'🟢 Faollashtirildi' if new_status else '🔴 Nofaol qilindi'}: "
        f"<b>{esc(name)}</b>\n"
        "Mavjud guruhlardagi biriktirish saqlanadi."
    )
    await callback.answer()