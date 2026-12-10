from aiogram.fsm.state import State, StatesGroup


class AdminGroupStates(StatesGroup):
    group_name = State()
    group_course = State()
    group_schedule = State()
    group_capacity = State()
    group_teacher = State()


class AdminCourseStates(StatesGroup):
    course_category = State()
    course_name = State()
    course_description = State()
    course_duration = State()
    course_price = State()
    course_level = State()
    course_requires_test = State()


class AdminCourseEditStates(StatesGroup):
    waiting_for_name = State()
    waiting_for_description = State()
    waiting_for_duration = State()
    waiting_for_price = State()


class AdminBroadcastStates(StatesGroup):
    choosing_audience = State()
    waiting_for_message = State()
    confirming_message = State()


class AdminStudentStates(StatesGroup):
    waiting_for_name = State()
    waiting_for_phone = State()
    search = State()


class AdminGroupEditStates(StatesGroup):
    waiting_for_name = State()
    waiting_for_schedule = State()
    waiting_for_capacity = State()


class AdminCategoryStates(StatesGroup):
    category_name = State()
    category_description = State()
    category_ask_level = State()


class AdminCategoryEditStates(StatesGroup):
    waiting_for_name = State()
    waiting_for_description = State()


class AdminManagerStates(StatesGroup):
    telegram_id = State()
    full_name = State()


class AdminApplicationStates(StatesGroup):
    reject_reason = State()


class AdminTeacherStates(StatesGroup):
    full_name = State()
    phone = State()
    telegram_id = State()


class AdminPaymentStates(StatesGroup):
    search = State()


class AdminTestStates(StatesGroup):
    question = State()
    option_a = State()
    option_b = State()
    option_c = State()
    option_d = State()
    correct = State()
    bulk_text = State()
    bulk_confirm = State()
    edit_question = State()
    edit_option = State()