
import os

from dotenv import load_dotenv

load_dotenv(override=True)


def _get_int_list(name: str) -> list[int]:
    """.env dagi vergul bilan ajratilgan ID larni ro'yxatga aylantiradi."""
    result = []

    for item in os.getenv(name, "").split(","):
        item = item.strip()

        if not item:
            continue

        try:
            result.append(int(item))
        except ValueError:
            raise ValueError(
                f"{name} ichida noto'g'ri qiymat: '{item}'. "
                "Faqat raqamlar vergul bilan ajratilgan bo'lishi kerak."
            )

    return result


def _get_int(name: str, default: int) -> int:
    value = os.getenv(name)

    if value is None or not value.strip():
        return default

    try:
        return int(value)
    except ValueError:
        raise ValueError(f"{name} butun son bo'lishi kerak: '{value}'")


# ---------- Asosiy sozlamalar ----------

BOT_TOKEN = os.getenv("BOT_TOKEN")

if not BOT_TOKEN:
    raise ValueError("BOT_TOKEN .env faylida ko'rsatilmagan!")

# Markaz nomi: barcha matnlarda shu nom ishlatiladi
ACADEMY_NAME = os.getenv("ACADEMY_NAME", "O'quv Markaz")

# Bosh administratorlar (barcha yo'nalishlarga to'liq huquq)
ADMIN_IDS = _get_int_list("ADMIN_IDS")

# Aloqa ma'lumotlari
ADMIN_PHONE = os.getenv("ADMIN_PHONE", "")
ADMIN_USERNAME = os.getenv("ADMIN_USERNAME", "")
ACADEMY_ADDRESS = os.getenv("ACADEMY_ADDRESS", "")

# ---------- Ma'lumotlar bazasi ----------

DATABASE_URL = os.getenv(
    "DATABASE_URL",
    "sqlite+aiosqlite:///it_academy.db"
)

# Zaxira nusxa uchun: SQLite fayl yo'li (DATABASE_URL bilan mos bo'lishi kerak)
DATABASE_FILE = os.getenv("DATABASE_FILE", "it_academy.db")

# ---------- Bilim testi ----------

TEST_DURATION = _get_int("TEST_DURATION_MINUTES", 15) * 60
TEST_TOTAL_QUESTIONS = _get_int("TEST_TOTAL_QUESTIONS", 15)
TEST_PASS_SCORE = _get_int("TEST_PASS_SCORE", 11)

# Test muvaffaqiyatsiz tugasa, qayta urinish uchun kutish (soat)
TEST_RETRY_HOURS = _get_int("TEST_RETRY_HOURS", 24)

# ---------- Eslatmalar va zaxira ----------

# To'lov muddatiga necha kun qolganda eslatma yuborish
PAYMENT_REMINDER_DAYS = _get_int("PAYMENT_REMINDER_DAYS", 3)

# Eslatma va zaxira nusxa yuboriladigan soat (Toshkent vaqti)
DAILY_JOBS_HOUR = _get_int("DAILY_JOBS_HOUR", 9)

# Vaqt mintaqasi (O'zbekiston: UTC+5, yozgi vaqt yo'q)
TIMEZONE_OFFSET_HOURS = _get_int("TIMEZONE_OFFSET_HOURS", 5)

# Bir to'lov haqida qayta eslatma orasidagi kunlar
REMINDER_REPEAT_DAYS = _get_int("REMINDER_REPEAT_DAYS", 3)

# Serverda nechta so'nggi zaxira nusxa saqlanadi
BACKUP_KEEP = _get_int("BACKUP_KEEP", 14)