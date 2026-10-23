import asyncio
import logging

from aiogram import Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.exceptions import TelegramConflictError

from app.config import get_settings
from app.db import async_session_maker
from app.handlers import (
    admin_chat_router,
    categories_router,
    event_pages_router,
    group_setup_router,
    start_router,
    telegram_link_router,
)
from app.middlewares import DatabaseSessionMiddleware


# configures process logging
def setup_logging(log_level: str) -> None:
    logging.basicConfig(
        level=getattr(logging, log_level.upper(), logging.INFO),
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )


# sends due event reminders in the background
async def process_reminders(bot: Bot) -> None:
    from app.services.reminders import (
        get_due_reminders,
        mark_reminder_failed,
        mark_reminder_sent,
    )
    from app.services.telegram_delivery import call_with_telegram_backoff

    while True:
        try:
            while True:
                async with async_session_maker() as session:
                    due_reminders = await get_due_reminders(session)
                    if not due_reminders:
                        break
                    reminder = due_reminders[0]
                    try:
                        text = f"⏰ **Reminder!**\n\nYour event **{reminder.event.title}** is coming up!"
                        await call_with_telegram_backoff(
                            lambda: bot.send_message(
                                reminder.user.telegram_id,
                                text,
                                parse_mode="Markdown",
                            ),
                            context=f"send reminder {reminder.id}",
                        )
                        await mark_reminder_sent(session, reminder.id)
                    except Exception as exc:
                        await mark_reminder_failed(session, reminder.id)
                        logging.error(
                            "failed to send reminder %s: %s", reminder.id, exc
                        )
                    await session.commit()
        except Exception as e:
            logging.error(f"error in reminder task: {e}")

        await asyncio.sleep(60)  # check every minute


# periodically refreshes all active dashboards to remove expired events
async def periodic_dashboard_sweep() -> None:
    """
    runs every 5 minutes and enqueues a refresh for every chat that has
    a dashboard message. this ensures expired events are removed automatically
    even if no user action triggered a refresh.
    """
    from app.services.dashboard_bus import get_all_active_dashboard_chat_ids, get_bus

    # initial delay to let the bot settle before first sweep
    await asyncio.sleep(60)

    while True:
        try:
            async with async_session_maker() as session:
                chat_ids = await get_all_active_dashboard_chat_ids(session)
                if chat_ids:
                    get_bus().schedule_refresh(chat_ids)
                    logging.getLogger(__name__).debug(
                        "dashboard sweep enqueued %d chats", len(chat_ids)
                    )
        except Exception as exc:
            logging.error(f"error in dashboard sweep: {exc}")

        await asyncio.sleep(300)  # every 5 minutes


# starts the telegram bot and routers
async def main() -> None:
    settings = get_settings()
    setup_logging(settings.log_level)

    bot = Bot(
        token=settings.bot_token.get_secret_value(),
        default=DefaultBotProperties(parse_mode=ParseMode.HTML),
    )

    # initialize the dashboard bus before routers so handlers can call get_bus()
    from app.services.dashboard_bus import init_bus
    from app.services.event_sync import (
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
    dispatcher.include_router(group_setup_router)
    dispatcher.include_router(admin_chat_router)
    # event management and moderation bot flows live in the flutter app;
    # the bot keeps the broadcast/dashboard flows: group setup + category
    # chooser (categories) and dashboard event pages (event_pages).
    # before start_router so its generic deep-link handler never sees link_ payloads
    dispatcher.include_router(telegram_link_router)
    dispatcher.include_router(start_router)
    dispatcher.include_router(event_pages_router)
    dispatcher.include_router(categories_router)

    reminder_task = None
    sweep_task = None
    sync_listener_task = None
    try:
        await bot.delete_webhook(drop_pending_updates=True)
        logging.getLogger(__name__).info("bot polling started")

        # start background tasks
        reminder_task = asyncio.create_task(process_reminders(bot), name="reminders")
        sweep_task = asyncio.create_task(
            periodic_dashboard_sweep(), name="dashboard_sweep"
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
