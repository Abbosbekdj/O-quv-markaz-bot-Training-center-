from datetime import date

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from database.models import Course, Enrollment, Payment, StudyGroup
from services.dates import payment_due_date


async def group_member_count(session: AsyncSession, group_id: int) -> int:
    """Guruhdagi faol o'quvchilar soni."""
    result = await session.execute(
        select(func.count(Enrollment.id)).where(
            Enrollment.group_id == group_id,
            Enrollment.status == "active"
        )
    )
    return result.scalar_one()


async def ensure_payments(
    session: AsyncSession,
    enrollment: Enrollment,
    course: Course,
    start: date,
) -> None:
    """
    Kurs davomiyligiga qarab oylik to'lovlarni yaratadi (muddati bilan).
    Mavjud to'lovlarga tegmaydi, faqat muddati yo'q bo'lsa to'ldiradi.
    """
    result = await session.execute(
        select(Payment).where(Payment.enrollment_id == enrollment.id)
    )
    existing = {payment.payment_month: payment for payment in result.scalars()}

    for month_number in range(1, course.duration_months + 1):
        label = f"{month_number}-oy"
        due = payment_due_date(start, month_number).isoformat()
        payment = existing.get(label)

        if payment is None:
            session.add(
                Payment(
                    enrollment_id=enrollment.id,
                    amount=course.monthly_price,
                    payment_month=label,
                    due_date=due,
                    status="unpaid",
                )
            )
        elif payment.due_date is None:
            payment.due_date = due


async def groups_with_counts(
    session: AsyncSession,
    course_id: int,
    exclude_group_id: int | None = None,
):
    """
    Kursning faol guruhlari va ulardagi faol o'quvchilar soni:
    [(guruh, o'quvchilar_soni), ...]
    """
    members = (
        select(
            Enrollment.group_id.label("group_id"),
            func.count(Enrollment.id).label("members"),
        )
        .where(
            Enrollment.status == "active",
            Enrollment.group_id.is_not(None),
        )
        .group_by(Enrollment.group_id)
        .subquery()
    )

    result = await session.execute(
        select(StudyGroup, func.coalesce(members.c.members, 0))
        .outerjoin(members, members.c.group_id == StudyGroup.id)
        .where(
            StudyGroup.course_id == course_id,
            StudyGroup.is_active == True,
        )
        .order_by(StudyGroup.name)
    )

    return [
        (group, count)
        for group, count in result.all()
        if group.id != exclude_group_id
    ]


def is_group_full(group: StudyGroup, member_count: int) -> bool:
    return group.max_students is not None and member_count >= group.max_students