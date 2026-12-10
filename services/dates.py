import calendar
from datetime import date


def add_months(start: date, months: int) -> date:
    """
    Sanaga oylar qo'shadi. Oy kuni yetmasa, oyning oxirgi kunini oladi
    (masalan, 31-yanvar + 1 oy = 28/29-fevral).
    """
    month_index = start.month - 1 + months
    year = start.year + month_index // 12
    month = month_index % 12 + 1
    day = min(start.day, calendar.monthrange(year, month)[1])

    return date(year, month, day)


def payment_due_date(start_date: date, month_number: int) -> date:
    """
    N-oy uchun to'lov muddati.
    1-oy to'lovi — boshlanish kuni, 2-oy — 1 oydan keyin va hokazo.
    """
    return add_months(start_date, month_number - 1)