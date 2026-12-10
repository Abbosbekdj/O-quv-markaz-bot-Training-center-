from aiogram import F, Router
from aiogram.types import CallbackQuery

from handlers.admin.applications import router as applications_router
from handlers.admin.assignment import router as assignment_router
from handlers.admin.broadcast import router as broadcast_router
from handlers.admin.categories import router as categories_router
from handlers.admin.courses import router as courses_router
from handlers.admin.groups import router as groups_router
from handlers.admin.maintenance import router as maintenance_router
from handlers.admin.payments import router as payments_router
from handlers.admin.reports import router as reports_router
from handlers.admin.students import router as students_router
from handlers.admin.teachers import router as teachers_router
from handlers.admin.test_questions import router as test_questions_router

router = Router()


# Sahifa raqamini ko'rsatadigan tugma (bosilganda hech narsa qilmaydi)
@router.callback_query(F.data == "noop")
async def noop(callback: CallbackQuery):
    await callback.answer()


router.include_router(applications_router)
router.include_router(assignment_router)
router.include_router(broadcast_router)
router.include_router(categories_router)
router.include_router(courses_router)
router.include_router(groups_router)
router.include_router(maintenance_router)
router.include_router(payments_router)
router.include_router(reports_router)
router.include_router(students_router)
router.include_router(teachers_router)
router.include_router(test_questions_router)