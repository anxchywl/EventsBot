from __future__ import annotations

import logging
from typing import Any

from aiogram import Bot
from aiogram.client.session.aiohttp import AiohttpSession
from aiogram.exceptions import ClientDecodeError
from aiogram.methods import GetUpdates, Response, TelegramMethod
from aiogram.types import Update
from pydantic import ValidationError

from app.services import heartbeat

logger = logging.getLogger(__name__)


# telegram adds kinds of messages aiogram cannot read yet, one of them would fail
# the whole batch and be asked for again for ever
class PatientSession(AiohttpSession):
    def check_response(
        self, bot: Bot, method: TelegramMethod[Any], status_code: int, content: str
    ) -> Response[Any]:
        try:
            response = super().check_response(bot, method, status_code, content)
        except ClientDecodeError as error:
            if not isinstance(method, GetUpdates) or not isinstance(error.data, dict):
                raise
            response = Response[list[Update]](
                ok=True, result=_readable(bot, error.data.get("result"), error)
            )
        if isinstance(method, GetUpdates):
            heartbeat.beat("polling")
        return response


def _readable(bot: Bot, raw: Any, error: ClientDecodeError) -> list[Update]:
    if not isinstance(raw, list):
        raise error
    updates = []
    for item in raw:
        try:
            updates.append(Update.model_validate(item, context={"bot": bot}))
        except ValidationError:
            if not isinstance(item, dict) or not isinstance(item.get("update_id"), int):
                raise error from None
            # kept without its content, so the next request asks for what follows
            logger.warning(
                "skipped an unreadable update of kind %s",
                ", ".join(sorted(key for key in item if key != "update_id")),
            )
            updates.append(Update(update_id=item["update_id"]))
    return updates
