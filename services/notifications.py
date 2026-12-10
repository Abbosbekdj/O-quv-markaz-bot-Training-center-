import asyncio
import logging
import os
import sqlite3
import tempfile
import zipfile
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone

from aiogram import Bot
from aiogram.types import BufferedInputFile
from sqlalchemy import select, update

from config import (
    ACADEMY_NAME,
    ADMIN_IDS,
    ADMIN_PHONE,
    BACKUP_KEEP,
    DAILY_JOBS_HOUR,
    DATABASE_FILE,
    PAYMENT_REMINDER_DAYS,
    REMINDER_REPEAT_DAYS,
    TIMEZONE_OFFSET_HOURS,
)
from database.db import async_session
from database.models import (
    CategoryManager,
    Course,
    Enrollment,
    Payment,
    Student,
)
from services.messaging import safe_send
from services.permissions import AdminScope
from services.text import esc

logger = logging.getLogger(__name__)

# O'zbekistonda yozgi/qishki vaqt o'tishi yo'q, doimiy siljish yetarli
LOCAL_TZ = timezone(timedelta(hours=TIMEZONE_OFFSET_HOURS))

BACKUP_DIR = "backups"
MARKER_FILE = os.path.join("logs", "last_daily_run.txt")

# Telegram botlari uchun fayl yuborish chegarasi 50 MB
MAX_BACKUP_BYTES = 49 * 1024 * 1024


def local_now() -> datetime:
    return datetime.now(LOCAL_TZ)


def _money(value: int) -> str:
    return f"{value:,} so'm"


# ---------------------------------------------------------------
# 1. O'quvchilarga to'lov eslatmalari
# ---------------------------------------------------------------

def _should_remind(payment: Payment, today: date) -> bool:
    """Oxirgi eslatmadan beri yetarli kun o'tganmi."""
    if not payment.reminded_on:
        return True

    try:
        last = date.fromisoformat(payment.reminded_on)
    except ValueError:
        return True

    return (today - last).days >= REMINDER_REPEAT_DAYS


def _reminder_line(payment: Payment, course_name: str, today: date) -> str:
    due = date.fromisoformat(payment.due_date)
    days = (due - today).days
    base = (
        f"{esc(course_name)} — {esc(payment.payment_month)}: "
        f"{_money(payment.amount)}"
    )

    if days < 0:
        return f"⚠️ {base}\n    muddati o'tgan ({-days} kun, {due:%d.%m.%Y})"

    if days == 0:
        return f"⏰ {base}\n    muddati: bugun"

    return f"⏳ {base}\n    muddati: {due:%d.%m.%Y} ({days} kun qoldi)"


async def send_payment_reminders(bot: Bot, today: date) -> dict:
    """
    Muddati yaqinlashgan yoki o'tgan to'lovlar bo'yicha faol o'quvchilarga
    bitta xabarda eslatma yuboradi. Bir to'lov uchun qayta eslatma
    REMINDER_REPEAT_DAYS kundan keyin.
    """
    horizon = (today + timedelta(days=PAYMENT_REMINDER_DAYS)).isoformat()

    async with async_session() as session:
        result = await session.execute(
            select(Payment, Student, Course)
            .join(Enrollment, Payment.enrollment_id == Enrollment.id)
            .join(Student, Enrollment.student_id == Student.id)
            .join(Course, Enrollment.course_id == Course.id)
            .where(
                Enrollment.status == "active",
                Payment.status == "unpaid",
                Payment.due_date.is_not(None),
                Payment.due_date <= horizon
            )
            .order_by(Payment.due_date)
        )
        records = result.all()

    per_student = defaultdict(lambda: {"name": "", "items": [], "ids": []})

    for payment, student, course in records:
        if not _should_remind(payment, today):
            continue

        entry = per_student[student.telegram_id]
        entry["name"] = student.full_name
        entry["items"].append((payment, course.name))
        entry["ids"].append(payment.id)

    notified = failed = 0
    reminded_ids = []

    for telegram_id, entry in per_student.items():
        lines = "\n\n".join(
            _reminder_line(payment, course_name, today)
            for payment, course_name in entry["items"]
        )
        total = sum(payment.amount for payment, _ in entry["items"])

        text = (
            f"💳 <b>To'lov eslatmasi</b>\n\n"
            f"Hurmatli <b>{esc(entry['name'])}</b>, {esc(ACADEMY_NAME)} "
            "bo'yicha quyidagi to'lov(lar) haqida eslatamiz:\n\n"
            f"{lines}\n\n"
            f"💰 Jami: <b>{_money(total)}</b>"
        )

        if ADMIN_PHONE:
            text += f"\n\n📞 Savollar uchun: {esc(ADMIN_PHONE)}"

        if await safe_send(bot, telegram_id, text):
            notified += 1
        else:
            failed += 1

        reminded_ids.extend(entry["ids"])
        await asyncio.sleep(0.05)

    # Yuborilganlar (yoki yuborib bo'lmaganlar) qayta-qayta urinilmasin
    if reminded_ids:
        async with async_session() as session:
            await session.execute(
                update(Payment)
                .where(Payment.id.in_(reminded_ids))
                .values(reminded_on=today.isoformat())
            )
            await session.commit()

    return {"students": notified, "failed": failed, "payments": len(reminded_ids)}


# ---------------------------------------------------------------
# 2. Administratorlarga kunlik xulosa
# ---------------------------------------------------------------

async def build_debt_summary(scope: AdminScope, today: date) -> str | None:
    """Qarz va yaqinlashayotgan to'lovlar xulosasi (bo'sh bo'lsa None)."""
    horizon = (today + timedelta(days=PAYMENT_REMINDER_DAYS)).isoformat()
    today_iso = today.isoformat()

    async with async_session() as session:
        result = await session.execute(
            scope.limit(
                select(Payment, Student.full_name)
                .join(Enrollment, Payment.enrollment_id == Enrollment.id)
                .join(Student, Enrollment.student_id == Student.id)
                .join(Course, Enrollment.course_id == Course.id)
                .where(
                    Payment.status == "unpaid",
                    Payment.due_date.is_not(None),
                    Payment.due_date <= horizon
                ),
                Course.category_id
            )
        )
        records = result.all()

    overdue_count = overdue_sum = soon_count = soon_sum = 0
    debtors = defaultdict(int)

    for payment, student_name in records:
        if payment.due_date < today_iso:
            overdue_count += 1
            overdue_sum += payment.amount
            debtors[student_name] += payment.amount
        else:
            soon_count += 1
            soon_sum += payment.amount

    if not overdue_count and not soon_count:
        return None

    text = f"📋 <b>Kunlik to'lovlar xulosasi</b> ({today:%d.%m.%Y})\n"

    if overdue_count:
        text += (
            f"\n⚠️ Muddati o'tgan: <b>{overdue_count} ta, "
            f"{_money(overdue_sum)}</b>"
        )

    if soon_count:
        text += (
            f"\n⏳ Yaqin {PAYMENT_REMINDER_DAYS} kunda: "
            f"<b>{soon_count} ta, {_money(soon_sum)}</b>"
        )

    if debtors:
        text += "\n\n🔝 <b>Eng katta qarzdorlar</b>"

        for name, amount in sorted(
            debtors.items(), key=lambda item: -item[1]
        )[:5]:
            text += f"\n• {esc(name)}: {_money(amount)}"

    text += "\n\nBatafsil: «💳 To'lovlar» bo'limi."

    return text


async def send_admin_summaries(bot: Bot, today: date) -> int:
    """Bosh administratorlarga umumiy, menejerlarga o'z yo'nalishi xulosasi."""
    sent = 0

    summary = await build_debt_summary(AdminScope(None), today)

    if summary:
        for admin_id in ADMIN_IDS:
            if await safe_send(bot, admin_id, summary):
                sent += 1

    async with async_session() as session:
        result = await session.execute(
            select(CategoryManager.telegram_id, CategoryManager.category_id)
        )
        rows = result.all()

    managers = defaultdict(set)

    for telegram_id, category_id in rows:
        if telegram_id not in ADMIN_IDS:
            managers[telegram_id].add(category_id)

    for telegram_id, category_ids in managers.items():
        manager_summary = await build_debt_summary(
            AdminScope(frozenset(category_ids)), today
        )

        if manager_summary and await safe_send(bot, telegram_id, manager_summary):
            sent += 1

    return sent


# ---------------------------------------------------------------
# 3. Bazaning zaxira nusxasi
# ---------------------------------------------------------------

def _prune_backups() -> None:
    files = sorted(
        name for name in os.listdir(BACKUP_DIR)
        if name.startswith("it_academy_") and name.endswith(".zip")
    )

    for name in files[:-BACKUP_KEEP] if BACKUP_KEEP > 0 else []:
        try:
            os.remove(os.path.join(BACKUP_DIR, name))
        except OSError:
            logger.warning("Eski zaxira o'chirilmadi: %s", name)


def make_backup_file(today: date) -> str:
    """
    SQLite'ning xavfsiz nusxalash usuli (bot ishlab turganda ham butun
    nusxa chiqadi), so'ng zip. Mahalliy `backups/` papkasida saqlanadi.
    """
    os.makedirs(BACKUP_DIR, exist_ok=True)

    name = f"it_academy_{today.isoformat()}"
    zip_path = os.path.join(BACKUP_DIR, f"{name}.zip")

    with tempfile.TemporaryDirectory() as tmp:
        tmp_db = os.path.join(tmp, f"{name}.db")

        source = sqlite3.connect(DATABASE_FILE)
        target = sqlite3.connect(tmp_db)

        try:
            source.backup(target)
        finally:
            target.close()
            source.close()

        with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as archive:
            archive.write(tmp_db, arcname=f"{name}.db")

    _prune_backups()

    return zip_path


async def send_backup(
    bot: Bot,
    today: date,
    recipients: list[int] | None = None
) -> dict:
    recipients = recipients if recipients is not None else ADMIN_IDS
    zip_path = await asyncio.to_thread(make_backup_file, today)
    size = os.path.getsize(zip_path)

    if size > MAX_BACKUP_BYTES:
        for admin_id in recipients:
            await safe_send(
                bot, admin_id,
                f"⚠️ Zaxira nusxa {size // (1024 * 1024)} MB bo'ldi va "
                "Telegram orqali yuborib bo'lmaydi. U serverdagi "
                f"<code>{BACKUP_DIR}/</code> papkasida saqlandi."
            )
        return {"path": zip_path, "size": size, "sent": 0}

    with open(zip_path, "rb") as file:
        data = file.read()

    sent = 0

    for admin_id in recipients:
        try:
            await bot.send_document(
                admin_id,
                BufferedInputFile(data, filename=os.path.basename(zip_path)),
                caption=(
                    f"💾 {esc(ACADEMY_NAME)} bazasining zaxira nusxasi\n"
                    f"📅 {today:%d.%m.%Y}, hajmi: {size / 1024:.0f} KB"
                ),
                parse_mode="HTML"
            )
            sent += 1
        except Exception:
            logger.exception("Zaxira nusxa yuborilmadi: %s", admin_id)

    return {"path": zip_path, "size": size, "sent": sent}


# ---------------------------------------------------------------
# Kunlik ishlar va rejalashtirgich
# ---------------------------------------------------------------

async def run_daily_jobs(bot: Bot, today: date | None = None) -> dict:
    """Kunlik ishlarni ketma-ket bajaradi (biri xato bersa, qolganlari davom etadi)."""
    today = today or local_now().date()
    report = {}

    for name, job in (
        ("eslatmalar", lambda: send_payment_reminders(bot, today)),
        ("xulosa", lambda: send_admin_summaries(bot, today)),
        ("zaxira", lambda: send_backup(bot, today)),
    ):
        try:
            report[name] = await job()
        except Exception:
            logger.exception("Kunlik ish xato berdi: %s", name)
            report[name] = "xato"

    try:
        os.makedirs(os.path.dirname(MARKER_FILE), exist_ok=True)
        with open(MARKER_FILE, "w", encoding="utf-8") as file:
            file.write(today.isoformat())
    except OSError:
        logger.warning("Kunlik ish belgisi yozilmadi")

    logger.info("Kunlik ishlar bajarildi: %s", report)
    return report


def _last_run_date() -> str | None:
    try:
        with open(MARKER_FILE, encoding="utf-8") as file:
            return file.read().strip()
    except OSError:
        return None


def seconds_until_next_run(now: datetime) -> float:
    target = now.replace(
        hour=DAILY_JOBS_HOUR, minute=0, second=0, microsecond=0
    )

    if target <= now:
        target += timedelta(days=1)

    return (target - now).total_seconds()


async def _daily_loop(bot: Bot) -> None:
    now = local_now()

    # Bot belgilangan soatdan keyin ishga tushsa va bugun hali bajarilmagan bo'lsa
    if now.hour >= DAILY_JOBS_HOUR and _last_run_date() != now.date().isoformat():
        await run_daily_jobs(bot)

    while True:
        await asyncio.sleep(seconds_until_next_run(local_now()))

        try:
            await run_daily_jobs(bot)
        except Exception:
            logger.exception("Kunlik ishlar rejalashtirgichida xato")


def start_background_jobs(bot: Bot) -> asyncio.Task:
    """Fon vazifani ishga tushiradi. To'xtatish uchun task.cancel()."""
    logger.info(
        "Kunlik ishlar rejalashtirildi: har kuni soat %02d:00 (UTC%+d)",
        DAILY_JOBS_HOUR, TIMEZONE_OFFSET_HOURS
    )
    return asyncio.create_task(_daily_loop(bot))