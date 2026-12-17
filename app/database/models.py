from datetime import datetime
from typing import Annotated

from sqlalchemy import BigInteger, Boolean, DateTime, Float, ForeignKey, String, Text, text
from sqlalchemy.ext.asyncio import AsyncAttrs, async_sessionmaker, create_async_engine
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

from config import config

engine = create_async_engine(url=config.database.sqlalchemy_url(), echo=False)
async_session = async_sessionmaker(engine, expire_on_commit=False)

intpk = Annotated[int, mapped_column(primary_key=True)]


class Base(AsyncAttrs, DeclarativeBase):
    pass


class User(Base):
    __tablename__ = "users"

    id: Mapped[intpk]
    tg_id: Mapped[int] = mapped_column(BigInteger)
    first_name: Mapped[str] = mapped_column(String)
    username: Mapped[str | None] = mapped_column(String(64), nullable=True)
    role: Mapped[str] = mapped_column(String(20), default="guest")
    phone: Mapped[str | None] = mapped_column(String(20), nullable=True)
    company: Mapped[str | None] = mapped_column(String(200), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.now)


class Admin(Base):
    __tablename__ = "admins"

    id: Mapped[intpk]
    tg_id: Mapped[int] = mapped_column(BigInteger)


class Site(Base):
    __tablename__ = "sites"

    id: Mapped[intpk]
    name: Mapped[str] = mapped_column(String(120), unique=True)
    packaging_rub_kg: Mapped[float] = mapped_column(Float, default=0)
    delivery_rub_kg: Mapped[float] = mapped_column(Float, default=0)
    money_rub_kg: Mapped[float] = mapped_column(Float, default=0)
    active: Mapped[bool] = mapped_column(Boolean, default=True)


class Supplier(Base):
    __tablename__ = "suppliers"

    id: Mapped[intpk]
    tg_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    phone: Mapped[str] = mapped_column(String(20), default="")
    company: Mapped[str] = mapped_column(String(200))
    active: Mapped[bool] = mapped_column(Boolean, default=True)


class IndicativeSnapshot(Base):
    __tablename__ = "indicative_snapshots"

    id: Mapped[intpk]
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.now)
    requested_date: Mapped[datetime] = mapped_column(DateTime)
    quote_date: Mapped[datetime] = mapped_column(DateTime)
    moscow_rub_kg: Mapped[float] = mapped_column(Float)
    source: Mapped[str] = mapped_column(String(40))
    note: Mapped[str] = mapped_column(Text, default="")
    warning: Mapped[str] = mapped_column(Text, default="")


class IndicativeLine(Base):
    __tablename__ = "indicative_lines"

    id: Mapped[intpk]
    snapshot_id: Mapped[int] = mapped_column(ForeignKey("indicative_snapshots.id"))
    site_id: Mapped[int] = mapped_column(ForeignKey("sites.id"))
    site_name: Mapped[str] = mapped_column(String(120))
    packaging_rub_kg: Mapped[float] = mapped_column(Float)
    delivery_rub_kg: Mapped[float] = mapped_column(Float)
    money_rub_kg: Mapped[float] = mapped_column(Float)
    total_rub_kg: Mapped[float] = mapped_column(Float)
    total_rub_ton: Mapped[float] = mapped_column(Float)


class Auction(Base):
    __tablename__ = "auctions"

    id: Mapped[intpk]
    site_id: Mapped[int] = mapped_column(ForeignKey("sites.id"))
    site_name: Mapped[str] = mapped_column(String(120))
    trade_date: Mapped[datetime] = mapped_column(DateTime)
    delivery_date: Mapped[datetime] = mapped_column(DateTime)
    volume_tons: Mapped[float] = mapped_column(Float)
    status: Mapped[str] = mapped_column(String(20), default="open")
    indicative_rub_kg: Mapped[float] = mapped_column(Float)
    indicative_rub_ton: Mapped[float] = mapped_column(Float)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.now)
    created_by: Mapped[int] = mapped_column(BigInteger)
    closed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    last_digest_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class AuctionAlias(Base):
    __tablename__ = "auction_aliases"

    id: Mapped[intpk]
    auction_id: Mapped[int] = mapped_column(ForeignKey("auctions.id"))
    supplier_id: Mapped[int] = mapped_column(ForeignKey("suppliers.id"))
    alias: Mapped[str] = mapped_column(String(80))


class Bid(Base):
    __tablename__ = "bids"

    id: Mapped[intpk]
    auction_id: Mapped[int] = mapped_column(ForeignKey("auctions.id"))
    supplier_id: Mapped[int | None] = mapped_column(ForeignKey("suppliers.id"), nullable=True)
    company: Mapped[str] = mapped_column(String(200), default="")
    alias: Mapped[str] = mapped_column(String(80))
    price_rub_ton: Mapped[float] = mapped_column(Float)
    volume_tons: Mapped[float] = mapped_column(Float)
    note: Mapped[str] = mapped_column(Text, default="")
    raw_text: Mapped[str] = mapped_column(Text, default="")
    is_shadow: Mapped[bool] = mapped_column(Boolean, default=False)
    withdrawn: Mapped[bool] = mapped_column(Boolean, default=False)
    accepted_tons: Mapped[float | None] = mapped_column(Float, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.now)


DEFAULT_SITES = ("БГ", "Мегапак", "Пивоварня")


async def create_db():
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
        await conn.execute(text("ALTER TABLE users ADD COLUMN IF NOT EXISTS username VARCHAR(64)"))
        await conn.execute(
            text("ALTER TABLE users ADD COLUMN IF NOT EXISTS role VARCHAR(20) DEFAULT 'guest'")
        )
        await conn.execute(text("ALTER TABLE users ADD COLUMN IF NOT EXISTS phone VARCHAR(20)"))
        await conn.execute(text("ALTER TABLE users ADD COLUMN IF NOT EXISTS company VARCHAR(200)"))

    async with async_session() as session:
        from sqlalchemy import select

        existing = set(await session.scalars(select(Site.name)))
        for name in DEFAULT_SITES:
            if name not in existing:
                session.add(Site(name=name))
        await session.commit()
