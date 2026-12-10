from config import ADMIN_IDS
from keyboards.admin_menu import admin_menu, manager_menu
from keyboards.main_menu import main_menu
from services.permissions import get_manager_category_ids


async def menu_for(user_id: int):
    """Foydalanuvchi roliga mos asosiy menyu."""
    if user_id in ADMIN_IDS:
        return admin_menu()

    if await get_manager_category_ids(user_id):
        return manager_menu()

    return main_menu()