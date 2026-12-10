from aiogram import Router
from aiogram.filters import CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.types import Message

from config import ACADEMY_NAME, ADMIN_IDS
from keyboards.admin_menu import admin_menu, manager_menu
from keyboards.main_menu import main_menu
from services.permissions import get_manager_category_ids
from services.text import esc

router = Router()


@router.message(CommandStart())
async def start_handler(message: Message, state: FSMContext):
    # /start bosilganda yarim qolgan jarayon (ro'yxatdan o'tish, test)
    # bekor qilinadi, foydalanuvchi "qotib" qolmaydi
    await state.clear()

    name = esc(message.from_user.full_name)

    if message.from_user.id in ADMIN_IDS:
        await message.answer(
            f"Assalomu alaykum, <b>{name}</b>! 👋\n\n"
            f"🛠 <b>{esc(ACADEMY_NAME)} administrator paneliga "
            "xush kelibsiz!</b>\n\n"
            "Bu yerdan arizalar, talabalar, kurslar "
            "va boshqa jarayonlarni boshqarishingiz mumkin.",
            reply_markup=admin_menu(),
        )
        return

    if await get_manager_category_ids(message.from_user.id):
        await message.answer(
            f"Assalomu alaykum, <b>{name}</b>! 👋\n\n"
            f"🛠 <b>{esc(ACADEMY_NAME)} menejer paneliga "
            "xush kelibsiz!</b>\n\n"
            "Sizga biriktirilgan yo'nalishlar bo'yicha arizalar, "
            "o'quvchilar, kurslar va guruhlarni boshqarishingiz mumkin.",
            reply_markup=manager_menu(),
        )
        return

    await message.answer(
        f"Assalomu alaykum, <b>{name}</b>! 👋\n\n"
        f"🎓 <b>{esc(ACADEMY_NAME)}ga xush kelibsiz!</b>\n\n"
        "Kurslarimiz bilan tanishing va ro'yxatdan o'ting.",
        reply_markup=main_menu(),
    )