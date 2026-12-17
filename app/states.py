from aiogram.fsm.state import State, StatesGroup


class AddAdmin(StatesGroup):
    tg_id = State()


class SendAll(StatesGroup):
    text = State()


class AuctionCreate(StatesGroup):
    volume = State()
    delivery = State()


class AdjustmentEdit(StatesGroup):
    value = State()


class SiteAdd(StatesGroup):
    name = State()
    rates = State()


class SupplierPhone(StatesGroup):
    company = State()
    phone = State()


class SupplierTg(StatesGroup):
    company = State()
    tg_id = State()


class ShadowBid(StatesGroup):
    price = State()


class BidTarget(StatesGroup):
    text = State()