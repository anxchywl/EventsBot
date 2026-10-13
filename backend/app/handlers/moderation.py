import html
import logging

from aiogram import Bot, F, Router
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import CallbackQuery, Message
from aiogram.utils.keyboard import InlineKeyboardBuilder
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.models.event import Event
from app.models.enums import EventStatus
from app.services.rate_limit import check_bot_rate_limit
from app.services.event_cards import escape_and_fit_description
from app.services.events import get_event_by_id, get_pending_events, update_event_status
from app.services.event_sync import (
    acquire_event_lock,
    capture_event_snapshot,
    enqueue_event_sync,
)
from app.services.users import upsert_user_from_telegram

logger = logging.getLogger(__name__)
router = Router()


# tracks moderation reason input states
class ModerationState(StatesGroup):
    waiting_for_rejection_reason = State()
    waiting_for_changes_reason = State()


# builds moderation action buttons
def get_moderation_keyboard(event_id: int):
    builder = InlineKeyboardBuilder()
    builder.button(text="Approve", callback_data=f"mod_approve_{event_id}")
    builder.button(text="Reject", callback_data=f"mod_reject_{event_id}")
    builder.button(text="Needs Changes", callback_data=f"mod_changes_{event_id}")
    builder.adjust(1)
    return builder.as_markup()


# sends pending events to admins
# cmd moderate
@router.message(Command("moderate"))
async def cmd_moderate(message: Message, session: AsyncSession):
    settings = get_settings()
    if message.from_user.id not in settings.admin_ids:
        return

    pending_events = await get_pending_events(session)
    if not pending_events:
        await message.answer("No pending events to moderate.")
        return

    # render each pending event as a moderation card
    for event in pending_events:
        safe_title = html.escape(event.title)
        safe_name = html.escape(event.creator.first_name)
        safe_username = html.escape(event.creator.username or "none")
        safe_location = html.escape(event.location)
        date_str = event.event_date.strftime("%d.%m.%Y")
        time_str = event.event_time.strftime("%H:%M")

        def render_text(safe_desc: str) -> str:
            return (
                f"🔔 <b>Pending Event #{event.id}</b>\n\n"
                f"<b>Title:</b> {safe_title}\n"
                f"<b>User:</b> {safe_name} (@{safe_username})\n"
                f"<b>Category:</b> {event.category.name}\n"
                f"<b>Date:</b> {date_str} at {time_str}\n"
                f"<b>Location:</b> {safe_location}\n\n"
                f"<b>Description:</b>\n{safe_desc}"
            )

        safe_desc = (
            escape_and_fit_description(event.description, render_text)
            if event.poster_file_id
            else html.escape(event.description)
        )
        text = render_text(safe_desc)

        if event.poster_file_id:
            await message.answer_photo(
                event.poster_file_id,
                caption=text,
                reply_markup=get_moderation_keyboard(event.id),
                parse_mode="HTML",
            )
        else:
            await message.answer(
                text,
                reply_markup=get_moderation_keyboard(event.id),
                parse_mode="HTML",
            )


# approves an event or update draft
# process approve
@router.callback_query(F.data.startswith("mod_approve_"))
async def process_approve(callback: CallbackQuery, session: AsyncSession, bot: Bot):
    if not await check_bot_rate_limit(callback.from_user.id, "moderation", 120, 3600):
        await callback.answer(
            "Too many moderation actions. Try again later.", show_alert=True
        )
        return
    from app.config import get_settings

    settings = get_settings()
    admin = await upsert_user_from_telegram(session, callback.from_user)
    if callback.from_user.id not in settings.admin_ids and admin.role != "admin":
        await callback.answer("Unauthorized.", show_alert=True)
        return

    event_id = int(callback.data.split("_")[2])

    existing = await get_event_by_id(session, event_id)
    if not existing:
        await callback.answer("Event not found.", show_alert=True)
        return

    target_event_id = existing.parent_event_id or existing.id
    await acquire_event_lock(session, target_event_id)

    # re-fetch status inside the advisory lock to prevent double-moderation
    await session.refresh(existing)
    if existing.status != EventStatus.PENDING.value:
        await callback.answer("Already moderated.", show_alert=True)
        return

    snapshot = await capture_event_snapshot(session, target_event_id)

    event = await update_event_status(session, event_id, EventStatus.APPROVED, admin)
    if not event:
        await callback.answer("Event not found.", show_alert=True)
        return

    target_event = event
    is_update = event.parent_event_id is not None

    # apply draft updates to the parent event
    if is_update:
        # fetch parent event
        parent = await get_event_by_id(session, event.parent_event_id)
        if parent:
            # copy fields from draft to parent
            parent.title = event.title
            parent.description = event.description
            parent.event_date = event.event_date
            parent.event_time = event.event_time
            parent.location = event.location
            parent.category_id = event.category_id
            parent.organizer_name = event.organizer_name
            parent.poster_file_id = event.poster_file_id
            parent.registration_url = event.registration_url
            parent.status = EventStatus.APPROVED.value

            target_event = parent
            # delete the draft event
            await session.delete(event)

    await enqueue_event_sync(
        session,
        event_id=target_event.id,
        operation="approved",
        snapshot=snapshot,
    )

    from app.models.audit import AuditLog

    session.add(
        AuditLog(
            actor_user_id=admin.id,
            action="approve_event",
            target_type="event",
            target_id=str(target_event.id),
            metadata_json={"is_update": is_update, "original_event_id": event_id},
        )
    )

    # commit the status change first publishing errors must not roll this back
    await session.commit()

    # re-load target_event cleanly after commit so relationships are fresh
    target_event = await get_event_by_id(session, target_event.id)

    await callback.message.edit_reply_markup(reply_markup=None)
    await callback.message.answer(
        f"✅ {'Update' if is_update else 'Event'} #{event_id} has been approved."
    )

    # notify creator
    try:
        await bot.send_message(
            target_event.creator.telegram_id,
            f"🎉 Your {'update for' if is_update else 'event'} '{target_event.title}' has been approved and published!",
        )
    except Exception:
        pass

    await callback.answer("Approved. Sync queued.")


def _get_moderation_reason_keyboard():
    from aiogram.utils.keyboard import ReplyKeyboardBuilder

    builder = ReplyKeyboardBuilder()
    builder.button(text="Back")
    builder.button(text="Back to Menu")
    builder.adjust(2)
    return builder.as_markup(resize_keyboard=True)


async def _authorize_reason_button(
    callback: CallbackQuery, session: AsyncSession
) -> bool:
    if callback.from_user.id in get_settings().admin_ids:
        return True
    actor = await upsert_user_from_telegram(session, callback.from_user)
    if actor.role == "admin":
        return True
    await callback.answer("Unauthorized.", show_alert=True)
    return False


# asks for a rejection reason
# process reject button
@router.callback_query(F.data.startswith("mod_reject_"))
async def process_reject_button(
    callback: CallbackQuery, state: FSMContext, session: AsyncSession
):
    if not await check_bot_rate_limit(callback.from_user.id, "moderation", 120, 3600):
        await callback.answer(
            "Too many moderation actions. Try again later.", show_alert=True
        )
        return
    if not await _authorize_reason_button(callback, session):
        return
    event_id = int(callback.data.split("_")[2])
    await state.update_data(mod_event_id=event_id)
    await state.set_state(ModerationState.waiting_for_rejection_reason)
    await callback.message.answer(
        "Please send the **reason for rejection**:",
        reply_markup=_get_moderation_reason_keyboard(),
    )
    await callback.answer()


# asks for requested changes
# process changes button
@router.callback_query(F.data.startswith("mod_changes_"))
async def process_changes_button(
    callback: CallbackQuery, state: FSMContext, session: AsyncSession
):
    if not await check_bot_rate_limit(callback.from_user.id, "moderation", 120, 3600):
        await callback.answer(
            "Too many moderation actions. Try again later.", show_alert=True
        )
        return
    if not await _authorize_reason_button(callback, session):
        return
    event_id = int(callback.data.split("_")[2])
    await state.update_data(mod_event_id=event_id)
    await state.set_state(ModerationState.waiting_for_changes_reason)
    await callback.message.answer(
        "Please explain what **changes are needed**:",
        reply_markup=_get_moderation_reason_keyboard(),
    )
    await callback.answer()


# handles back navigation from rejection reason prompt
# handle reject back
@router.message(
    ModerationState.waiting_for_rejection_reason, F.text.in_({"Back", "Back to Menu"})
)
async def handle_reject_back(
    message: Message, state: FSMContext, session: AsyncSession
):
    from aiogram.types import ReplyKeyboardRemove

    data = await state.get_data()
    event_id = data.get("mod_event_id")
    if event_id:
        event = await session.get(Event, event_id)
        if event:
            await state.clear()
            await message.answer(
                "Rejection cancelled.",
                reply_markup=get_moderation_keyboard(event.id),
            )
            return
    await state.clear()
    await message.answer("Cancelled.")


# records a rejection reason
# process rejection reason
@router.message(ModerationState.waiting_for_rejection_reason, F.text)
async def process_rejection_reason(
    message: Message, state: FSMContext, session: AsyncSession
):
    from app.config import get_settings

    settings = get_settings()
    actor = await upsert_user_from_telegram(session, message.from_user)
    if message.from_user.id not in settings.admin_ids and actor.role != "admin":
        return

    data = await state.get_data()
    event_id = data["mod_event_id"]
    reason = message.text

    if len(reason) > 1000:
        await message.answer(
            "Reason is too long. Please keep it under 1000 characters."
        )
        return

    admin = await upsert_user_from_telegram(session, message.from_user)
    await acquire_event_lock(session, event_id)
    snapshot = await capture_event_snapshot(session, event_id)
    event = await update_event_status(
        session, event_id, EventStatus.REJECTED, admin, comment=reason
    )

    if not event:
        await message.answer("Event not found.")
        await state.clear()
        return

    is_update = event.parent_event_id is not None
    parent = None
    if is_update:
        parent = await get_event_by_id(session, event.parent_event_id)

    if is_update and parent:
        # delete the draft event row so only the parent event remains approved
        await session.delete(event)
        await enqueue_event_sync(
            session,
            event_id=event_id,
            operation="rejected",
            snapshot=snapshot,
        )
        await session.commit()
        await message.answer(
            f"❌ Update request for Event #{parent.id} has been rejected with reason: {reason}"
        )

        # notify creator
        try:
            await message.bot.send_message(
                parent.creator.telegram_id,
                f"❌ <b>The update request for your event '{html.escape(parent.title)}' has been rejected.</b>\n\n<b>Reason:</b> {html.escape(reason)}",
                parse_mode="HTML",
            )
        except Exception:
            pass
    else:
        await enqueue_event_sync(
            session,
            event_id=event_id,
            operation="rejected",
            snapshot=snapshot,
        )
        from app.models.audit import AuditLog

        session.add(
            AuditLog(
                actor_user_id=admin.id,
                action="reject_event",
                target_type="event",
                target_id=str(event_id),
                metadata_json={"reason": reason, "is_update": False},
            )
        )
        await session.commit()
        await message.answer(
            f"❌ Event #{event_id} has been rejected with reason: {reason}"
        )

        # notify creator
        try:
            await message.bot.send_message(
                event.creator.telegram_id,
                f"❌ <b>Your event '{html.escape(event.title)}' has been rejected.</b>\n\n<b>Reason:</b> {html.escape(reason)}",
                parse_mode="HTML",
            )
        except Exception:
            pass

    await state.clear()


# handles back navigation from changes reason prompt
# handle changes back
@router.message(
    ModerationState.waiting_for_changes_reason, F.text.in_({"Back", "Back to Menu"})
)
async def handle_changes_back(
    message: Message, state: FSMContext, session: AsyncSession
):
    from aiogram.types import ReplyKeyboardRemove

    data = await state.get_data()
    event_id = data.get("mod_event_id")
    if event_id:
        event = await session.get(Event, event_id)
        if event:
            await state.clear()
            await message.answer(
                "Changes request cancelled.",
                reply_markup=get_moderation_keyboard(event.id),
            )
            return
    await state.clear()
    await message.answer("Cancelled.")


# records a changes-request reason
# process changes reason
@router.message(ModerationState.waiting_for_changes_reason, F.text)
async def process_changes_reason(
    message: Message, state: FSMContext, session: AsyncSession
):
    from app.config import get_settings

    settings = get_settings()
    actor = await upsert_user_from_telegram(session, message.from_user)
    if message.from_user.id not in settings.admin_ids and actor.role != "admin":
        return

    data = await state.get_data()
    event_id = data["mod_event_id"]
    reason = message.text

    if len(reason) > 1000:
        await message.answer(
            "Reason is too long. Please keep it under 1000 characters."
        )
        return

    admin = await upsert_user_from_telegram(session, message.from_user)
    await acquire_event_lock(session, event_id)
    snapshot = await capture_event_snapshot(session, event_id)
    event = await update_event_status(
        session, event_id, EventStatus.NEEDS_CHANGES, admin, comment=reason
    )

    if not event:
        await message.answer("Event not found.")
        await state.clear()
        return

    await enqueue_event_sync(
        session,
        event_id=event_id,
        operation="needs_changes",
        snapshot=snapshot,
    )
    from app.models.audit import AuditLog

    session.add(
        AuditLog(
            actor_user_id=admin.id,
            action="needs_changes_event",
            target_type="event",
            target_id=str(event_id),
            metadata_json={"reason": reason},
        )
    )
    await session.commit()
    await message.answer(
        f"📝 Event #{event_id} marked as 'Needs Changes' with reason: {reason}"
    )

    # notify creator, with a deep link back into the flutter app to edit
    try:
        from app.services.telegram_links import (
            build_event_deep_link,
            build_telegram_miniapp_direct_link,
        )

        bot_user = await message.bot.get_me()
        edit_link = build_telegram_miniapp_direct_link(
            bot_username=bot_user.username,
            miniapp_short_name=settings.telegram_miniapp_short_name,
            public_token=event.public_token,
        ) or build_event_deep_link(
            bot_username=bot_user.username,
            public_token=event.public_token,
        )

        reply_markup = None
        if edit_link:
            builder = InlineKeyboardBuilder()
            builder.button(text="Edit event", url=edit_link)
            reply_markup = builder.as_markup()

        await message.bot.send_message(
            event.creator.telegram_id,
            f"📝 <b>Your event '{html.escape(event.title)}' requires changes.</b>\n\n<b>Admin's note:</b> {html.escape(reason)}",
            parse_mode="HTML",
            reply_markup=reply_markup,
        )
    except Exception:
        pass

    await state.clear()
