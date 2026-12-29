from app.handlers.admin_chat import router as admin_chat_router
from app.handlers.dashboard_events import router as dashboard_events_router
from app.handlers.event_pages import router as event_pages_router
from app.handlers.group_settings import router as group_settings_router
from app.handlers.group_setup import router as group_setup_router
from app.handlers.review import router as review_router
from app.handlers.start import router as start_router
from app.handlers.telegram_link import router as telegram_link_router

# exports routers used by app startup
__all__ = (
    "admin_chat_router",
    "group_setup_router",
    "group_settings_router",
    "start_router",
    "telegram_link_router",
    "review_router",
    "event_pages_router",
    "dashboard_events_router",
)
