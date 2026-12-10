from dataclasses import dataclass

from aiogram.filters import BaseFilter
from aiogram.types import CallbackQuery, Message
from sqlalchemy import select

from config import ADMIN_IDS
from database.db import async_session
from database.models import CategoryManager


@dataclass(frozen=True)
class AdminScope:
    """
    Administratorning ish doirasi.
    category_ids = None  -> bosh administrator (barcha yo'nalishlar)
    category_ids = {...} -> faqat shu yo'nalishlar menejeri
    """

    category_ids: frozenset[int] | None = None

    @property
    def is_super(self) -> bool:
        return self.category_ids is None

    def allows(self, category_id: int | None) -> bool:
        if self.category_ids is None:
            return True
        return category_id in self.category_ids

    def limit(self, statement, column):
        """So'rovni administratorning yo'nalishlari bilan cheklaydi."""
        if self.category_ids is None:
            return statement
        return statement.where(column.in_(self.category_ids))


async def get_manager_category_ids(user_id: int) -> frozenset[int]:
    async with async_session() as session:
        result = await session.execute(
            select(CategoryManager.category_id).where(
                CategoryManager.telegram_id == user_id
            )
        )
        return frozenset(result.scalars().all())


class AdminFilter(BaseFilter):
    """
    Bosh administrator yoki yo'nalish menejerini o'tkazadi va
    handlerga `scope: AdminScope` parametrini beradi.
    """

    async def __call__(self, event: Message | CallbackQuery):
        user = event.from_user

        if user is None:
            return False

        if user.id in ADMIN_IDS:
            return {"scope": AdminScope(None)}

        category_ids = await get_manager_category_ids(user.id)

        if category_ids:
            return {"scope": AdminScope(category_ids)}

        return False


class SuperAdminFilter(BaseFilter):
    """Faqat bosh administratorlar (.env dagi ADMIN_IDS) uchun."""

    async def __call__(self, event: Message | CallbackQuery):
        user = event.from_user

        if user is not None and user.id in ADMIN_IDS:
            return {"scope": AdminScope(None)}

        return False