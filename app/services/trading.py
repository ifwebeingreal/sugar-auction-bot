"""Расчёт индикатора и ход закрытых торгов. Цену считает этот модуль, не LLM."""

from __future__ import annotations

import html
import logging
import random
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import select

from app.database.models import (
    Auction,
    AuctionAlias,
    Bid,
    IndicativeLine,
    IndicativeSnapshot,
    Site,
    Supplier,
    User,
    async_session,
)
from app.services.isco import IscoError, fetch_moscow_quote
from app.services.llm import constraint_summary, draft_invite, parse_bid_llm
from app.services.text_parse import as_date, parse_bid_regex

logger = logging.getLogger(__name__)
MSK = ZoneInfo("Europe/Moscow")

ALIASES = (
    "Волга",
    "Нева",
    "Дон",
    "Лена",
    "Обь",
    "Енисей",
    "Амур",
    "Урал",
    "Ока",
    "Кама",
    "Соболь",
    "Барсук",
    "Выдра",
    "Рысь",
    "Лось",
    "Олень",
    "Журавль",
    "Цапля",
    "Синица",
    "Клён",
    "Ясень",
    "Дуб",
)


def esc(value) -> str:
    return html.escape(str(value if value is not None else ""))


def fmt_kg(value: float) -> str:
    return f"{value:.2f}".replace(".", ",")


def fmt_ton_price(value: float) -> str:
    return f"{value:,.0f}".replace(",", " ")


def fmt_tons(value: float) -> str:
    if abs(value - round(value)) < 1e-6:
        return str(int(round(value)))
    return f"{value:.1f}".replace(".", ",")


def fmt_date(value: datetime | date) -> str:
    current = as_date(value)
    return current.strftime("%d.%m.%Y")


def moscow_now() -> datetime:
    return datetime.now(MSK)


async def list_sites() -> list[Site]:
    async with async_session() as session:
        rows = await session.scalars(select(Site).where(Site.active.is_(True)).order_by(Site.name))
        return list(rows)


async def get_site(site_id: int) -> Site | None:
    async with async_session() as session:
        return await session.get(Site, site_id)


async def add_site(name: str, packaging: float, delivery: float, money: float) -> Site:
    async with async_session() as session:
        existing = await session.scalar(select(Site).where(Site.name == name))
        if existing:
            existing.active = True
            existing.packaging_rub_kg = packaging
            existing.delivery_rub_kg = delivery
            existing.money_rub_kg = money
            site = existing
        else:
            site = Site(
                name=name,
                packaging_rub_kg=packaging,
                delivery_rub_kg=delivery,
                money_rub_kg=money,
            )
            session.add(site)
        await session.commit()
        await session.refresh(site)
        return site


async def update_site_rate(site_id: int, field: str, value: float) -> Site | None:
    if field not in {"packaging_rub_kg", "delivery_rub_kg", "money_rub_kg"}:
        return None
    async with async_session() as session:
        site = await session.get(Site, site_id)
        if not site:
            return None
        setattr(site, field, value)
        await session.commit()
        await session.refresh(site)
        return site


async def build_indicative(for_date: date) -> str:
    quote = await fetch_moscow_quote()
    quote_date, moscow, how = quote.price_for(for_date)
    sites = await list_sites()
    if not sites:
        raise IscoError("Нет ни одной площадки. Добавьте площадку и повторите расчёт.")

    async with async_session() as session:
        snapshot = IndicativeSnapshot(
            requested_date=datetime.combine(for_date, datetime.min.time()),
            quote_date=datetime.combine(quote_date, datetime.min.time()),
            moscow_rub_kg=moscow,
            source=quote.source,
            note=how,
            warning=quote.warning,
        )
        session.add(snapshot)
        await session.flush()
        lines: list[IndicativeLine] = []
        for site in sites:
            total_kg = moscow + site.packaging_rub_kg + site.delivery_rub_kg + site.money_rub_kg
            line = IndicativeLine(
                snapshot_id=snapshot.id,
                site_id=site.id,
                site_name=site.name,
                packaging_rub_kg=site.packaging_rub_kg,
                delivery_rub_kg=site.delivery_rub_kg,
                money_rub_kg=site.money_rub_kg,
                total_rub_kg=total_kg,
                total_rub_ton=round(total_kg * 1000),
            )
            session.add(line)
            lines.append(line)
        await session.commit()
        for line in lines:
            await session.refresh(line)

    return format_indicative(for_date, quote_date, moscow, how, quote, lines)


def format_indicative(for_date, quote_date, moscow, how, quote, lines: list[IndicativeLine]) -> str:
    source = (
        "закрытый мониторинг isco-i.ru"
        if quote.source == "isco_private"
        else "открытая страница isco-i.ru"
    )
    rows = [
        f"<b>Индикатив на {fmt_date(for_date)}</b>",
        f"Базис: Москва, партия 40–60 т, с НДС.",
        f"Цена Москвы: <b>{fmt_kg(moscow)} руб/кг</b> на {fmt_date(quote_date)}.",
        f"Источник: {esc(source)}. {esc(how)}.",
    ]
    if quote.warning:
        rows.append(f"⚠️ {esc(quote.warning)}")
    rows.append("")
    rows.append("К базису добавляются упаковка, доставка до площадки и стоимость отсрочки.")
    zero_sites = []
    for line in lines:
        rows.append(
            f"\n<b>{esc(line.site_name)}</b>: {fmt_kg(moscow)} + {fmt_kg(line.packaging_rub_kg)} "
            f"+ {fmt_kg(line.delivery_rub_kg)} + {fmt_kg(line.money_rub_kg)} "
            f"= <b>{fmt_kg(line.total_rub_kg)} руб/кг</b> "
            f"(<b>{fmt_ton_price(line.total_rub_ton)} руб/т</b>)"
        )
        if line.packaging_rub_kg == 0 and line.delivery_rub_kg == 0 and line.money_rub_kg == 0:
            zero_sites.append(line.site_name)
    if zero_sites:
        rows.append(
            "\nНадбавки не заданы у площадок: "
            + ", ".join(esc(name) for name in zero_sites)
            + ". Пока индикатив равен базису Москвы. Заполните их в «Площадки»."
        )
    rows.append("\nЭта цифра для менеджера. Поставщикам её не отправляем.")
    return "\n".join(rows)


async def has_snapshot_on(day: date) -> bool:
    start = datetime.combine(day, datetime.min.time())
    end = start + timedelta(days=1)
    async with async_session() as session:
        row = await session.scalar(
            select(IndicativeSnapshot.id).where(
                IndicativeSnapshot.created_at >= start,
                IndicativeSnapshot.created_at < end,
            )
        )
        return row is not None


async def latest_line(site_id: int) -> IndicativeLine | None:
    async with async_session() as session:
        return await session.scalar(
            select(IndicativeLine)
            .where(IndicativeLine.site_id == site_id)
            .order_by(IndicativeLine.id.desc())
        )


async def create_auction(
    site: Site,
    volume_tons: float,
    delivery: date,
    created_by: int,
    indicative_kg: float,
) -> Auction:
    today = moscow_now().date()
    async with async_session() as session:
        auction = Auction(
            site_id=site.id,
            site_name=site.name,
            trade_date=datetime.combine(today, datetime.min.time()),
            delivery_date=datetime.combine(delivery, datetime.min.time()),
            volume_tons=volume_tons,
            indicative_rub_kg=indicative_kg,
            indicative_rub_ton=round(indicative_kg * 1000),
            created_by=created_by,
            last_digest_at=datetime.now(),
        )
        session.add(auction)
        await session.commit()
        await session.refresh(auction)
        return auction


def invite_fallback(auction: Auction) -> str:
    return (
        "Запрос на сахар.\n"
        f"Площадка: {auction.site_name}\n"
        f"Дата торгов: {fmt_date(auction.trade_date)}\n"
        f"Начало поставки: {fmt_date(auction.delivery_date)}\n"
        f"Объём: {fmt_tons(auction.volume_tons)} т\n\n"
        "Условия доставки, отсрочки и дополнительной упаковки — как в действующем договоре.\n"
        "Пришлите цену в рублях за тонну и объём, который готовы поставить. "
        "Если дата или объём ограничены, напишите это в том же сообщении."
    )


async def invitation_text(auction: Auction) -> str:
    facts = (
        f"Площадка: {auction.site_name}\n"
        f"Дата торгов: {fmt_date(auction.trade_date)}\n"
        f"Начало поставки: {fmt_date(auction.delivery_date)}\n"
        f"Объём: {fmt_tons(auction.volume_tons)} т"
    )
    return await draft_invite(facts, invite_fallback(auction))


async def list_open_auctions() -> list[Auction]:
    async with async_session() as session:
        rows = await session.scalars(
            select(Auction).where(Auction.status == "open").order_by(Auction.id.desc())
        )
        return list(rows)


async def get_auction(auction_id: int) -> Auction | None:
    async with async_session() as session:
        return await session.get(Auction, auction_id)


async def list_suppliers() -> list[Supplier]:
    async with async_session() as session:
        rows = await session.scalars(
            select(Supplier).where(Supplier.active.is_(True)).order_by(Supplier.company)
        )
        return list(rows)


async def supplier_by_tg(tg_id: int) -> Supplier | None:
    async with async_session() as session:
        return await session.scalar(
            select(Supplier).where(Supplier.tg_id == tg_id, Supplier.active.is_(True))
        )


async def add_supplier(*, company: str, phone: str = "", tg_id: int | None = None) -> Supplier:
    async with async_session() as session:
        supplier = None
        if phone:
            supplier = await session.scalar(select(Supplier).where(Supplier.phone == phone))
        if supplier is None and tg_id:
            supplier = await session.scalar(select(Supplier).where(Supplier.tg_id == tg_id))
        if supplier is None:
            supplier = Supplier(company=company, phone=phone, tg_id=tg_id)
            session.add(supplier)
        else:
            supplier.company = company
            supplier.active = True
            if phone:
                supplier.phone = phone
            if tg_id:
                supplier.tg_id = tg_id
        if tg_id:
            user = await session.scalar(select(User).where(User.tg_id == tg_id))
            if user and user.role != "manager":
                user.role = "supplier"
                user.company = company
                if phone:
                    user.phone = phone
        await session.commit()
        await session.refresh(supplier)
        return supplier


async def supplier_tg_ids() -> list[int]:
    async with async_session() as session:
        rows = await session.scalars(
            select(Supplier.tg_id).where(Supplier.active.is_(True), Supplier.tg_id.is_not(None))
        )
        return [int(item) for item in rows if item]


async def manager_tg_ids() -> list[int]:
    async with async_session() as session:
        rows = await session.scalars(select(User.tg_id).where(User.role == "manager"))
        return list({int(item) for item in rows})


async def _alias_for(session, auction_id: int, supplier_id: int) -> str:
    current = await session.scalar(
        select(AuctionAlias).where(
            AuctionAlias.auction_id == auction_id,
            AuctionAlias.supplier_id == supplier_id,
        )
    )
    if current:
        return current.alias
    used = set(
        await session.scalars(select(AuctionAlias.alias).where(AuctionAlias.auction_id == auction_id))
    )
    used.update(
        await session.scalars(select(Bid.alias).where(Bid.auction_id == auction_id))
    )
    free = [name for name in ALIASES if name not in used]
    alias = random.choice(free or list(ALIASES))
    session.add(AuctionAlias(auction_id=auction_id, supplier_id=supplier_id, alias=alias))
    return alias


def merge_bid_parse(text: str, llm: dict | None) -> dict:
    regex = parse_bid_regex(text)
    llm = llm or {}

    def pick(key: str):
        left = regex.get(key)
        right = llm.get(key)
        if left and right:
            if abs(left - right) / max(left, right) > 0.02:
                logger.info("llm price disagreed with text, keeping explicit number")
                return left
            return right
        return right or left

    price_ton = pick("price_rub_per_ton")
    price_kg = pick("price_rub_per_kg")
    if price_ton is None and price_kg is not None:
        price_ton = round(price_kg * 1000)
    volume = pick("volume_tons")
    is_bid = bool(price_ton) or bool(regex.get("is_bid") and llm.get("is_bid"))
    if regex.get("refuses"):
        is_bid = False
    note = (llm.get("delivery_note") or regex.get("delivery_note") or "").strip()
    return {
        "is_bid": is_bid,
        "price_rub_ton": price_ton,
        "volume_tons": volume,
        "note": note,
    }


async def interpret_bid(text: str) -> dict:
    llm = await parse_bid_llm(text)
    parsed = merge_bid_parse(text, llm)
    if parsed["is_bid"]:
        extra = await constraint_summary(text)
        if extra:
            parsed["note"] = (parsed["note"] + ". " + extra).strip(". ")
    return parsed


async def place_bid(
    auction: Auction,
    *,
    supplier: Supplier | None,
    company: str,
    price_rub_ton: float,
    volume_tons: float,
    note: str,
    raw_text: str,
    is_shadow: bool,
) -> Bid:
    async with async_session() as session:
        if supplier is not None:
            alias = await _alias_for(session, auction.id, supplier.id)
            supplier_id = supplier.id
        else:
            used = set(
                await session.scalars(select(Bid.alias).where(Bid.auction_id == auction.id))
            )
            free = [name for name in ALIASES if name not in used]
            alias = random.choice(free or ["Плечо"])
            supplier_id = None
        bid = Bid(
            auction_id=auction.id,
            supplier_id=supplier_id,
            company=company,
            alias=alias,
            price_rub_ton=price_rub_ton,
            volume_tons=volume_tons,
            note=note,
            raw_text=raw_text,
            is_shadow=is_shadow,
        )
        session.add(bid)
        await session.commit()
        await session.refresh(bid)
        return bid


async def list_bids(auction_id: int) -> list[Bid]:
    async with async_session() as session:
        rows = await session.scalars(
            select(Bid)
            .where(Bid.auction_id == auction_id, Bid.withdrawn.is_(False))
            .order_by(Bid.price_rub_ton, Bid.created_at)
        )
        return list(rows)


async def withdraw_shadows(auction_id: int) -> int:
    async with async_session() as session:
        rows = await session.scalars(
            select(Bid).where(
                Bid.auction_id == auction_id,
                Bid.is_shadow.is_(True),
                Bid.withdrawn.is_(False),
            )
        )
        count = 0
        for bid in rows:
            bid.withdrawn = True
            count += 1
        await session.commit()
        return count


def real_bids(bids: list[Bid]) -> list[Bid]:
    return [bid for bid in bids if not bid.is_shadow and not bid.withdrawn]


def manager_board(auction: Auction, bids: list[Bid]) -> str:
    lines = [
        f"<b>Торг #{auction.id} · {esc(auction.site_name)}</b>",
        f"Дата торгов {fmt_date(auction.trade_date)}, поставка с {fmt_date(auction.delivery_date)}.",
        f"Запрос: {fmt_tons(auction.volume_tons)} т.",
        f"Индикатив: {fmt_ton_price(auction.indicative_rub_ton)} руб/т.",
        f"Статус: {esc(auction.status)}.",
        "",
    ]
    if not bids:
        lines.append("Ставок пока нет.")
        return "\n".join(lines)
    for bid in bids:
        mark = ""
        if bid.is_shadow:
            mark = " · наше плечо, в закупку не идёт"
        elif bid.price_rub_ton <= auction.indicative_rub_ton:
            mark = " · в пределах индикатора"
        partial = ""
        if bid.volume_tons + 1e-6 < auction.volume_tons:
            partial = f", частичный объём {fmt_tons(bid.volume_tons)} т"
        who = "плечо менеджера" if bid.is_shadow else esc(bid.company)
        lines.append(
            f"#{bid.id} {esc(bid.alias)} · {who}: "
            f"<b>{fmt_ton_price(bid.price_rub_ton)} руб/т</b>"
            f"{partial}{mark}"
        )
        if bid.note:
            lines.append(f"   {esc(bid.note)}")
    proposal, left = allocate(auction, real_bids(bids))
    if proposal:
        lines.append("\nЧерновик распределения, без плеча менеджера:")
        for bid, tons in proposal:
            lines.append(
                f"• {esc(bid.company)} — {fmt_tons(tons)} т по {fmt_ton_price(bid.price_rub_ton)} руб/т"
            )
    if left > 1e-6:
        lines.append(f"Не набрано: {fmt_tons(left)} т.")
    return "\n".join(lines)


def supplier_board(auction: Auction, bids: list[Bid]) -> str:
    visible = [bid for bid in bids if not bid.withdrawn]
    full = [bid for bid in visible if bid.volume_tons + 1e-6 >= auction.volume_tons]
    partial = [bid for bid in visible if bid.volume_tons + 1e-6 < auction.volume_tons]
    lines = [
        f"Торг #{auction.id}, площадка {auction.site_name}.",
        f"Запрос {fmt_tons(auction.volume_tons)} т, поставка с {fmt_date(auction.delivery_date)}.",
        "Имена участников скрыты.",
        "",
    ]
    if full:
        lines.append("Предложения на полный объём:")
        for bid in sorted(full, key=lambda item: item.price_rub_ton):
            lines.append(f"• {bid.alias}: {fmt_ton_price(bid.price_rub_ton)} руб/т")
    if partial:
        prices = [bid.price_rub_ton for bid in partial]
        lines.append(
            "Есть частичные объёмы. Точный тоннаж не показываем. "
            f"Диапазон цен: {fmt_ton_price(min(prices))}–{fmt_ton_price(max(prices))} руб/т."
        )
    if not full and not partial:
        lines.append("Ставок пока нет.")
    if auction.status == "closed":
        accepted = [bid for bid in visible if bid.accepted_tons]
        if accepted:
            prices = {fmt_ton_price(bid.price_rub_ton) for bid in accepted}
            shown = " и ".join(sorted(prices))
            lines.append(f"\nТорги закрыты. Итоговая цена: {shown} руб/т.")
        else:
            lines.append("\nТорги закрыты без распределения.")
    return "\n".join(lines)


def allocate(auction: Auction, bids: list[Bid]) -> tuple[list[tuple[Bid, float]], float]:
    left = auction.volume_tons
    result = []
    ordered = sorted(real_bids(bids), key=lambda item: (item.price_rub_ton, item.created_at))
    for bid in ordered:
        if left <= 1e-6:
            break
        take = min(left, bid.volume_tons)
        if take <= 0:
            continue
        result.append((bid, take))
        left -= take
    return result, max(left, 0)


async def close_auction(auction_id: int) -> tuple[Auction | None, list[tuple[Bid, float]], float]:
    async with async_session() as session:
        auction = await session.get(Auction, auction_id)
        if not auction or auction.status != "open":
            return auction, [], 0
        rows = list(
            await session.scalars(
                select(Bid).where(Bid.auction_id == auction_id, Bid.withdrawn.is_(False))
            )
        )
        proposal, left = allocate(auction, rows)
        accepted = {bid.id: tons for bid, tons in proposal}
        for bid in rows:
            if bid.id in accepted:
                bid.accepted_tons = accepted[bid.id]
        auction.status = "closed"
        auction.closed_at = datetime.now()
        await session.commit()
        await session.refresh(auction)
        fresh = list(
            await session.scalars(
                select(Bid).where(Bid.auction_id == auction_id, Bid.accepted_tons.is_not(None))
            )
        )
        return auction, [(bid, bid.accepted_tons or 0) for bid in fresh], left


async def auctions_due_digest(minutes: int = 30) -> list[Auction]:
    border = datetime.now() - timedelta(minutes=minutes)
    async with async_session() as session:
        rows = await session.scalars(
            select(Auction).where(
                Auction.status == "open",
                Auction.last_digest_at.is_not(None),
                Auction.last_digest_at <= border,
            )
        )
        return list(rows)


async def touch_digest(auction_id: int) -> None:
    async with async_session() as session:
        auction = await session.get(Auction, auction_id)
        if auction:
            auction.last_digest_at = datetime.now()
            await session.commit()


def is_interesting(auction: Auction, price_rub_ton: float) -> bool:
    return price_rub_ton <= auction.indicative_rub_ton + 1e-6
