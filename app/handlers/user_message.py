from aiogram import Router, F
from aiogram.filters import CommandStart
from aiogram.types import Message, CallbackQuery

import app.keyboards.reply as rkb

from app.database.requests.user.add import set_user
from app.services.access import is_manager, touch_user
from app.services.llm import llm_configured
from app.services.trading import supplier_by_tg

user = Router()


@user.callback_query(F.data == "check_sub")
async def check_sub(callback: CallbackQuery):
    await callback.message.edit_text(
        "Спасибо за подписку, вы можете пользоваться ботом!"
    )
    await set_user(callback.from_user.id, callback.from_user.full_name)


@user.message(CommandStart())
async def start_command(message: Message):
    account = await touch_user(message.from_user)
    llm_note = (
        "Свободные формулировки ставок разбирает модель."
        if llm_configured()
        else "Ключ LLM не задан: ставки принимаются в явном виде «цена руб/т, объём тонн»."
    )
    if await is_manager(message.from_user, account):
        await message.answer(
            "Вы в роли менеджера закупки сахара.\n"
            "Сначала рассчитайте индикатив по Москве, затем откройте торг на площадку.\n"
            + llm_note,
            reply_markup=rkb.manager_menu,
        )
        return
    supplier = await supplier_by_tg(message.from_user.id)
    if supplier or account.role == "supplier":
        await message.answer(
            f"Вы вошли как поставщик"
            + (f" «{supplier.company}»." if supplier else ".")
            + "\n"
            + llm_note,
            reply_markup=rkb.supplier_menu,
        )
        return
    await message.answer(
        "Это закрытый бот торгов сахаром. Если менеджер добавил ваш телефон, отправьте контакт.",
        reply_markup=rkb.contact_menu,
    )
