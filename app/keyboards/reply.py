from aiogram.types import ReplyKeyboardMarkup, KeyboardButton

admin_menu = ReplyKeyboardMarkup(
    keyboard=[[KeyboardButton(text="Админ-панель")]], resize_keyboard=True
)

manager_menu = ReplyKeyboardMarkup(
    keyboard=[
        [
            KeyboardButton(text="Рассчитать индикатив"),
            KeyboardButton(text="Площадки"),
        ],
        [
            KeyboardButton(text="Новый торг"),
            KeyboardButton(text="Открытые торги"),
        ],
        [
            KeyboardButton(text="Поставщики"),
            KeyboardButton(text="Админ-панель"),
        ],
    ],
    resize_keyboard=True,
)

supplier_menu = ReplyKeyboardMarkup(
    keyboard=[
        [KeyboardButton(text="Мои торги")],
        [KeyboardButton(text="Как подать цену")],
    ],
    resize_keyboard=True,
)

contact_menu = ReplyKeyboardMarkup(
    keyboard=[[KeyboardButton(text="Отправить телефон", request_contact=True)]],
    resize_keyboard=True,
)
