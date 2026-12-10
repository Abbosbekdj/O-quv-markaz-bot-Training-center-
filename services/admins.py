from sqlalchemy import select

from config import ADMIN_IDS
from database.db import async_session
from database.models import CategoryManager


async def get_admin_ids(category_id: int | None = None) -> list[int]:
    """
    Xabar yuboriladigan administratorlar: bosh administratorlar
    (.env dagi ADMIN_IDS) va ko'rsatilgan yo'nalish menejerlari.
    """
    admin_ids = list(ADMIN_IDS)

    if category_id is not None:
        async with async_session() as session:
            result = await session.execute(
                select(CategoryManager.telegram_id).where(
                    CategoryManager.category_id == category_id
                )
            )

            for telegram_id in result.scalars().all():
                if telegram_id not in admin_ids:
                    admin_ids.append(telegram_id)

    return admin_ids