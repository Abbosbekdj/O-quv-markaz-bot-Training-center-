import logging
from datetime import date

from sqlalchemy import event
from sqlalchemy.ext.asyncio import (
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from config import DATABASE_URL
from database.models import Base
from services.dates import payment_due_date

logger = logging.getLogger(__name__)

engine = create_async_engine(DATABASE_URL, echo=False)


@event.listens_for(engine.sync_engine, "connect")
def _sqlite_pragmas(dbapi_connection, connection_record):
    """Har bir ulanishda SQLite sozlamalarini yoqish."""
    cursor = dbapi_connection.cursor()
    cursor.execute("PRAGMA foreign_keys=ON")
    cursor.execute("PRAGMA busy_timeout=5000")
    cursor.close()


async_session = async_sessionmaker(
    engine,
    class_=AsyncSession,
    expire_on_commit=False,
)


async def _column_exists(conn, table: str, column: str) -> bool:
    result = await conn.exec_driver_sql(f"PRAGMA table_info({table})")
    return column in [row[1] for row in result.fetchall()]


async def _add_column_if_missing(
    conn, table: str, column: str, ddl: str
) -> bool:
    """
    Ustun yo'q bo'lsa qo'shadi.
    Ustun hozir qo'shilgan bo'lsa True qaytaradi (bir martalik
    ma'lumot o'tkazishlar uchun).
    """
    if await _column_exists(conn, table, column):
        return False

    await conn.exec_driver_sql(
        f"ALTER TABLE {table} ADD COLUMN {column} {ddl}"
    )
    logger.info("Migratsiya: %s.%s ustuni qo'shildi", table, column)
    return True


# (jadval, ustun) — tez-tez qidiriladigan ustunlar uchun indekslar.
# Nomlar SQLAlchemy'ning avtomatik nomi (ix_<jadval>_<ustun>) bilan bir xil.
INDEXES = [
    ("courses", "category_id"),
    ("applications", "student_id"),
    ("applications", "course_id"),
    ("applications", "status"),
    ("enrollments", "student_id"),
    ("enrollments", "course_id"),
    ("enrollments", "group_id"),
    ("enrollments", "status"),
    ("study_groups", "course_id"),
    ("study_groups", "teacher_id"),
    ("payments", "enrollment_id"),
    ("payments", "status"),
    ("test_questions", "category_id"),
    ("test_results", "student_id"),
]


async def _create_indexes(conn):
    for table, column in INDEXES:
        await conn.exec_driver_sql(
            f"CREATE INDEX IF NOT EXISTS ix_{table}_{column} "
            f"ON {table}({column})"
        )


async def _create_unique_indexes(conn):
    """
    Takroriy yozuvlarning oldini oluvchi unique indekslar.
    Bazada allaqachon takroriy ma'lumot bo'lsa, indeks yaratilmaydi
    va ogohlantirish chiqadi (bot ishlashda davom etadi).
    """
    statements = {
        # Bir vaqtda bir kursga faqat bitta faol yozilish
        "uq_enrollment_active": (
            "CREATE UNIQUE INDEX IF NOT EXISTS uq_enrollment_active "
            "ON enrollments(student_id, course_id) "
            "WHERE status = 'active'"
        ),
        # Bir yozilish uchun bir oy ikki marta yaratilmasin
        "uq_payment_enrollment_month": (
            "CREATE UNIQUE INDEX IF NOT EXISTS "
            "uq_payment_enrollment_month "
            "ON payments(enrollment_id, payment_month)"
        ),
    }

    for name, sql in statements.items():
        try:
            await conn.exec_driver_sql(sql)
        except Exception as error:
            logger.warning(
                "Unique indeks %s yaratilmadi (bazada takroriy "
                "yozuvlar bor): %s", name, error
            )


async def _backfill_payment_due_dates(conn):
    """
    Eski to'lovlar uchun due_date ni hisoblash (bir martalik).
    Hisob: boshlanish sanasi + (oy raqami - 1) oy.
    Boshlanish sanasi noma'lum yozilishlar o'tkazib yuboriladi.
    """
    result = await conn.exec_driver_sql(
        """
        SELECT p.id, p.payment_month, e.start_date
        FROM payments p
        JOIN enrollments e ON e.id = p.enrollment_id
        WHERE p.due_date IS NULL AND e.start_date IS NOT NULL
        """
    )

    for payment_id, payment_month, start_date in result.fetchall():
        try:
            month_number = int(payment_month.split("-")[0])
            due = payment_due_date(
                date.fromisoformat(start_date), month_number
            )
        except (ValueError, AttributeError):
            continue

        await conn.exec_driver_sql(
            "UPDATE payments SET due_date = ? WHERE id = ?",
            (due.isoformat(), payment_id),
        )


async def init_db():
    async with engine.begin() as conn:

        # 1. Yangi jadvallarni yaratish (mavjudlariga tegmaydi)
        await conn.run_sync(Base.metadata.create_all)

        # 2. Mavjud jadvallarga yangi ustunlar qo'shish
        added_ask_level = await _add_column_if_missing(
            conn, "course_categories", "ask_computer_level",
            "BOOLEAN DEFAULT 0",
        )
        added_requires_test = await _add_column_if_missing(
            conn, "courses", "requires_test", "BOOLEAN DEFAULT 0",
        )
        added_question_category = await _add_column_if_missing(
            conn, "test_questions", "category_id",
            "INTEGER REFERENCES course_categories(id)",
        )
        await _add_column_if_missing(
            conn, "applications", "reject_reason", "TEXT",
        )
        await _add_column_if_missing(
            conn, "enrollments", "finished_at", "DATETIME",
        )
        await _add_column_if_missing(
            conn, "study_groups", "max_students", "INTEGER",
        )
        await _add_column_if_missing(
            conn, "study_groups", "teacher_id",
            "INTEGER REFERENCES teachers(id)",
        )
        added_due_date = await _add_column_if_missing(
            conn, "payments", "due_date", "VARCHAR(20)",
        )
        await _add_column_if_missing(
            conn, "payments", "payment_method", "VARCHAR(30)",
        )
        await _add_column_if_missing(
            conn, "payments", "confirmed_by", "BIGINT",
        )
        await _add_column_if_missing(
            conn, "payments", "reminded_on", "VARCHAR(20)",
        )

        # 3. Bir martalik ma'lumot o'tkazish.
        #    Faqat ustun hozir qo'shilgan bo'lsa bajariladi, shunda
        #    administrator keyin o'zgartirgan qiymatlar qayta
        #    yozilib ketmaydi.
        it_result = await conn.exec_driver_sql(
            "SELECT id FROM course_categories "
            "WHERE lower(name) = 'it' LIMIT 1"
        )
        it_row = it_result.first()
        it_id = it_row[0] if it_row else None

        if it_id is not None:
            if added_ask_level:
                await conn.exec_driver_sql(
                    "UPDATE course_categories "
                    "SET ask_computer_level = 1 WHERE id = ?",
                    (it_id,),
                )

            if added_requires_test:
                # Hozirgi test savollari IT uchun, shuning uchun
                # faqat IT ning 2-bosqich kurslari test talab qiladi
                await conn.exec_driver_sql(
                    "UPDATE courses SET requires_test = 1 "
                    "WHERE level = 2 AND category_id = ?",
                    (it_id,),
                )

            if added_question_category:
                await conn.exec_driver_sql(
                    "UPDATE test_questions SET category_id = ? "
                    "WHERE category_id IS NULL",
                    (it_id,),
                )

        if added_due_date:
            await _backfill_payment_due_dates(conn)

        # 4. Indekslar va unique cheklovlar
        await _create_indexes(conn)
        await _create_unique_indexes(conn)