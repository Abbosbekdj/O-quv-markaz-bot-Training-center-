import asyncio
import logging
from datetime import date

from aiogram import F, Router
from aiogram.exceptions import (
    TelegramAPIError,
    TelegramForbiddenError,
    TelegramRetryAfter,
)
from aiogram.fsm.context import FSMContext
from aiogram.types import (
    CallbackQuery,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    Message,
)
from sqlalchemy import select

from database.db import async_session
from database.models import (
    Course,
    CourseCategory,
    Enrollment,
    Payment,
    Student,
    StudyGroup,
)
from handlers.admin.common import ADMIN_MENU_BUTTONS, short
from keyboards.admin_menu import broadcast_confirmation_keyboard
from services.permissions import AdminFilter, AdminScope
from services.text import esc
from states.admin import AdminBroadcastStates

logger = logging.getLogger(__name__)

router = Router()
router.message.filter(AdminFilter())
router.callback_query.filter(AdminFilter())

MAX_TEXT = 4096
MAX_CAPTION = 1024
SEND_DELAY = 0.05  # soniyasiga ~20 ta xabar (Telegram chegarasi ~30)
MAX_GROUP_BUTTONS = 40


# ---------------------------------------------------------------
# Qabul qiluvchilarni aniqlash
# ---------------------------------------------------------------

async def _recipient_ids(
    session,
    scope: AdminScope,
    audience: str,
    target_id: int | None = None
) -> list[int]:
    """Tanlangan auditoriya bo'yicha takrorlanmas Telegram ID lar."""
    if audience == "all":
        if not scope.is_super:
            return []

        result = await session.execute(select(Student.telegram_id).distinct())
        return list(result.scalars().all())

    if audience == "debtors":
        query = (
            select(Student.telegram_id)
            .join(Enrollment, Enrollment.student_id == Student.id)
            .join(Course, Enrollment.course_id == Course.id)
            .join(Payment, Payment.enrollment_id == Enrollment.id)
            .where(
                Payment.status == "unpaid",
                Payment.due_date.is_not(None),
                Payment.due_date < date.today().isoformat()
            )
        )
    else:
        query = (
            select(Student.telegram_id)
            .join(Enrollment, Enrollment.student_id == Student.id)
            .join(Course, Enrollment.course_id == Course.id)
            .where(Enrollment.status == "active")
        )

        if audience == "category":
            query = query.where(Course.category_id == target_id)
        elif audience == "group":
            query = query.where(Enrollment.group_id == target_id)

    result = await session.execute(scope.limit(query, Course.category_id).distinct())
    return list(result.scalars().all())


# ---------------------------------------------------------------
# 1-bosqich: auditoriyani tanlash
# ---------------------------------------------------------------

def _audience_keyboard(scope: AdminScope):
    rows = [
        [InlineKeyboardButton(
            text="👨‍🎓 Barcha faol o'quvchilar",
            callback_data="bc_aud:active"
        )],
        [InlineKeyboardButton(
            text="📂 Yo'nalish bo'yicha",
            callback_data="bc_aud:category"
        )],
        [InlineKeyboardButton(
            text="👥 Guruh bo'yicha",
            callback_data="bc_aud:group"
        )],
        [InlineKeyboardButton(
            text="⚠️ Qarzdor o'quvchilar",
            callback_data="bc_aud:debtors"
        )],
    ]

    if scope.is_super:
        rows.append([InlineKeyboardButton(
            text="🌐 Barcha ro'yxatdan o'tganlar",
            callback_data="bc_aud:all"
        )])

    rows.append([InlineKeyboardButton(
        text="❌ Bekor qilish", callback_data="broadcast_cancel"
    )])

    return InlineKeyboardMarkup(inline_keyboard=rows)


@router.message(F.text == "📢 Xabar yuborish")
async def open_broadcast_menu(
    message: Message,
    state: FSMContext,
    scope: AdminScope
):
    await state.clear()
    await state.set_state(AdminBroadcastStates.choosing_audience)

    await message.answer(
        "📢 <b>OMMAVIY XABAR YUBORISH</b>\n\n"
        "Xabar kimlarga yuborilsin?",
        reply_markup=_audience_keyboard(scope)
    )


async def _ask_for_message(
    message: Message,
    state: FSMContext,
    scope: AdminScope,
    audience: str,
    audience_name: str,
    target_id: int | None = None
):
    async with async_session() as session:
        recipients = await _recipient_ids(session, scope, audience, target_id)

    if not recipients:
        await state.clear()
        await message.answer(
            f"📭 <b>{esc(audience_name)}</b> bo'yicha qabul qiluvchilar "
            "topilmadi. Xabar yuborilmadi."
        )
        return

    await state.update_data(
        bc_audience=audience,
        bc_target=target_id,
        bc_audience_name=audience_name
    )
    await state.set_state(AdminBroadcastStates.waiting_for_message)

    await message.answer(
        f"✅ Auditoriya: <b>{esc(audience_name)}</b> — "
        f"<b>{len(recipients)} ta</b> o'quvchi.\n\n"
        "Endi yubormoqchi bo'lgan <b>matn, rasm, video yoki hujjatni</b> "
        "yuboring.\n"
        "<i>Xabar oddiy matn sifatida yuboriladi.</i>"
    )


@router.callback_query(
    AdminBroadcastStates.choosing_audience,
    F.data.startswith("bc_aud:")
)
async def choose_audience(
    callback: CallbackQuery,
    state: FSMContext,
    scope: AdminScope
):
    audience = callback.data.split(":")[1]

    if audience == "all" and not scope.is_super:
        await callback.answer("Bu variant sizga mavjud emas.", show_alert=True)
        return

    try:
        await callback.message.edit_reply_markup(reply_markup=None)
    except Exception:
        pass

    if audience == "active":
        await _ask_for_message(
            callback.message, state, scope, "active",
            "Barcha faol o'quvchilar"
        )

    elif audience == "debtors":
        await _ask_for_message(
            callback.message, state, scope, "debtors", "Qarzdor o'quvchilar"
        )

    elif audience == "all":
        await _ask_for_message(
            callback.message, state, scope, "all",
            "Barcha ro'yxatdan o'tganlar"
        )

    elif audience == "category":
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
            await state.clear()
            await callback.message.answer("Faol yo'nalishlar mavjud emas.")
            await callback.answer()
            return

        await callback.message.answer(
            "📂 Yo'nalishni tanlang:",
            reply_markup=InlineKeyboardMarkup(
                inline_keyboard=[
                    [InlineKeyboardButton(
                        text=short(category.name),
                        callback_data=f"bc_cat:{category.id}"
                    )]
                    for category in categories
                ]
            )
        )

    elif audience == "group":
        async with async_session() as session:
            result = await session.execute(
                scope.limit(
                    select(StudyGroup, Course.name)
                    .join(Course, StudyGroup.course_id == Course.id)
                    .where(StudyGroup.is_active == True),
                    Course.category_id
                ).order_by(StudyGroup.name).limit(MAX_GROUP_BUTTONS)
            )
            groups = result.all()

        if not groups:
            await state.clear()
            await callback.message.answer("Faol guruhlar mavjud emas.")
            await callback.answer()
            return

        await callback.message.answer(
            "👥 Guruhni tanlang:",
            reply_markup=InlineKeyboardMarkup(
                inline_keyboard=[
                    [InlineKeyboardButton(
                        text=short(f"{group.name} — {course_name}"),
                        callback_data=f"bc_grp:{group.id}"
                    )]
                    for group, course_name in groups
                ]
            )
        )

    await callback.answer()


@router.callback_query(
    AdminBroadcastStates.choosing_audience,
    F.data.startswith("bc_cat:")
)
async def choose_category(
    callback: CallbackQuery,
    state: FSMContext,
    scope: AdminScope
):
    category_id = int(callback.data.split(":")[1])

    async with async_session() as session:
        category = await session.get(CourseCategory, category_id)

    if category is None or not scope.allows(category.id):
        await callback.answer("Yo'nalish topilmadi!", show_alert=True)
        return

    try:
        await callback.message.edit_reply_markup(reply_markup=None)
    except Exception:
        pass

    await _ask_for_message(
        callback.message, state, scope, "category",
        f"Yo'nalish: {category.name}", category_id
    )
    await callback.answer()


@router.callback_query(
    AdminBroadcastStates.choosing_audience,
    F.data.startswith("bc_grp:")
)
async def choose_group(
    callback: CallbackQuery,
    state: FSMContext,
    scope: AdminScope
):
    group_id = int(callback.data.split(":")[1])

    async with async_session() as session:
        result = await session.execute(
            select(StudyGroup, Course)
            .join(Course, StudyGroup.course_id == Course.id)
            .where(StudyGroup.id == group_id)
        )
        record = result.first()

    if record is None or not scope.allows(record[1].category_id):
        await callback.answer("Guruh topilmadi!", show_alert=True)
        return

    try:
        await callback.message.edit_reply_markup(reply_markup=None)
    except Exception:
        pass

    await _ask_for_message(
        callback.message, state, scope, "group",
        f"Guruh: {record[0].name}", group_id
    )
    await callback.answer()


# ---------------------------------------------------------------
# 2-bosqich: xabar mazmunini qabul qilish
# ---------------------------------------------------------------

async def _show_preview(
    message: Message,
    state: FSMContext,
    scope: AdminScope,
    kind: str,
    text: str,
    file_id: str | None
):
    data = await state.get_data()

    async with async_session() as session:
        recipients = await _recipient_ids(
            session, scope, data["bc_audience"], data.get("bc_target")
        )

    await state.update_data(
        bc_kind=kind, bc_text=text, bc_file_id=file_id
    )
    await state.set_state(AdminBroadcastStates.confirming_message)

    preview_ids = []

    if kind == "text":
        preview = await message.answer(text, parse_mode=None)
    elif kind == "photo":
        preview = await message.answer_photo(
            photo=file_id, caption=text or None, parse_mode=None
        )
    elif kind == "video":
        preview = await message.answer_video(
            video=file_id, caption=text or None, parse_mode=None
        )
    else:
        preview = await message.answer_document(
            document=file_id, caption=text or None, parse_mode=None
        )

    preview_ids.append(preview.message_id)

    confirmation = await message.answer(
        "📋 <b>Yuqoridagi xabar</b> quyidagi auditoriyaga yuboriladi:\n\n"
        f"🎯 {esc(data['bc_audience_name'])}\n"
        f"👥 Qabul qiluvchilar: <b>{len(recipients)} ta</b>\n\n"
        "Yuborishni tasdiqlaysizmi?",
        reply_markup=broadcast_confirmation_keyboard()
    )
    preview_ids.append(confirmation.message_id)

    await state.update_data(bc_preview_ids=preview_ids)


@router.message(
    AdminBroadcastStates.waiting_for_message,
    F.text,
    ~F.text.in_(ADMIN_MENU_BUTTONS)
)
async def receive_broadcast_text(
    message: Message,
    state: FSMContext,
    scope: AdminScope
):
    text = message.text.strip()

    if not text:
        await message.answer("Xabar matni bo'sh bo'lmasligi kerak.")
        return

    if len(text) > MAX_TEXT:
        await message.answer(
            f"Xabar juda uzun ({len(text)} belgi). "
            f"{MAX_TEXT} belgidan oshmasligi kerak."
        )
        return

    await _show_preview(message, state, scope, "text", text, None)


@router.message(
    AdminBroadcastStates.waiting_for_message,
    F.photo | F.video | F.document
)
async def receive_broadcast_media(
    message: Message,
    state: FSMContext,
    scope: AdminScope
):
    caption = (message.caption or "").strip()

    if len(caption) > MAX_CAPTION:
        await message.answer(
            f"Izoh juda uzun ({len(caption)} belgi). "
            f"Media izohi {MAX_CAPTION} belgidan oshmasligi kerak."
        )
        return

    if message.photo:
        kind, file_id = "photo", message.photo[-1].file_id
    elif message.video:
        kind, file_id = "video", message.video.file_id
    else:
        kind, file_id = "document", message.document.file_id

    await _show_preview(message, state, scope, kind, caption, file_id)


# ---------------------------------------------------------------
# 3-bosqich: yuborish yoki bekor qilish
# ---------------------------------------------------------------

async def _delete_messages(bot, chat_id: int, message_ids: list):
    for message_id in message_ids:
        try:
            await bot.delete_message(chat_id=chat_id, message_id=message_id)
        except TelegramAPIError:
            pass


@router.callback_query(F.data == "broadcast_cancel")
async def cancel_broadcast(callback: CallbackQuery, state: FSMContext):
    data = await state.get_data()
    preview_ids = data.get("bc_preview_ids") or []

    await state.clear()

    await _delete_messages(
        callback.bot, callback.message.chat.id, preview_ids
    )

    try:
        await callback.message.edit_text("❌ Xabar yuborish bekor qilindi.")
    except Exception:
        await callback.message.answer("❌ Xabar yuborish bekor qilindi.")

    await callback.answer()


async def _deliver(bot, chat_id: int, kind: str, text: str, file_id):
    if kind == "text":
        await bot.send_message(chat_id, text, parse_mode=None)
    elif kind == "photo":
        await bot.send_photo(
            chat_id, file_id, caption=text or None, parse_mode=None
        )
    elif kind == "video":
        await bot.send_video(
            chat_id, file_id, caption=text or None, parse_mode=None
        )
    else:
        await bot.send_document(
            chat_id, file_id, caption=text or None, parse_mode=None
        )


@router.callback_query(
    AdminBroadcastStates.confirming_message,
    F.data == "broadcast_confirm"
)
async def confirm_broadcast(
    callback: CallbackQuery,
    state: FSMContext,
    scope: AdminScope
):
    data = await state.get_data()

    kind = data.get("bc_kind", "text")
    text = data.get("bc_text", "")
    file_id = data.get("bc_file_id")

    if (kind != "text" and not file_id) or (kind == "text" and not text):
        await state.clear()
        await callback.answer(
            "Xabar mazmuni topilmadi. Qaytadan boshlang.", show_alert=True
        )
        return

    audience = data["bc_audience"]
    target = data.get("bc_target")
    audience_name = data["bc_audience_name"]

    # Ikki marta bosilishdan himoya: holatni darhol tozalaymiz
    await state.clear()

    try:
        await callback.message.edit_reply_markup(reply_markup=None)
    except Exception:
        pass

    async with async_session() as session:
        recipients = await _recipient_ids(session, scope, audience, target)

    await callback.answer("Yuborish boshlandi...")

    progress = await callback.message.answer(
        f"⏳ Yuborilmoqda... {len(recipients)} ta qabul qiluvchi."
    )

    sent = blocked = failed = 0

    for telegram_id in recipients:
        try:
            try:
                await _deliver(callback.bot, telegram_id, kind, text, file_id)
            except TelegramRetryAfter as error:
                await asyncio.sleep(error.retry_after)
                await _deliver(callback.bot, telegram_id, kind, text, file_id)

            sent += 1

        except TelegramForbiddenError:
            blocked += 1

        except TelegramAPIError as error:
            failed += 1
            logger.warning(
                "Ommaviy xabar yuborilmadi (%s): %s", telegram_id, error
            )

        await asyncio.sleep(SEND_DELAY)

    logger.info(
        "Ommaviy xabar: %s, yuborildi=%s, bloklagan=%s, xato=%s (admin %s)",
        audience_name, sent, blocked, failed, callback.from_user.id
    )

    result_text = (
        "📊 <b>OMMAVIY XABAR NATIJASI</b>\n\n"
        f"🎯 Auditoriya: {esc(audience_name)}\n"
        f"👥 Jami: <b>{len(recipients)}</b>\n"
        f"✅ Yuborildi: <b>{sent}</b>\n"
        f"🚫 Botni bloklagan: <b>{blocked}</b>\n"
        f"❌ Boshqa xato: <b>{failed}</b>"
    )

    try:
        await progress.edit_text(result_text)
    except Exception:
        await callback.message.answer(result_text)