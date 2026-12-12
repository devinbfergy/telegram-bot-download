from datetime import UTC, datetime

import pytest

from app.features.scheduled_messages import parse_schedule_request
from app.utils.database import (
    create_scheduled_message,
    get_pending_scheduled_messages,
    init_db_sync,
    mark_scheduled_message_sent,
)


def test_parse_scheduled_message_request():
    result = parse_schedule_request(
        "@herbie can you set an automatic message to @Boilerbrojoe telling him "
        "“you want me” and have it send on the 12th of December at 7pm",
        now=datetime(2026, 12, 11, 22, 14, tzinfo=UTC),
    )

    assert result is not None
    assert result.target_username == "Boilerbrojoe"
    assert result.message_text == "you want me"
    assert result.send_at.isoformat() == "2026-12-12T19:00:00+00:00"


def test_parse_past_date_uses_next_year():
    result = parse_schedule_request(
        'set an automatic message to @someone telling them "hello" and have it '
        "send on the 1st of January at 9am",
        now=datetime(2026, 12, 11, tzinfo=UTC),
    )

    assert result is not None
    assert result.send_at.year == 2027


@pytest.mark.asyncio
async def test_scheduled_messages_are_persisted_until_sent(tmp_path):
    db_path = str(tmp_path / "messages.db")
    init_db_sync(db_path)

    message_id = await create_scheduled_message(
        db_path, 42, "Boilerbrojoe", "you want me", 1_800_000_000
    )
    pending = get_pending_scheduled_messages(db_path)

    assert pending[0].id == message_id
    assert pending[0].target_username == "Boilerbrojoe"

    await mark_scheduled_message_sent(db_path, message_id)
    assert get_pending_scheduled_messages(db_path) == []
