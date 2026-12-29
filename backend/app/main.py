import asyncio
import logging

from aiogram import Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.exceptions import TelegramConflictError
from aiogram.types import ErrorEvent

from app.config import get_settings
from app.db import async_session_maker
from app.handlers import (
    admin_chat_router,
    dashboard_events_router,
    event_pages_router,
    group_settings_router,
    group_setup_router,
    review_router,
    start_router,
    telegram_link_router,
)
from app.middlewares import DatabaseSessionMiddleware
from app.services.reminder_delivery import run_reminders
from app.services.telegram.bot_profile import update_bot_profile
from app.services.telegram.patient_session import PatientSession


# configures process logging
def setup_logging(log_level: str) -> None:
    logging.basicConfig(
        level=getattr(logging, log_level.upper(), logging.INFO),
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )


# periodically refreshes all active dashboards to remove expired events
async def periodic_dashboard_sweep(bot_id: int) -> None:
    """
    runs every 5 minutes and enqueues a refresh for every chat that has
    a dashboard message. this ensures expired events are removed automatically
    even if no user action triggered a refresh.
    """
    from app.services.telegram.dashboard_bus import (
        get_all_active_dashboard_chat_ids,
        get_bus,
    )
    from app.services.telegram.event_sync import forget_old_jobs

    # initial delay to let the bot settle before first sweep
    await asyncio.sleep(60)

    while True:
        try:
            async with async_session_maker() as session:
                chat_ids = await get_all_active_dashboard_chat_ids(session, bot_id)
                if chat_ids:
                    get_bus().schedule_refresh(chat_ids)
                    logging.getLogger(__name__).debug(
                        "dashboard sweep enqueued %d chats", len(chat_ids)
                    )
                await forget_old_jobs(session)
                await session.commit()
        except Exception as exc:
            logging.error(f"error in dashboard sweep: {exc}")

        await asyncio.sleep(300)  # every 5 minutes


# a button pressed while the bot was down cannot be answered any more
async def ignore_old_presses(event: ErrorEvent) -> bool:
    if "query is too old" in str(event.exception).lower():
        return True
    raise event.exception


# starts the telegram bot and routers
async def main() -> None:
    settings = get_settings()
    setup_logging(settings.log_level)

    bot = Bot(
        token=settings.bot_token.get_secret_value(),
        session=PatientSession(),
        default=DefaultBotProperties(parse_mode=ParseMode.HTML),
    )

    # initialize the dashboard bus before routers so handlers can call get_bus()
    from app.services.telegram.dashboard_bus import init_bus
    from app.services.telegram.event_sync import (
        EventSyncWorker,
        listen_for_event_sync_notifications,
    )

    bus = init_bus(bot=bot, session_factory=async_session_maker)
    bus.start()
    sync_worker = EventSyncWorker(bot=bot, session_factory=async_session_maker)
    sync_worker.start()

    dispatcher = Dispatcher()
    # attach middleware and feature routers
    dispatcher.update.middleware(DatabaseSessionMiddleware(async_session_maker))
    # before admin_chat so its catch-all activity handler never swallows setup messages
    dispatcher.errors.register(ignore_old_presses)
    dispatcher.include_router(group_setup_router)
    dispatcher.include_router(group_settings_router)
    dispatcher.include_router(admin_chat_router)
    # events are made and changed in numer; the bot has group setup, the category
    # chooser, event pages and the decisions of moderators (review)
    # before start_router so its generic deep-link handler never sees link_ payloads
    dispatcher.include_router(telegram_link_router)
    dispatcher.include_router(review_router)
    dispatcher.include_router(start_router)
    dispatcher.include_router(event_pages_router)
    dispatcher.include_router(dashboard_events_router)

    reminder_task = None
    sweep_task = None
    sync_listener_task = None
    try:
        # telegram keeps what people did while the bot was down
        await bot.delete_webhook(drop_pending_updates=False)
        await update_bot_profile(bot, settings.miniapp_base_url)
        logging.getLogger(__name__).info("bot polling started")

        # start background tasks
        reminder_task = asyncio.create_task(
            run_reminders(bot, async_session_maker), name="reminders"
        )
        sweep_task = asyncio.create_task(
            periodic_dashboard_sweep(bot.id), name="dashboard_sweep"
        )
        sync_listener_task = asyncio.create_task(
            listen_for_event_sync_notifications(
                settings.database_url,
                lambda _payload: sync_worker.wakeup(),
            ),
            name="event_sync_listener",
        )

        await dispatcher.start_polling(bot)
    except TelegramConflictError as exc:
        logging.getLogger(__name__).error(
            "Telegram polling conflict detected: %s. Ensure only one bot instance is running.",
            exc,
        )
    finally:
        bus.stop()
        sync_worker.stop()
        if reminder_task:
            reminder_task.cancel()
        if sweep_task:
            sweep_task.cancel()
        if sync_listener_task:
            sync_listener_task.cancel()
        await bot.session.close()


if __name__ == "__main__":
    asyncio.run(main())
