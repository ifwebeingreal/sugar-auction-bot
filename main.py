import sys
import asyncio
import logging

from aiogram import Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.fsm.storage.redis import RedisStorage
from aiogram.types import ErrorEvent

import redis.asyncio as aioredis

from app.filters.check_sub import CheckSubscription, CheckSubscriptionCallback
from app.filters.admin_filter import AdminProtect
from config import config

from app.handlers.user_message import user
from app.handlers.admin_message import admin
from app.handlers.trade import trade
from app.services.scheduler import run_scheduler

from app.database.models import create_db

logger = logging.getLogger(__name__)


async def main():
    print("Bot is starting...")

    redis = await aioredis.from_url(config.redis.redis_url)
    await create_db()

    bot = Bot(
        token=config.bot.bot_token,
        default=DefaultBotProperties(parse_mode=ParseMode.HTML),
    )
    dp = Dispatcher(storage=RedisStorage(redis))

    @dp.error()
    async def on_error(event: ErrorEvent):
        logger.exception("handler failed", exc_info=event.exception)
        incoming = event.update.message or (
            event.update.callback_query.message if event.update.callback_query else None
        )
        if incoming:
            try:
                await incoming.answer(
                    "Не получилось обработать запрос. Попробуйте ещё раз чуть позже."
                )
            except Exception:
                logger.exception("failed to notify user about an error")

    # dp.message.middleware(CheckSubscription())
    # dp.callback_query.middleware(CheckSubscriptionCallback())

    admin.message.middleware(AdminProtect())
    admin.callback_query.middleware(AdminProtect())

    dp.include_router(admin)
    dp.include_router(user)
    dp.include_router(trade)

    asyncio.create_task(run_scheduler(bot))

    await bot.delete_webhook(drop_pending_updates=True)
    await dp.start_polling(bot)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, stream=sys.stdout)
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        print("Bot stopped!")
