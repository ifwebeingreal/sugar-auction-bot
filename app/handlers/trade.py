from aiogram import BaseMiddleware, F, Router
from aiogram.exceptions import TelegramAPIError
from aiogram.filters import StateFilter
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, Message

import app.keyboards.reply as rkb
from app.services.access import is_manager, link_supplier_phone, touch_user
from app.services.isco import IscoError
from app.services.llm import answer_manager, llm_configured
from app.services.text_parse import normalize_phone, parse_positive, parse_ru_date
from app.services.trading import (
    add_site,
    add_supplier,
    build_indicative,
    close_auction,
    create_auction,
    esc,
    fmt_date,
    fmt_kg,
    fmt_ton_price,
    fmt_tons,
    get_auction,
    get_site,
    interpret_bid,
    invitation_text,
    is_interesting,
    latest_line,
    list_bids,
    list_open_auctions,
    list_sites,
    list_suppliers,
    manager_board,
    moscow_now,
    place_bid,
    supplier_board,
    supplier_by_tg,
    supplier_tg_ids,
    update_site_rate,
    withdraw_shadows,
)
from app.states import (
    AdjustmentEdit,
    AuctionCreate,
    BidTarget,
    ShadowBid,
    SiteAdd,
    SupplierPhone,
    SupplierTg,
)

trade = Router()


class ManagerCallbacks(BaseMiddleware):
    async def __call__(self, handler, event, data):
        if isinstance(event, CallbackQuery) and not (event.data or "").startswith("bidfor:"):
            account = await touch_user(event.from_user)
            if not await is_manager(event.from_user, account):
                await event.answer("Недостаточно прав", show_alert=True)
                return None
        return await handler(event, data)


trade.callback_query.middleware(ManagerCallbacks())

RATE_FIELDS = {
    "pack": ("packaging_rub_kg", "упаковку, руб/кг"),
    "del": ("delivery_rub_kg", "доставку до площадки, руб/кг"),
    "money": ("money_rub_kg", "стоимость отсрочки, руб/кг"),
}


def _cancel_kb() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[[InlineKeyboardButton(text="Отмена", callback_data="tr:cancel")]]
    )


async def _role(message: Message) -> str:
    user = await touch_user(message.from_user)
    if await is_manager(message.from_user, user):
        return "manager"
    if user.role == "supplier" or await supplier_by_tg(message.from_user.id):
        return "supplier"
    return "guest"


async def _broadcast(bot, chat_ids: list[int], text: str) -> int:
    sent = 0
    for chat_id in chat_ids:
        try:
            await bot.send_message(chat_id, text, parse_mode=None)
            sent += 1
        except TelegramAPIError:
            continue
    return sent


@trade.callback_query(F.data == "tr:cancel")
async def cancel_callback(callback: CallbackQuery, state: FSMContext):
    await state.clear()
    await callback.message.answer("Отменил.", reply_markup=rkb.manager_menu)
    await callback.answer()


@trade.message(StateFilter(AuctionCreate, AdjustmentEdit, SiteAdd, SupplierPhone, SupplierTg, ShadowBid, BidTarget), F.text.casefold() == "отмена")
async def cancel_message(message: Message, state: FSMContext):
    await state.clear()
    role = await _role(message)
    markup = rkb.manager_menu if role == "manager" else rkb.supplier_menu
    await message.answer("Отменил.", reply_markup=markup)


@trade.message(F.contact)
async def on_contact(message: Message):
    await touch_user(message.from_user)
    phone = message.contact.phone_number if message.contact.user_id == message.from_user.id else ""
    company = await link_supplier_phone(message.from_user, phone)
    if not company:
        await message.answer(
            "Этот номер не в списке поставщиков. Попросите менеджера добавить его и отправьте контакт ещё раз.",
            reply_markup=rkb.contact_menu,
        )
        return
    await message.answer(
        f"Вы вошли как поставщик «{company}». Откройте «Мои торги» и пришлите цену.",
        reply_markup=rkb.supplier_menu,
    )


@trade.message(F.text == "Рассчитать индикатив")
async def calc_indicative(message: Message):
    if await _role(message) != "manager":
        return
    wait = await message.answer("Считаю индикатив по Москве с isco-i.ru…")
    try:
        text = await build_indicative(moscow_now().date())
    except IscoError as exc:
        await wait.edit_text(f"Расчёт не выполнен.\n{esc(exc)}")
        return
    except Exception:
        await wait.edit_text("Сайт ISCO или база сейчас недоступны. Повторите расчёт чуть позже.")
        return
    await wait.edit_text(text)


@trade.message(F.text == "Площадки")
async def sites_menu(message: Message):
    if await _role(message) != "manager":
        return
    sites = await list_sites()
    rows = []
    for site in sites:
        rows.append(
            [InlineKeyboardButton(text=site.name, callback_data=f"site:{site.id}")]
        )
    rows.append([InlineKeyboardButton(text="Добавить площадку", callback_data="site:add")])
    text = "Площадки и надбавки к базису Москвы, руб/кг."
    if not sites:
        text = "Площадок пока нет."
    else:
        lines = [text, ""]
        for site in sites:
            lines.append(
                f"{esc(site.name)}: упаковка {fmt_kg(site.packaging_rub_kg)}, "
                f"доставка {fmt_kg(site.delivery_rub_kg)}, "
                f"отсрочка {fmt_kg(site.money_rub_kg)}"
            )
        text = "\n".join(lines)
    await message.answer(text, reply_markup=InlineKeyboardMarkup(inline_keyboard=rows))


@trade.callback_query(F.data.startswith("site:") & ~F.data.in_({"site:add"}))
async def site_card(callback: CallbackQuery):
    site_id = int(callback.data.split(":")[1])
    site = await get_site(site_id)
    if not site:
        await callback.answer("Площадка не найдена", show_alert=True)
        return
    keyboard = InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="Упаковка", callback_data=f"adj:{site.id}:pack")],
            [InlineKeyboardButton(text="Доставка", callback_data=f"adj:{site.id}:del")],
            [InlineKeyboardButton(text="Отсрочка", callback_data=f"adj:{site.id}:money")],
        ]
    )
    await callback.message.edit_text(
        f"<b>{esc(site.name)}</b>\n"
        f"Упаковка: {fmt_kg(site.packaging_rub_kg)} руб/кг\n"
        f"Доставка: {fmt_kg(site.delivery_rub_kg)} руб/кг\n"
        f"Стоимость отсрочки: {fmt_kg(site.money_rub_kg)} руб/кг",
        reply_markup=keyboard,
    )
    await callback.answer()


@trade.callback_query(F.data.startswith("adj:"))
async def edit_rate(callback: CallbackQuery, state: FSMContext):
    _, site_id, field = callback.data.split(":")
    await state.set_state(AdjustmentEdit.value)
    await state.update_data(site_id=int(site_id), field=field)
    await callback.message.answer(
        f"Введите {RATE_FIELDS[field][1]}. Ноль тоже допустим.",
        reply_markup=_cancel_kb(),
    )
    await callback.answer()


@trade.message(AdjustmentEdit.value)
async def save_rate(message: Message, state: FSMContext):
    value = parse_positive(message.text or "")
    if value is None:
        await message.answer("Нужно неотрицательное число, например 1,5.")
        return
    data = await state.get_data()
    column, _ = RATE_FIELDS[data["field"]]
    site = await update_site_rate(data["site_id"], column, value)
    await state.clear()
    if not site:
        await message.answer("Площадка уже удалена.", reply_markup=rkb.manager_menu)
        return
    await message.answer(f"Сохранил для «{site.name}»: {fmt_kg(value)} руб/кг.", reply_markup=rkb.manager_menu)


@trade.callback_query(F.data == "site:add")
async def site_add_start(callback: CallbackQuery, state: FSMContext):
    await state.set_state(SiteAdd.name)
    await callback.message.answer("Название площадки.", reply_markup=_cancel_kb())
    await callback.answer()


@trade.message(SiteAdd.name)
async def site_add_name(message: Message, state: FSMContext):
    name = (message.text or "").strip()
    if len(name) < 2:
        await message.answer("Слишком короткое название.")
        return
    await state.update_data(name=name)
    await state.set_state(SiteAdd.rates)
    await message.answer(
        "Три числа через пробел: упаковка, доставка, стоимость отсрочки, руб/кг.\n"
        "Пример: 0,4 1,5 0,3\n"
        "Если цифр ещё нет, отправьте: 0 0 0"
    )


@trade.message(SiteAdd.rates)
async def site_add_rates(message: Message, state: FSMContext):
    parts = (message.text or "").replace(",", ".").split()
    if len(parts) != 3:
        await message.answer("Нужны ровно три числа.")
        return
    try:
        packaging, delivery, money = [float(part) for part in parts]
    except ValueError:
        await message.answer("Не разобрал числа. Пример: 0.4 1.5 0.3")
        return
    if min(packaging, delivery, money) < 0:
        await message.answer("Надбавки не могут быть отрицательными.")
        return
    data = await state.get_data()
    site = await add_site(data["name"], packaging, delivery, money)
    await state.clear()
    await message.answer(f"Площадка «{site.name}» сохранена.", reply_markup=rkb.manager_menu)


@trade.message(F.text == "Новый торг")
async def new_auction(message: Message, state: FSMContext):
    if await _role(message) != "manager":
        return
    sites = await list_sites()
    if not sites:
        await message.answer("Сначала добавьте площадку.")
        return
    keyboard = InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text=site.name, callback_data=f"aucnew:{site.id}")]
            for site in sites
        ]
    )
    await state.clear()
    await message.answer("Для какой площадки открываем торг?", reply_markup=keyboard)


@trade.callback_query(F.data.startswith("aucnew:"))
async def auction_pick_site(callback: CallbackQuery, state: FSMContext):
    site_id = int(callback.data.split(":")[1])
    site = await get_site(site_id)
    if not site:
        await callback.answer("Площадка не найдена", show_alert=True)
        return
    line = await latest_line(site.id)
    if line is None:
        await callback.message.answer("Сначала нажмите «Рассчитать индикатив», иначе торг не с чем сравнивать.")
        await callback.answer()
        return
    await state.set_state(AuctionCreate.volume)
    await state.update_data(site_id=site.id, indicative_kg=line.total_rub_kg)
    await callback.message.answer(
        f"{esc(site.name)}. Индикатив {fmt_ton_price(line.total_rub_ton)} руб/т.\n"
        "Какой объём запрашиваем, в тоннах?",
        reply_markup=_cancel_kb(),
    )
    await callback.answer()


@trade.message(AuctionCreate.volume)
async def auction_volume(message: Message, state: FSMContext):
    volume = parse_positive(message.text or "")
    if not volume:
        await message.answer("Введите объём больше нуля, например 200.")
        return
    await state.update_data(volume=volume)
    await state.set_state(AuctionCreate.delivery)
    await message.answer(
        "Дата начала поставки в формате ДД.ММ.ГГГГ.\n"
        "Или напишите «авто» — поставка через 5 дней, как обычно на встрече."
    )


@trade.message(AuctionCreate.delivery)
async def auction_delivery(message: Message, state: FSMContext):
    delivery = parse_ru_date(message.text or "", moscow_now().date())
    if delivery is None:
        await message.answer("Не разобрал дату. Пример: 22.12.2026 или слово «авто».")
        return
    if delivery < moscow_now().date():
        await message.answer("Дата поставки уже прошла.")
        return
    data = await state.get_data()
    site = await get_site(data["site_id"])
    if not site:
        await state.clear()
        await message.answer("Площадка не найдена.", reply_markup=rkb.manager_menu)
        return
    auction = await create_auction(
        site,
        data["volume"],
        delivery,
        message.from_user.id,
        data["indicative_kg"],
    )
    await state.clear()
    text = await invitation_text(auction)
    sent = await _broadcast(message.bot, await supplier_tg_ids(), text)
    await message.answer(
        f"Торг #{auction.id} открыт. Приглашение ушло {sent} поставщикам.\n\n{esc(text)}",
        reply_markup=rkb.manager_menu,
    )


@trade.message(F.text == "Открытые торги")
async def open_auctions(message: Message):
    if await _role(message) != "manager":
        return
    auctions = await list_open_auctions()
    if not auctions:
        await message.answer("Открытых торгов нет.")
        return
    keyboard = InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text=f"#{item.id} {item.site_name} · {fmt_tons(item.volume_tons)} т",
                    callback_data=f"auc:{item.id}",
                )
            ]
            for item in auctions
        ]
    )
    await message.answer("Открытые торги:", reply_markup=keyboard)


def _auction_kb(auction_id: int) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="Обновить", callback_data=f"auc:{auction_id}")],
            [InlineKeyboardButton(text="Сводка поставщикам", callback_data=f"aucpub:{auction_id}")],
            [InlineKeyboardButton(text="Опустить цену", callback_data=f"aucsh:{auction_id}")],
            [InlineKeyboardButton(text="Снять плечо", callback_data=f"aucun:{auction_id}")],
            [InlineKeyboardButton(text="Закрыть торг", callback_data=f"aucclose:{auction_id}")],
        ]
    )


@trade.callback_query(F.data.startswith("auc:"))
async def auction_card(callback: CallbackQuery):
    auction = await get_auction(int(callback.data.split(":")[1]))
    if not auction:
        await callback.answer("Торг не найден", show_alert=True)
        return
    bids = await list_bids(auction.id)
    markup = _auction_kb(auction.id) if auction.status == "open" else None
    await callback.message.edit_text(manager_board(auction, bids), reply_markup=markup)
    await callback.answer()


@trade.callback_query(F.data.startswith("aucpub:"))
async def publish_board(callback: CallbackQuery):
    auction = await get_auction(int(callback.data.split(":")[1]))
    if not auction:
        await callback.answer("Торг не найден", show_alert=True)
        return
    text = supplier_board(auction, await list_bids(auction.id))
    sent = await _broadcast(callback.bot, await supplier_tg_ids(), text)
    await callback.answer(f"Отправил {sent} поставщикам")


@trade.callback_query(F.data.startswith("aucsh:"))
async def shadow_start(callback: CallbackQuery, state: FSMContext):
    auction_id = int(callback.data.split(":")[1])
    await state.set_state(ShadowBid.price)
    await state.update_data(auction_id=auction_id)
    await callback.message.answer(
        "Цена плеча, руб/т. Поставщики увидят её под случайным именем, в закупку она не попадёт.",
        reply_markup=_cancel_kb(),
    )
    await callback.answer()


@trade.message(ShadowBid.price)
async def shadow_save(message: Message, state: FSMContext):
    price = parse_positive(message.text or "")
    if not price or price < 500:
        await message.answer("Введите цену в рублях за тонну, например 54500.")
        return
    data = await state.get_data()
    auction = await get_auction(data["auction_id"])
    await state.clear()
    if not auction or auction.status != "open":
        await message.answer("Торг уже закрыт.", reply_markup=rkb.manager_menu)
        return
    bid = await place_bid(
        auction,
        supplier=None,
        company="плечо менеджера",
        price_rub_ton=price,
        volume_tons=auction.volume_tons,
        note="служебная ставка, чтобы сдвинуть торг",
        raw_text=message.text or "",
        is_shadow=True,
    )
    public = supplier_board(auction, await list_bids(auction.id))
    await _broadcast(message.bot, await supplier_tg_ids(), public)
    await message.answer(
        f"Плечо {fmt_ton_price(bid.price_rub_ton)} руб/т показано как «{bid.alias}». "
        "Перед закрытием снимите его, если по этой цене покупать нельзя.",
        reply_markup=rkb.manager_menu,
    )


@trade.callback_query(F.data.startswith("aucun:"))
async def shadow_drop(callback: CallbackQuery):
    auction_id = int(callback.data.split(":")[1])
    count = await withdraw_shadows(auction_id)
    auction = await get_auction(auction_id)
    if auction:
        await _broadcast(
            callback.bot,
            await supplier_tg_ids(),
            supplier_board(auction, await list_bids(auction.id)),
        )
    await callback.answer(f"Снял ставок: {count}")


@trade.callback_query(F.data.startswith("aucclose:"))
async def close_preview(callback: CallbackQuery):
    auction = await get_auction(int(callback.data.split(":")[1]))
    if not auction or auction.status != "open":
        await callback.answer("Торг уже закрыт", show_alert=True)
        return
    bids = await list_bids(auction.id)
    preview = manager_board(auction, bids)
    keyboard = InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="Подтвердить закрытие", callback_data=f"aucok:{auction.id}")],
            [InlineKeyboardButton(text="Назад", callback_data=f"auc:{auction.id}")],
        ]
    )
    await callback.message.edit_text(
        preview + "\n\nЗакрыть торг по этому распределению? Плечо менеджера в него не входит.",
        reply_markup=keyboard,
    )
    await callback.answer()


@trade.callback_query(F.data.startswith("aucok:"))
async def close_confirm(callback: CallbackQuery):
    auction_id = int(callback.data.split(":")[1])
    auction, awarded, left = await close_auction(auction_id)
    if not auction or auction.status != "closed":
        await callback.answer("Не удалось закрыть", show_alert=True)
        return
    public = supplier_board(auction, await list_bids(auction.id))
    await _broadcast(callback.bot, await supplier_tg_ids(), public)
    winners = []
    for bid, tons in awarded:
        winners.append(f"{esc(bid.company)} — {fmt_tons(tons)} т по {fmt_ton_price(bid.price_rub_ton)} руб/т")
        if bid.supplier_id:
            from app.database.models import Supplier, async_session

            async with async_session() as session:
                supplier = await session.get(Supplier, bid.supplier_id)
            if supplier and supplier.tg_id:
                try:
                    await callback.bot.send_message(
                        supplier.tg_id,
                        "Вы прошли в этом торге.\n"
                        f"Площадка: {auction.site_name}\n"
                        f"Объём: {fmt_tons(tons)} т\n"
                        f"Цена: {fmt_ton_price(bid.price_rub_ton)} руб/т\n"
                        "Дальше спецификацию согласует менеджер.",
                    )
                except TelegramAPIError:
                    pass
    text = "Торг закрыт.\n" + ("\n".join(winners) if winners else "Реальных ставок для распределения не было.")
    if left > 1e-6:
        text += f"\nНе набрано {fmt_tons(left)} т."
    await callback.message.edit_text(text)
    await callback.answer()


@trade.message(F.text == "Поставщики")
async def suppliers_menu(message: Message):
    if await _role(message) != "manager":
        return
    suppliers = await list_suppliers()
    lines = ["Поставщики, которым можно писать в этот бот.", ""]
    if not suppliers:
        lines.append("Список пуст.")
    for supplier in suppliers:
        phone = supplier.phone or "телефон не задан"
        linked = "телеграм привязан" if supplier.tg_id else "ждём контакт"
        lines.append(f"• {esc(supplier.company)} — {esc(phone)}, {linked}")
    keyboard = InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="Добавить по телефону", callback_data="sup:phone")],
            [InlineKeyboardButton(text="Добавить по Telegram ID", callback_data="sup:tg")],
        ]
    )
    await message.answer("\n".join(lines), reply_markup=keyboard)


@trade.callback_query(F.data == "sup:phone")
async def supplier_phone_start(callback: CallbackQuery, state: FSMContext):
    await state.set_state(SupplierPhone.company)
    await callback.message.answer("Название компании поставщика.", reply_markup=_cancel_kb())
    await callback.answer()


@trade.message(SupplierPhone.company)
async def supplier_phone_company(message: Message, state: FSMContext):
    company = (message.text or "").strip()
    if len(company) < 2:
        await message.answer("Введите название компании.")
        return
    await state.update_data(company=company)
    await state.set_state(SupplierPhone.phone)
    await message.answer("Телефон, с которого человек напишет боту. Можно с +7 или 8.")


@trade.message(SupplierPhone.phone)
async def supplier_phone_save(message: Message, state: FSMContext):
    phone = normalize_phone(message.text or "")
    if len(phone) != 10:
        await message.answer("Нужен номер из 10 цифр без кода страны, либо полный номер России.")
        return
    data = await state.get_data()
    await add_supplier(company=data["company"], phone=phone)
    await state.clear()
    await message.answer(
        f"«{data['company']}» в списке. Пусть человек нажмёт /start и отправит этот телефон.",
        reply_markup=rkb.manager_menu,
    )


@trade.callback_query(F.data == "sup:tg")
async def supplier_tg_start(callback: CallbackQuery, state: FSMContext):
    await state.set_state(SupplierTg.company)
    await callback.message.answer("Название компании поставщика.", reply_markup=_cancel_kb())
    await callback.answer()


@trade.message(SupplierTg.company)
async def supplier_tg_company(message: Message, state: FSMContext):
    company = (message.text or "").strip()
    if len(company) < 2:
        await message.answer("Введите название компании.")
        return
    await state.update_data(company=company)
    await state.set_state(SupplierTg.tg_id)
    await message.answer("Числовой Telegram ID. Его можно узнать у пользователя после /start в админ-панели.")


@trade.message(SupplierTg.tg_id)
async def supplier_tg_save(message: Message, state: FSMContext):
    raw = (message.text or "").strip()
    if not raw.isdigit():
        await message.answer("Нужен числовой Telegram ID.")
        return
    data = await state.get_data()
    await add_supplier(company=data["company"], tg_id=int(raw))
    await state.clear()
    await message.answer(f"«{data['company']}» привязан к {raw}.", reply_markup=rkb.manager_menu)


@trade.message(F.text == "Мои торги")
async def my_auctions(message: Message):
    if await _role(message) != "supplier":
        await message.answer("Этот раздел для поставщиков из списка.")
        return
    auctions = await list_open_auctions()
    if not auctions:
        await message.answer("Сейчас нет открытого запроса.")
        return
    if len(auctions) == 1:
        auction = auctions[0]
        await message.answer(supplier_board(auction, await list_bids(auction.id)))
        await message.answer("Пришлите цену и объём одним сообщением. Пример: 54500 руб/т, 80 тонн, только ближайшая неделя.")
        return
    keyboard = InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text=f"{item.site_name}, {fmt_date(item.delivery_date)}",
                    callback_data=f"bidfor:{item.id}",
                )
            ]
            for item in auctions
        ]
    )
    await message.answer("Несколько запросов. Выберите площадку, затем пришлите цену.", reply_markup=keyboard)


@trade.callback_query(F.data.startswith("bidfor:"))
async def bid_for(callback: CallbackQuery, state: FSMContext):
    auction_id = int(callback.data.split(":")[1])
    auction = await get_auction(auction_id)
    if not auction or auction.status != "open":
        await callback.answer("Торг закрыт", show_alert=True)
        return
    await state.set_state(BidTarget.text)
    await state.update_data(auction_id=auction.id)
    await callback.message.answer(
        f"Площадка {auction.site_name}, объём {fmt_tons(auction.volume_tons)} т, "
        f"поставка с {fmt_date(auction.delivery_date)}.\n"
        "Пришлите цену и объём."
    )
    await callback.answer()


@trade.message(F.text == "Как подать цену")
async def how_to_bid(message: Message):
    await message.answer(
        "Одним сообщением: цена и объём.\n"
        "Пример: 56200 руб/т на 60 тонн, только со следующей недели.\n"
        "Если готовы на весь запрос, объём можно не писать.\n"
        "Имена в общей сводке не показываются: у каждого запроса своё слово-псевдоним."
    )


@trade.message(BidTarget.text)
async def bid_targeted(message: Message, state: FSMContext):
    data = await state.get_data()
    await state.clear()
    await _accept_bid(message, data.get("auction_id"))


@trade.message(F.text)
async def free_text(message: Message, state: FSMContext):
    if await state.get_state():
        return
    role = await _role(message)
    if role == "guest":
        await message.answer(
            "Бот закрытый: в нём только менеджер и приглашённые поставщики. "
            "Если вас добавили по телефону, отправьте контакт.",
            reply_markup=rkb.contact_menu,
        )
        return
    if role == "manager":
        await _manager_question(message)
        return
    auctions = await list_open_auctions()
    if not auctions:
        await message.answer("Открытого запроса нет. Дождитесь приглашения.")
        return
    if len(auctions) > 1:
        await my_auctions(message)
        return
    await _accept_bid(message, auctions[0].id)


async def _manager_question(message: Message):
    if not llm_configured():
        await message.answer(
            "Свободный вопрос менеджера разбирает LLM. Ключ не задан, поэтому используйте кнопки: "
            "индикатив, площадки, торги, поставщики."
        )
        return
    auctions = await list_open_auctions()
    chunks = []
    for auction in auctions[:5]:
        chunks.append(manager_board(auction, await list_bids(auction.id)))
    context = "\n\n".join(chunks) or "Открытых торгов нет."
    answer = await answer_manager(context, message.text or "")
    await message.answer(
        answer or "Сейчас не получилось спросить модель. Откройте «Открытые торги».",
        parse_mode=None,
    )


async def _accept_bid(message: Message, auction_id: int | None):
    supplier = await supplier_by_tg(message.from_user.id)
    if not supplier:
        await message.answer("Вас нет в списке поставщиков этого торга.")
        return
    auction = await get_auction(auction_id) if auction_id else None
    if not auction or auction.status != "open":
        await message.answer("Этот торг уже закрыт.")
        return
    try:
        parsed = await interpret_bid(message.text or "")
    except Exception:
        await message.answer("Не получилось разобрать сообщение. Напишите цену и объём ещё раз, например: 55000 руб/т, 40 тонн.")
        return
    if not parsed["is_bid"] or not parsed["price_rub_ton"]:
        await message.answer(
            "Не увидел цену. Напишите её явно, например: 54800 руб/т на 80 тонн."
        )
        return
    volume = parsed["volume_tons"] or auction.volume_tons
    bid = await place_bid(
        auction,
        supplier=supplier,
        company=supplier.company,
        price_rub_ton=parsed["price_rub_ton"],
        volume_tons=volume,
        note=parsed["note"],
        raw_text=message.text or "",
        is_shadow=False,
    )
    partial = volume + 1e-6 < auction.volume_tons
    await message.answer(
        f"Принял ставку под именем «{bid.alias}»: {fmt_ton_price(bid.price_rub_ton)} руб/т, "
        f"{fmt_tons(volume)} т."
        + (" Объём меньше запроса, менеджер это увидит." if partial else "")
    )
    if is_interesting(auction, bid.price_rub_ton):
        alert = (
            f"Ставка в пределах индикатора.\n"
            f"{esc(supplier.company)} ({esc(bid.alias)}): "
            f"{fmt_ton_price(bid.price_rub_ton)} руб/т при индикаторе "
            f"{fmt_ton_price(auction.indicative_rub_ton)} руб/т, объём {fmt_tons(volume)} т."
        )
        if parsed["note"]:
            alert += f"\nОговорка: {esc(parsed['note'])}"
        try:
            await message.bot.send_message(auction.created_by, alert)
        except TelegramAPIError:
            pass
    public = supplier_board(auction, await list_bids(auction.id))
    await _broadcast(message.bot, await supplier_tg_ids(), public)
