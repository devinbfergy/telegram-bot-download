"""Parse, persist, and deliver one-time messages requested through Herbie."""

from __future__ import annotations

import calendar
import logging
import re
from dataclasses import dataclass
from datetime import UTC, datetime
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from telegram import Update
from telegram.ext import ContextTypes

from app.config.settings import AppSettings
from app.utils.database import (
    ScheduledMessage,
    create_scheduled_message,
    get_pending_scheduled_messages,
    mark_scheduled_message_sent,
)

logger = logging.getLogger(__name__)

_SCHEDULE_PATTERN = re.compile(
    r"""
    automatic\s+message\s+to\s+@(?P<target>[A-Za-z0-9_]+)
    \s+telling\s+(?:him|her|them)\s+[\"“](?P<message>.+?)[\"”]
    \s+and\s+have\s+it\s+send\s+on\s+the\s+(?P<day>\d{1,2})
    (?:st|nd|rd|th)?\s+of\s+(?P<month>[A-Za-z]+)\s+at\s+
    (?P<hour>\d{1,2})(?::(?P<minute>\d{2}))?\s*(?P<ampm>am|pm)
    """,
    re.IGNORECASE | re.DOTALL | re.VERBOSE,
)


@dataclass(frozen=True, slots=True)
class ParsedSchedule:
    target_username: str
    message_text: str
    send_at: datetime


def parse_schedule_request(
    text: str, timezone_name: str = "UTC", now: datetime | None = None
) -> ParsedSchedule | None:
    """Parse the supported natural-language one-time schedule form."""
    match = _SCHEDULE_PATTERN.search(text)
    if not match:
        return None

    try:
        zone = ZoneInfo(timezone_name)
    except ZoneInfoNotFoundError:
        raise ValueError(f"Unknown BOT_TIMEZONE: {timezone_name}") from None

    current = now.astimezone(zone) if now else datetime.now(zone)
    month_name = match.group("month").lower()
    month = next(
        (
            number
            for number, name in enumerate(calendar.month_name)
            if name.lower() == month_name
        ),
        None,
    )
    if month is None:
        return None

    hour = int(match.group("hour"))
    minute = int(match.group("minute") or 0)
    if not 1 <= hour <= 12 or minute > 59:
        return None
    if match.group("ampm").lower() == "pm" and hour != 12:
        hour += 12
    elif match.group("ampm").lower() == "am" and hour == 12:
        hour = 0

    try:
        send_at = datetime(
            current.year,
            month,
            int(match.group("day")),
            hour,
            minute,
            tzinfo=zone,
        )
    except ValueError:
        return None

    if send_at <= current:
        send_at = send_at.replace(year=send_at.year + 1)

    return ParsedSchedule(
        target_username=match.group("target"),
        message_text=match.group("message").strip(),
        send_at=send_at,
    )


def _job_data(message: ScheduledMessage) -> dict[str, object]:
    return {
        "id": message.id,
        "chat_id": message.chat_id,
        "target_username": message.target_username,
        "message_text": message.message_text,
    }


async def schedule_message(
    update: Update, context: ContextTypes.DEFAULT_TYPE, settings: AppSettings
) -> None:
    if not update.message or not update.effective_chat:
        return

    request = parse_schedule_request(update.message.text or "", settings.bot_timezone)
    if request is None:
        await update.message.reply_text(
            "I could not parse that schedule. Please use: set an automatic message "
            'to @username telling him "message" and have it send on the 12th '
            "of December at 7pm."
        )
        return

    job_queue = context.job_queue
    if job_queue is None:
        await update.message.reply_text(
            "Scheduled messages are not available right now."
        )
        return

    message_id = await create_scheduled_message(
        str(settings.db_path),
        update.effective_chat.id,
        request.target_username,
        request.message_text,
        request.send_at.timestamp(),
    )
    job_queue.run_once(
        deliver_scheduled_message,
        when=request.send_at,
        data={
            "id": message_id,
            "chat_id": update.effective_chat.id,
            "target_username": request.target_username,
            "message_text": request.message_text,
            "db_path": str(settings.db_path),
        },
        name=f"scheduled_message_{message_id}",
    )
    await update.message.reply_text(
        f"Scheduled for {request.send_at:%Y-%m-%d %I:%M %p} "
        f"({settings.bot_timezone}): @{request.target_username} {request.message_text}"
    )


async def deliver_scheduled_message(context: ContextTypes.DEFAULT_TYPE) -> None:
    data = context.job.data
    try:
        await context.bot.send_message(
            chat_id=data["chat_id"],
            text=f"@{data['target_username']} {data['message_text']}",
        )
        await mark_scheduled_message_sent(data["db_path"], data["id"])
    except Exception:
        logger.exception("scheduled message delivery failed: id=%s", data.get("id"))


def register_pending_scheduled_messages(application, settings: AppSettings) -> None:
    """Restore pending one-time jobs after application startup."""
    job_queue = getattr(application, "job_queue", None)
    if job_queue is None:
        return
    for message in get_pending_scheduled_messages(str(settings.db_path)):
        job_queue.run_once(
            deliver_scheduled_message,
            when=datetime.fromtimestamp(message.send_at, tz=UTC),
            data={**_job_data(message), "db_path": str(settings.db_path)},
            name=f"scheduled_message_{message.id}",
        )
