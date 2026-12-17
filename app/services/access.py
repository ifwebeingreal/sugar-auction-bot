from sqlalchemy import select

from app.database.models import Supplier, User, async_session
from app.database.requests.admin.add import set_admin
from app.database.requests.admin.select import get_admins
from app.services.text_parse import normalize_phone
from config import config


async def touch_user(tg_user) -> User:
    username = (tg_user.username or "").lower()
    async with async_session() as session:
        user = await session.scalar(select(User).where(User.tg_id == tg_user.id))
        if not user:
            user = User(
                tg_id=tg_user.id,
                first_name=tg_user.full_name or tg_user.first_name or "—",
                username=username or None,
            )
            session.add(user)
        else:
            user.first_name = tg_user.full_name or user.first_name
            user.username = username or user.username

        supplier = await session.scalar(
            select(Supplier).where(Supplier.tg_id == tg_user.id, Supplier.active.is_(True))
        )
        if supplier and user.role != "manager":
            user.role = "supplier"
            user.company = supplier.company

        if username and username in config.access.reviewers():
            user.role = "manager"
        elif tg_user.id in config.access.managers() and user.role != "manager":
            user.role = "manager"
        await session.commit()
        await session.refresh(user)

    if user.role == "manager":
        admins = await get_admins()
        if tg_user.id not in {item.tg_id for item in admins}:
            await set_admin(tg_user.id)
    return user


async def link_supplier_phone(tg_user, phone: str) -> str | None:
    """Привязывает телефон к карточке поставщика. Возвращает название компании."""
    normalized = normalize_phone(phone)
    if len(normalized) < 10:
        return None
    async with async_session() as session:
        supplier = await session.scalar(
            select(Supplier).where(Supplier.phone == normalized, Supplier.active.is_(True))
        )
        if not supplier:
            return None
        supplier.tg_id = tg_user.id
        user = await session.scalar(select(User).where(User.tg_id == tg_user.id))
        if user and user.role != "manager":
            user.role = "supplier"
            user.phone = normalized
            user.company = supplier.company
        await session.commit()
        return supplier.company


async def is_manager(tg_user, user: User | None = None) -> bool:
    username = (tg_user.username or "").lower()
    if username in config.access.reviewers():
        return True
    if tg_user.id in config.access.managers():
        return True
    if user and user.role == "manager":
        return True
    admins = await get_admins()
    return tg_user.id in {item.tg_id for item in admins}
