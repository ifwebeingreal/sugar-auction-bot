"""Утренний индикатив и сводка торгов каждые 30 минут."""

from __future__ import annotations

import logging

from aiogram import Bot
from aiogram.exceptions import TelegramAPIError

from app.services.isco import IscoError
from app.services.trading import (
    auctions_due_digest,
    build_indicative,
    has_snapshot_on,
    list_bids,
    manager_board,
    manager_tg_ids,
    moscow_now,
    supplier_board,
    supplier_tg_ids,
    touch_digest,
)
from config import config

logger = logging.getLogger(__name__)


async def _send(bot: Bot, chat_id: int, text: str, *, html_mode: bool) -> None:
    try:
        await bot.send_message(
            chat_id,
            text,
            parse_mode="HTML" if html_mode else None,
        )
    except TelegramAPIError as exc:
        logger.warning("cannot message %s: %s", chat_id, exc)


async def tick(bot: Bot) -> None:
    now = moscow_now()
    if now.hour >= config.access.indicative_hour and not await has_snapshot_on(now.date()):
        managers = await manager_tg_ids()
        try:
            text = await build_indicative(now.date())
            for chat_id in managers:
                await _send(bot, chat_id, "Плановый расчёт индикатора.\n\n" + text, html_mode=True)
        except IscoError as exc:
            for chat_id in managers:
                await _send(
                    bot,
                    chat_id,
                    f"Плановый расчёт индикатора не выполнен: {exc}",
                    html_mode=False,
                )
        except Exception:
            logger.exception("daily indicative failed")

    suppliers = await supplier_tg_ids()
    managers = await manager_tg_ids()
    for auction in await auctions_due_digest(30):
        bids = await list_bids(auction.id)
        for chat_id in managers:
            await _send(
                bot,
                chat_id,
                "Сводка за 30 минут.\n\n" + manager_board(auction, bids),
                html_mode=True,
            )
        public = "Сводка торгов.\n\n" + supplier_board(auction, bids)
        for chat_id in suppliers:
            await _send(bot, chat_id, public, html_mode=False)
        await touch_digest(auction.id)


async def run_scheduler(bot: Bot) -> None:
    import asyncio

    await asyncio.sleep(3)
    while True:
        try:
            await tick(bot)
        except Exception:
            logger.exception("scheduler tick failed")
        await asyncio.sleep(60)
