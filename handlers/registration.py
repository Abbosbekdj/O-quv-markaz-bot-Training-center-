import logging
from datetime import date, datetime

from aiogram import F, Router
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message, ReplyKeyboardRemove
from sqlalchemy import select

from config import ACADEMY_NAME
from database.db import async_session
from database.models import (
    Application,
    Course,
    CourseCategory,
    Enrollment,
    Student,
    TestResult,
)
from handlers.courses import get_categories_with_courses
from handlers.tests import begin_test
from keyboards.registration import (
    computer_level_keyboard,
    confirmation_keyboard,
    consent_keyboard,
    phone_request_keyboard,
    preferred_time_keyboard,
    registration_categories_keyboard,
    registration_courses_keyboard,
)
from services.admins import get_admin_ids
from services.menus import menu_for
from services.text import esc
from states.registration import RegistrationStates

logger = logging.getLogger(__name__)

router = Router()

CATEGORIES_TEXT = (
    "📝 <b>Ro'yxatdan o'tish</b>\n\n"
    "📂 Avval o'zingizga kerakli yo'nalishni tanlang:"
)


# ---------------------------------------------------------------
# Yo'nalish va kursni tanlash
# ---------------------------------------------------------------

# Ro'yxatdan o'tish tugmasi bosilganda
@router.message(F.text == "📝 Ro'yxatdan o'tish")
async def start_registration(message: Message, state: FSMContext):
    categories = await get_categories_with_courses()

    if not categories:
        await message.answer(
            "Hozircha ro'yxatdan o'tish uchun faol kurslar mavjud emas."
        )
        return

    await state.clear()
    await state.set_state(RegistrationStates.choosing_category)

    await message.answer(
        CATEGORIES_TEXT,
        reply_markup=registration_categories_keyboard(categories)
    )


# Kurslardan yo'nalishlarga qaytish
@router.callback_query(
    RegistrationStates.choosing_course,
    F.data == "register_back"
)
async def back_to_categories(callback: CallbackQuery, state: FSMContext):
    categories = await get_categories_with_courses()

    if not categories:
        await callback.message.edit_text(
            "Hozircha ro'yxatdan o'tish uchun faol kurslar mavjud emas."
        )
        await state.clear()
        await callback.answer()
        return

    await state.set_state(RegistrationStates.choosing_category)

    await callback.message.edit_text(
        CATEGORIES_TEXT,
        reply_markup=registration_categories_keyboard(categories)
    )
    await callback.answer()


# Inline tugma orqali bekor qilish
@router.callback_query(
    RegistrationStates.choosing_category,
    F.data == "register_cancel"
)
@router.callback_query(
    RegistrationStates.choosing_course,
    F.data == "register_cancel"
)
async def cancel_by_button(callback: CallbackQuery, state: FSMContext):
    await state.clear()

    await callback.message.edit_text(
        "Ro'yxatdan o'tish bekor qilindi.\n"
        "Qaytadan boshlash uchun «📝 Ro'yxatdan o'tish» tugmasini bosing."
    )
    await callback.answer()


# /cancel: istalgan bosqichda
@router.message(Command("cancel"))
async def cancel_command(message: Message, state: FSMContext):
    if await state.get_state() is None:
        await message.answer("Bekor qilinadigan jarayon yo'q.")
        return

    await state.clear()

    await message.answer(
        "Jarayon bekor qilindi.",
        reply_markup=menu_for(message.from_user.id)
    )


# Foydalanuvchi yo'nalishni tanlaganda
@router.callback_query(
    RegistrationStates.choosing_category,
    F.data.startswith("register_category:")
)
async def select_category(callback: CallbackQuery, state: FSMContext):
    category_id = int(callback.data.split(":")[1])

    async with async_session() as session:
        category = await session.get(CourseCategory, category_id)

        if category is None or not category.is_active:
            await callback.answer(
                "Bu yo'nalish mavjud emas yoki faol emas.",
                show_alert=True
            )
            return

        result = await session.execute(
            select(Course)
            .where(
                Course.category_id == category_id,
                Course.is_active == True
            )
            .order_by(Course.level, Course.name)
        )
        courses = result.scalars().all()

    if not courses:
        await callback.answer(
            "Bu yo'nalishda hozircha faol kurs mavjud emas.",
            show_alert=True
        )
        return

    await state.update_data(
        category_id=category_id,
        category_name=category.name
    )
    await state.set_state(RegistrationStates.choosing_course)

    await callback.message.edit_text(
        f"📂 Tanlangan yo'nalish: <b>{esc(category.name)}</b>\n\n"
        "📚 Endi quyidagi kurslardan birini tanlang:",
        reply_markup=registration_courses_keyboard(courses)
    )
    await callback.answer()


# Foydalanuvchi kursni tanlaganda
@router.callback_query(
    RegistrationStates.choosing_course,
    F.data.startswith("register_course:")
)
async def select_course(callback: CallbackQuery, state: FSMContext):
    course_id = int(callback.data.split(":")[1])
    data = await state.get_data()

    async with async_session() as session:
        course = await session.get(Course, course_id)

        if (
            course is None
            or not course.is_active
            or course.category_id != data.get("category_id")
        ):
            await callback.answer(
                "Bu kurs hozir mavjud emas.",
                show_alert=True
            )
            return

        result = await session.execute(
            select(Student).where(
                Student.telegram_id == callback.from_user.id
            )
        )
        student = result.scalar_one_or_none()

        pending_id = None
        is_enrolled = False
        is_graduate = False

        if student is not None:
            # Shu kursga ariza allaqachon yuborilganmi
            result = await session.execute(
                select(Application.id).where(
                    Application.student_id == student.id,
                    Application.course_id == course.id,
                    Application.status == "pending"
                ).limit(1)
            )
            pending_id = result.scalar_one_or_none()

            # Shu kursda hozir o'qiyaptimi
            result = await session.execute(
                select(Enrollment.id).where(
                    Enrollment.student_id == student.id,
                    Enrollment.course_id == course.id,
                    Enrollment.status == "active"
                ).limit(1)
            )
            is_enrolled = result.scalar_one_or_none() is not None

            # Shu yo'nalishning quyi bosqich kursini tugatganmi
            if course.requires_test:
                result = await session.execute(
                    select(Enrollment.id)
                    .join(Course, Enrollment.course_id == Course.id)
                    .where(
                        Enrollment.student_id == student.id,
                        Enrollment.status == "completed",
                        Course.category_id == course.category_id,
                        Course.level < course.level
                    )
                    .limit(1)
                )
                is_graduate = result.scalar_one_or_none() is not None

    course_name = course.name

    if pending_id is not None:
        await state.clear()
        await callback.message.edit_text(
            f"ℹ️ <b>{esc(course_name)}</b> kursiga arizangiz allaqachon "
            f"yuborilgan (#{pending_id}) va ko'rib chiqilmoqda.\n\n"
            "Holatini «🔎 Ariza holati» bo'limidan ko'rishingiz mumkin."
        )
        await callback.answer()
        return

    if is_enrolled:
        await state.clear()
        await callback.message.edit_text(
            f"ℹ️ Siz <b>{esc(course_name)}</b> kursida hozir "
            "o'qiyapsiz. Qayta ariza yuborish shart emas."
        )
        await callback.answer()
        return

    await state.update_data(course_id=course.id, course_name=course_name)

    # Test talab qilinadigan kurs
    if course.requires_test:
        if not is_graduate:
            await callback.message.edit_text(
                f"✅ Siz <b>{esc(course_name)}</b> kursini tanladingiz.\n\n"
                "Ushbu kursga yozilish uchun bilim testidan "
                "muvaffaqiyatli o'tishingiz kerak.\n\n"
                "🧪 Test boshlanmoqda..."
            )
            await callback.answer()
            await begin_test(
                callback.message,
                state,
                user_id=callback.from_user.id
            )
            return

        await callback.message.edit_text(
            "🎓 Siz quyi bosqich kursi bitiruvchisisiz!\n\n"
            f"✅ <b>{esc(course_name)}</b> kursiga testsiz "
            "ro'yxatdan o'tishingiz mumkin."
        )

    else:
        await callback.message.edit_text(
            f"✅ Siz <b>{esc(course_name)}</b> kursini tanladingiz."
        )

    await state.set_state(RegistrationStates.full_name)

    await callback.message.answer(
        "Endi ro'yxatdan o'tishni boshlaymiz.\n\n"
        "👤 Iltimos, F.I.Sh.ingizni to'liq kiriting:"
    )
    await callback.answer()


# ---------------------------------------------------------------
# Shaxsiy ma'lumotlar
# ---------------------------------------------------------------

# F.I.Sh.ni qabul qilish
@router.message(RegistrationStates.full_name)
async def get_full_name(message: Message, state: FSMContext):
    full_name = message.text.strip() if message.text else ""

    if len(full_name.split()) < 2:
        await message.answer(
            "❗ Iltimos, ism va familiyangizni to'liq kiriting.\n"
            "Masalan: Ali Valiyev"
        )
        return

    if len(full_name) > 200:
        await message.answer(
            "F.I.Sh. juda uzun. Iltimos, qayta kiriting."
        )
        return

    await state.update_data(full_name=full_name)
    await state.set_state(RegistrationStates.phone)

    await message.answer(
        f"✅ F.I.Sh. qabul qilindi: <b>{esc(full_name)}</b>\n\n"
        "📱 Endi telefon raqamingizni yuboring.\n"
        "Quyidagi tugmani bosing:",
        reply_markup=phone_request_keyboard()
    )


# Telefon raqamini Telegram kontakt orqali qabul qilish
@router.message(RegistrationStates.phone, F.contact)
async def get_phone(message: Message, state: FSMContext):
    contact = message.contact

    if contact.user_id != message.from_user.id:
        await message.answer(
            "❗ Iltimos, o'zingizning telefon raqamingizni yuboring."
        )
        return

    phone = contact.phone_number

    await state.update_data(phone=phone)
    await state.set_state(RegistrationStates.birth_date)

    await message.answer(
        f"✅ Telefon raqamingiz qabul qilindi: {esc(phone)}\n\n"
        "🎂 Tug'ilgan sanangizni kiriting.\n"
        "Masalan: 15.08.1998",
        reply_markup=ReplyKeyboardRemove()
    )


# Kontakt yuborilmasa, foydalanuvchiga eslatish
@router.message(RegistrationStates.phone)
async def phone_reminder(message: Message):
    await message.answer(
        "📱 Iltimos, telefon raqamingizni "
        "pastdagi tugma orqali yuboring.",
        reply_markup=phone_request_keyboard()
    )


# Tug'ilgan sanani qabul qilish
@router.message(RegistrationStates.birth_date)
async def get_birth_date(message: Message, state: FSMContext):
    birth_date = message.text.strip() if message.text else ""

    try:
        parsed_date = datetime.strptime(birth_date, "%d.%m.%Y").date()
    except ValueError:
        await message.answer(
            "❗ Sana noto'g'ri kiritildi.\n"
            "Kun.Oy.Yil formatida kiriting.\n"
            "Masalan: 15.08.1998"
        )
        return

    if parsed_date > date.today():
        await message.answer(
            "❗ Tug'ilgan sana kelajakda bo'lishi mumkin emas.\n"
            "Masalan: 15.08.1998"
        )
        return

    if parsed_date.year < 1920:
        await message.answer(
            "❗ Tug'ilgan yilni tekshirib, qayta kiriting.\n"
            "Masalan: 15.08.1998"
        )
        return

    await state.update_data(birth_date=parsed_date.isoformat())
    await state.set_state(RegistrationStates.region)

    await message.answer(
        "✅ Tug'ilgan sanangiz qabul qilindi.\n\n"
        "📍 Qaysi viloyat yoki tumanda yashaysiz?\n"
        "Masalan: Andijon viloyati, Oltinko'l tumani."
    )


# Hududni qabul qilish
@router.message(RegistrationStates.region)
async def get_region(message: Message, state: FSMContext):
    region = message.text.strip() if message.text else ""

    if len(region) < 3:
        await message.answer(
            "❗ Iltimos, yashash hududingizni to'liqroq kiriting."
        )
        return

    if len(region) > 150:
        await message.answer("Hudud nomi juda uzun. Qayta kiriting.")
        return

    await state.update_data(region=region)
    await state.set_state(RegistrationStates.preferred_time)

    await message.answer(
        "✅ Hududingiz qabul qilindi.\n\n"
        "📅 Sizga qaysi vaqtda darsga qatnashish qulay?",
        reply_markup=preferred_time_keyboard()
    )


# Qulay dars vaqtini qabul qilish
@router.message(RegistrationStates.preferred_time)
async def get_preferred_time(message: Message, state: FSMContext):
    available_times = {
        "🌅 Ertalab (08:00–12:00)",
        "☀️ Kunduzi (13:00–16:00)",
        "🌙 Kechki payt (17:00–20:00)"
    }

    if message.text not in available_times:
        await message.answer(
            "Iltimos, quyidagi tugmalardan birini tanlang.",
            reply_markup=preferred_time_keyboard()
        )
        return

    await state.update_data(preferred_time=message.text)

    data = await state.get_data()

    async with async_session() as session:
        category = await session.get(
            CourseCategory, data.get("category_id")
        )

    if category is None:
        await message.answer(
            "Yo'nalish aniqlanmadi. Iltimos, qaytadan ro'yxatdan o'ting.",
            reply_markup=menu_for(message.from_user.id)
        )
        await state.clear()
        return

    # Kompyuter bilim darajasi faqat shuni talab qiladigan yo'nalishda
    if category.ask_computer_level:
        await state.set_state(RegistrationStates.computer_level)

        await message.answer(
            "✅ Dars vaqti saqlandi.\n\n"
            "💻 Kompyuter bilan ishlash darajangiz qanday?",
            reply_markup=computer_level_keyboard()
        )
        return

    await state.update_data(computer_level=None)
    await state.set_state(RegistrationStates.purpose)

    await message.answer(
        "✅ Dars vaqti saqlandi.\n\n"
        "🎯 Ushbu kursga yozilishdan maqsadingiz nima?\n"
        "Masalan: bilimni oshirish, imtihonga tayyorlanish "
        "yoki yangi kasb o'rganish.\n\n"
        "Maqsadingizni qisqacha yozing:",
        reply_markup=ReplyKeyboardRemove()
    )


# Kompyuter bilim darajasini qabul qilish
@router.message(RegistrationStates.computer_level)
async def get_computer_level(message: Message, state: FSMContext):
    levels = {
        "🔰 Boshlang'ich",
        "📗 O'rtacha",
        "💻 Yaxshi",
        "🚀 Professional"
    }

    if message.text not in levels:
        await message.answer(
            "Iltimos, bilim darajangizni tugmalardan tanlang.",
            reply_markup=computer_level_keyboard()
        )
        return

    await state.update_data(computer_level=message.text)
    await state.set_state(RegistrationStates.purpose)

    await message.answer(
        "✅ Bilim darajangiz qabul qilindi.\n\n"
        "🎯 Ushbu kursga yozilishdan maqsadingiz nima?\n"
        "Masalan: kompyuter savodxonligini oshirish, "
        "dasturlashni o'rganish yoki ish topish.\n\n"
        "Maqsadingizni qisqacha yozing:",
        reply_markup=ReplyKeyboardRemove()
    )


# Kursga yozilish maqsadini qabul qilish
@router.message(RegistrationStates.purpose)
async def get_purpose(message: Message, state: FSMContext):
    purpose = message.text.strip() if message.text else ""

    if len(purpose) < 5:
        await message.answer(
            "Iltimos, maqsadingizni biroz batafsilroq yozing."
        )
        return

    if len(purpose) > 1000:
        await message.answer(
            "Javobingiz juda uzun. Iltimos, qisqaroq yozing."
        )
        return

    await state.update_data(purpose=purpose)
    await state.set_state(RegistrationStates.consent)

    await message.answer(
        "🔐 <b>Shaxsiy ma'lumotlardan foydalanishga rozilik</b>\n\n"
        "Ro'yxatdan o'tish davomida sizdan F.I.Sh., "
        "telefon raqami, tug'ilgan sana va yashash hududingiz "
        "kabi ma'lumotlar olinadi.\n\n"
        f"Ushbu ma'lumotlar {esc(ACADEMY_NAME)} tomonidan "
        "ro'yxatdan o'tish, arizangizni ko'rib chiqish "
        "va ta'lim jarayonini tashkil etish maqsadida "
        "ishlatiladi.\n\n"
        "Ma'lumotlaringizdan shu maqsadlarda foydalanishga "
        "rozimisiz?",
        reply_markup=consent_keyboard()
    )


# Rozilikni qabul qilish
@router.message(RegistrationStates.consent)
async def get_consent(message: Message, state: FSMContext):
    if message.text == "❌ Rozi emasman":
        await state.clear()
        await message.answer(
            "Ro'yxatdan o'tish bekor qilindi. "
            "Davom etish uchun rozilik berishingiz kerak.",
            reply_markup=menu_for(message.from_user.id)
        )
        return

    if message.text != "✅ Roziman":
        await message.answer(
            "Iltimos, rozilik bo'yicha tugmalardan birini tanlang.",
            reply_markup=consent_keyboard()
        )
        return

    await state.update_data(consent=True)
    await state.set_state(RegistrationStates.confirmation)

    data = await state.get_data()

    summary = (
        "📋 <b>Ro'yxatdan o'tish ma'lumotlari</b>\n\n"
        f"🎓 Kurs: {esc(data.get('course_name'))}\n"
        f"👤 F.I.Sh.: {esc(data['full_name'])}\n"
        f"📱 Telefon: {esc(data['phone'])}\n"
        f"🎂 Tug'ilgan sana: {esc(data['birth_date'])}\n"
        f"📍 Hudud: {esc(data['region'])}\n"
        f"📅 Dars vaqti: {esc(data['preferred_time'])}\n"
        + (
            f"💻 Kompyuter bilim darajasi: "
            f"{esc(data['computer_level'])}\n"
            if data.get("computer_level")
            else ""
        )
        + f"🎯 Maqsad: {esc(data['purpose'])}\n\n"
        "Ma'lumotlaringizni tekshiring. "
        "Barchasi to'g'rimi?"
    )

    await message.answer(summary, reply_markup=confirmation_keyboard())


# ---------------------------------------------------------------
# Arizani saqlash
# ---------------------------------------------------------------

REQUIRED_KEYS = (
    "course_id",
    "full_name",
    "phone",
    "birth_date",
    "region",
    "preferred_time",
    "purpose",
)


@router.message(
    RegistrationStates.confirmation,
    F.text == "✅ Arizani tasdiqlash"
)
async def confirm_registration(message: Message, state: FSMContext):
    data = await state.get_data()
    telegram_id = message.from_user.id
    menu = menu_for(telegram_id)

    if any(key not in data for key in REQUIRED_KEYS):
        await state.clear()
        await message.answer(
            "Ma'lumotlar to'liq emas. Iltimos, ro'yxatdan "
            "qaytadan o'ting.",
            reply_markup=menu
        )
        return

    try:
        async with async_session() as session:

            # 1. Tanlangan kursni tekshirish
            course = await session.get(Course, data["course_id"])

            if course is None or not course.is_active:
                await state.clear()
                await message.answer(
                    "❌ Tanlangan kurs topilmadi. "
                    "Iltimos, qaytadan ro'yxatdan o'ting.",
                    reply_markup=menu
                )
                return

            # 2. Talabani Telegram ID orqali qidirish yoki yaratish
            result = await session.execute(
                select(Student).where(
                    Student.telegram_id == telegram_id
                )
            )
            student = result.scalar_one_or_none()

            if student is None:
                student = Student(
                    telegram_id=telegram_id,
                    full_name=data["full_name"],
                    phone=data["phone"],
                    birth_date=data["birth_date"],
                    region=data["region"]
                )
                session.add(student)
            else:
                student.full_name = data["full_name"]
                student.phone = data["phone"]
                student.birth_date = data["birth_date"]
                student.region = data["region"]

            await session.flush()

            # 3. Takroriy arizani tekshirish
            result = await session.execute(
                select(Application.id).where(
                    Application.student_id == student.id,
                    Application.course_id == course.id,
                    Application.status == "pending"
                ).limit(1)
            )
            existing_id = result.scalar_one_or_none()

            if existing_id is not None:
                await session.rollback()
                await state.clear()
                await message.answer(
                    f"ℹ️ Bu kursga arizangiz allaqachon yuborilgan "
                    f"(#{existing_id}) va ko'rib chiqilmoqda.",
                    reply_markup=menu
                )
                return

            # 4. Yangi ariza
            application = Application(
                student_id=student.id,
                course_id=course.id,
                preferred_time=data["preferred_time"],
                computer_level=data.get("computer_level"),
                purpose=data["purpose"],
                status="pending"
            )
            session.add(application)

            # 5. Test topshirgan bo'lsa, natijani saqlash
            if "test_passed" in data:
                session.add(
                    TestResult(
                        student_id=student.id,
                        score=data["test_score"],
                        total_questions=data["test_total"],
                        passed=data["test_passed"]
                    )
                )

            await session.commit()

            application_id = application.id
            course_name = course.name
            category_id = course.category_id

    except Exception:
        logger.exception("Arizani saqlashda xatolik")

        await message.answer(
            "❌ Arizani saqlashda xatolik yuz berdi. "
            "Iltimos, qayta urinib ko'ring."
        )
        return

    await state.clear()

    # 6. Administratorlarga xabar
    admin_text = (
        "🆕 <b>Yangi ariza!</b>\n\n"
        f"🆔 Ariza raqami: #{application_id}\n"
        f"📂 Yo'nalish: {esc(data.get('category_name'))}\n"
        f"🎓 Kurs: {esc(course_name)}\n"
        f"👤 F.I.Sh.: {esc(data['full_name'])}\n"
        f"📱 Telefon: {esc(data['phone'])}\n"
        f"🎂 Tug'ilgan sana: {esc(data['birth_date'])}\n"
        f"📍 Hudud: {esc(data['region'])}\n"
        f"📅 Dars vaqti: {esc(data['preferred_time'])}\n"
        + (
            f"💻 Kompyuter bilim darajasi: "
            f"{esc(data['computer_level'])}\n"
            if data.get("computer_level")
            else ""
        )
        + (
            f"🧪 Test: {data['test_score']}/{data['test_total']}\n"
            if "test_passed" in data
            else ""
        )
        + f"🎯 Maqsad: {esc(data['purpose'])}\n\n"
        "📌 Holati: Ko'rib chiqilmoqda"
    )

    for admin_id in await get_admin_ids(category_id):
        try:
            await message.bot.send_message(
                chat_id=admin_id,
                text=admin_text
            )
        except Exception:
            logger.exception(
                "Adminga xabar yuborishda xatolik: %s", admin_id
            )

    # 7. Foydalanuvchiga tasdiq xabari (asosiy menyu qaytariladi)
    await message.answer(
        "🎉 <b>Arizangiz muvaffaqiyatli qabul qilindi!</b>\n\n"
        f"🆔 Ariza raqamingiz: <b>#{application_id}</b>\n"
        f"🎓 Kurs: {esc(course_name)}\n\n"
        "Arizangiz administrator tomonidan ko'rib chiqiladi. "
        "Natijasi bo'yicha sizga xabar beramiz.\n\n"
        f"{esc(ACADEMY_NAME)}ni tanlaganingiz uchun rahmat! ❤️",
        reply_markup=menu
    )


# Qayta ro'yxatdan o'tishni boshlash
@router.message(
    RegistrationStates.confirmation,
    F.text == "✏️ Ma'lumotlarni qayta kiritish"
)
async def restart_registration(message: Message, state: FSMContext):
    await state.clear()

    await message.answer(
        "Ro'yxatdan o'tishni qaytadan boshlaymiz.",
        reply_markup=ReplyKeyboardRemove()
    )

    await start_registration(message, state)


# Ro'yxatdan o'tishni bekor qilish
@router.message(
    RegistrationStates.confirmation,
    F.text == "❌ Bekor qilish"
)
async def cancel_registration(message: Message, state: FSMContext):
    await state.clear()

    await message.answer(
        "Ro'yxatdan o'tish bekor qilindi.",
        reply_markup=menu_for(message.from_user.id)
    )