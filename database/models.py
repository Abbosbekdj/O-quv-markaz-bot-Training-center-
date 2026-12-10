from datetime import datetime

from sqlalchemy import (
    BigInteger,
    Boolean,
    DateTime,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    pass


# ---------------------------------------------------------------
# Yo'nalishlar va kurslar
# ---------------------------------------------------------------

class CourseCategory(Base):
    __tablename__ = "course_categories"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(100), unique=True)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)

    # Ro'yxatdan o'tishda "kompyuter bilim darajasi" so'ralsinmi
    # (avval nom "IT" ekanligiga qarab tekshirilgan edi)
    ask_computer_level: Mapped[bool] = mapped_column(
        Boolean, default=False
    )


class Course(Base):
    __tablename__ = "courses"

    id: Mapped[int] = mapped_column(primary_key=True)
    category_id: Mapped[int | None] = mapped_column(
        ForeignKey("course_categories.id"),
        nullable=True,
        index=True,
    )
    name: Mapped[str] = mapped_column(String(150))
    description: Mapped[str] = mapped_column(Text)
    duration_months: Mapped[int] = mapped_column(Integer)
    monthly_price: Mapped[int] = mapped_column(Integer)
    level: Mapped[int] = mapped_column(Integer)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)

    # Kursga yozilish uchun bilim testi kerakmi
    requires_test: Mapped[bool] = mapped_column(Boolean, default=False)


# ---------------------------------------------------------------
# O'quvchilar, arizalar, yozilishlar
# ---------------------------------------------------------------

class Student(Base):
    __tablename__ = "students"

    id: Mapped[int] = mapped_column(primary_key=True)
    telegram_id: Mapped[int] = mapped_column(
        BigInteger, unique=True, index=True
    )
    full_name: Mapped[str] = mapped_column(String(200))
    phone: Mapped[str] = mapped_column(String(30))
    birth_date: Mapped[str | None] = mapped_column(
        String(20), nullable=True
    )
    region: Mapped[str | None] = mapped_column(
        String(150), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime, default=datetime.now
    )


class Application(Base):
    __tablename__ = "applications"

    id: Mapped[int] = mapped_column(primary_key=True)

    student_id: Mapped[int] = mapped_column(
        ForeignKey("students.id"), index=True
    )
    course_id: Mapped[int] = mapped_column(
        ForeignKey("courses.id"), index=True
    )

    preferred_time: Mapped[str | None] = mapped_column(
        String(100), nullable=True
    )
    computer_level: Mapped[str | None] = mapped_column(
        String(100), nullable=True
    )
    purpose: Mapped[str | None] = mapped_column(Text, nullable=True)

    # pending | approved | rejected | cancelled
    status: Mapped[str] = mapped_column(
        String(30), default="pending", index=True
    )

    # Rad etilgan bo'lsa, sababi
    reject_reason: Mapped[str | None] = mapped_column(
        Text, nullable=True
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime, default=datetime.now
    )


class Enrollment(Base):
    __tablename__ = "enrollments"

    id: Mapped[int] = mapped_column(primary_key=True)

    student_id: Mapped[int] = mapped_column(
        ForeignKey("students.id"), index=True
    )
    course_id: Mapped[int] = mapped_column(
        ForeignKey("courses.id"), index=True
    )
    group_id: Mapped[int | None] = mapped_column(
        ForeignKey("study_groups.id"), nullable=True, index=True
    )

    start_date: Mapped[str | None] = mapped_column(
        String(20), nullable=True
    )

    # active | completed | dropped
    status: Mapped[str] = mapped_column(
        String(30), default="active", index=True
    )

    # Kurs tugagan yoki o'quvchi chiqarilgan vaqt
    finished_at: Mapped[datetime | None] = mapped_column(
        DateTime, nullable=True
    )


# ---------------------------------------------------------------
# O'qituvchilar va guruhlar
# ---------------------------------------------------------------

class Teacher(Base):
    __tablename__ = "teachers"

    id: Mapped[int] = mapped_column(primary_key=True)
    full_name: Mapped[str] = mapped_column(String(200))
    phone: Mapped[str | None] = mapped_column(
        String(30), nullable=True
    )
    telegram_id: Mapped[int | None] = mapped_column(
        BigInteger, unique=True, nullable=True
    )
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)


class StudyGroup(Base):
    __tablename__ = "study_groups"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(100))
    course_id: Mapped[int] = mapped_column(
        ForeignKey("courses.id"), index=True
    )
    schedule: Mapped[str | None] = mapped_column(
        String(200), nullable=True
    )
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)

    # Guruhdagi o'quvchilarning maksimal soni (None — cheklanmagan)
    max_students: Mapped[int | None] = mapped_column(
        Integer, nullable=True
    )
    teacher_id: Mapped[int | None] = mapped_column(
        ForeignKey("teachers.id"), nullable=True, index=True
    )


class Attendance(Base):
    __tablename__ = "attendance"
    __table_args__ = (
        UniqueConstraint(
            "enrollment_id", "lesson_date",
            name="uq_attendance_enrollment_date",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    enrollment_id: Mapped[int] = mapped_column(
        ForeignKey("enrollments.id"), index=True
    )
    # ISO format: 2026-12-03
    lesson_date: Mapped[str] = mapped_column(String(20))
    present: Mapped[bool] = mapped_column(Boolean, default=True)


# ---------------------------------------------------------------
# To'lovlar
# ---------------------------------------------------------------

class Payment(Base):
    __tablename__ = "payments"
    __table_args__ = (
        UniqueConstraint(
            "enrollment_id", "payment_month",
            name="uq_payment_enrollment_month",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)

    enrollment_id: Mapped[int] = mapped_column(
        ForeignKey("enrollments.id"), index=True
    )

    amount: Mapped[int] = mapped_column(Integer)

    # "1-oy", "2-oy", ... (tartib raqami)
    payment_month: Mapped[str] = mapped_column(String(20))

    # To'lov muddati, ISO format (kechikishni aniqlash va eslatma uchun)
    due_date: Mapped[str | None] = mapped_column(
        String(20), nullable=True
    )

    # unpaid | paid
    status: Mapped[str] = mapped_column(
        String(30), default="unpaid", index=True
    )

    paid_at: Mapped[datetime | None] = mapped_column(
        DateTime, nullable=True
    )

    # naqd | karta | o'tkazma
    payment_method: Mapped[str | None] = mapped_column(
        String(30), nullable=True
    )

    # To'lovni tasdiqlagan administratorning Telegram ID si
    confirmed_by: Mapped[int | None] = mapped_column(
        BigInteger, nullable=True
    )

    # Eslatma yuborilgan sana (bir kunda ikki marta yubormaslik uchun)
    reminded_on: Mapped[str | None] = mapped_column(
        String(20), nullable=True
    )


# ---------------------------------------------------------------
# Bilim testi
# ---------------------------------------------------------------

class TestQuestion(Base):
    __tablename__ = "test_questions"

    id: Mapped[int] = mapped_column(primary_key=True)

    # Savol qaysi yo'nalish uchun (None — hamma uchun umumiy)
    category_id: Mapped[int | None] = mapped_column(
        ForeignKey("course_categories.id"),
        nullable=True,
        index=True,
    )

    question: Mapped[str] = mapped_column(Text)

    option_a: Mapped[str] = mapped_column(String(300))
    option_b: Mapped[str] = mapped_column(String(300))
    option_c: Mapped[str] = mapped_column(String(300))
    option_d: Mapped[str] = mapped_column(String(300))

    correct_option: Mapped[str] = mapped_column(String(1))

    is_active: Mapped[bool] = mapped_column(Boolean, default=True)


class TestResult(Base):
    """Testdan o'tgan va ro'yxatdan o'tgan o'quvchining natijasi."""

    __tablename__ = "test_results"

    id: Mapped[int] = mapped_column(primary_key=True)

    student_id: Mapped[int] = mapped_column(
        ForeignKey("students.id"), index=True
    )

    score: Mapped[int] = mapped_column(Integer)
    total_questions: Mapped[int] = mapped_column(Integer)
    passed: Mapped[bool] = mapped_column(Boolean)

    completed_at: Mapped[datetime] = mapped_column(
        DateTime, default=datetime.now
    )


class TestAttempt(Base):
    """
    Har bir test urinishi (o'tmaganlar ham).
    Foydalanuvchi hali ro'yxatdan o'tmagan bo'lishi mumkin,
    shuning uchun student_id emas, telegram_id saqlanadi.
    """

    __tablename__ = "test_attempts"

    id: Mapped[int] = mapped_column(primary_key=True)

    telegram_id: Mapped[int] = mapped_column(
        BigInteger, index=True
    )
    course_id: Mapped[int | None] = mapped_column(
        ForeignKey("courses.id"), nullable=True
    )

    score: Mapped[int] = mapped_column(Integer)
    total_questions: Mapped[int] = mapped_column(Integer)
    passed: Mapped[bool] = mapped_column(Boolean)

    created_at: Mapped[datetime] = mapped_column(
        DateTime, default=datetime.now
    )


# ---------------------------------------------------------------
# Yo'nalish menejerlari
# ---------------------------------------------------------------

class CategoryManager(Base):
    """
    Faqat o'z yo'nalishini boshqaradigan administrator.
    Bosh administratorlar .env dagi ADMIN_IDS orqali aniqlanadi.
    """

    __tablename__ = "category_managers"
    __table_args__ = (
        UniqueConstraint(
            "telegram_id", "category_id",
            name="uq_manager_telegram_category",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    telegram_id: Mapped[int] = mapped_column(BigInteger, index=True)
    category_id: Mapped[int] = mapped_column(
        ForeignKey("course_categories.id"), index=True
    )
    full_name: Mapped[str | None] = mapped_column(
        String(200), nullable=True
    )