
from aiogram.fsm.state import State, StatesGroup


class RegistrationStates(StatesGroup):
    choosing_category = State()
    choosing_course = State()
    testing = State()
    full_name = State()
    phone = State()
    birth_date = State()
    region = State()
    preferred_time = State()
    computer_level = State()
    purpose = State()
    consent = State()
    confirmation = State()
