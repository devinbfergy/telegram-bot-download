from __future__ import annotations

from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from app.config.settings import AppSettings
from app.features.event_memory import (
    get_event_memory_prompt_block,
    parse_event_response,
    update_all_event_memories,
)
from app.utils.database import (
    get_recent_event_memories,
    init_db_sync,
    upsert_event_memory,
)


@pytest.fixture
def temp_db(tmp_path: Path) -> str:
    path = str(tmp_path / "events.db")
    init_db_sync(path)
    return path


def test_parse_event_response_accepts_json_fence():
    events = parse_event_response(
        '```json\n[{"title":"Beach trip","when":"Saturday",'
        '"where":"Cape May","people":["Alex"],"items":"Sam brings chairs",'
        '"details":null}]\n```'
    )
    assert events == [
        {
            "title": "Beach trip",
            "when": "Saturday",
            "where": "Cape May",
            "people": "Alex",
            "items": "Sam brings chairs",
            "details": None,
        }
    ]


@pytest.mark.asyncio
async def test_event_storage_is_chat_scoped(temp_db: str):
    await upsert_event_memory(
        temp_db, 10, "wedding", "Wedding", "June 1", "Venue", "Everyone", "Cake", None
    )
    assert len(await get_recent_event_memories(temp_db, 10)) == 1
    assert await get_recent_event_memories(temp_db, 20) == []
    block = await get_event_memory_prompt_block(temp_db, 10)
    assert "Wedding" in block
    assert "June 1" in block
    assert "Cake" in block


@pytest.mark.asyncio
@patch("app.features.event_memory._call_gemini", new_callable=AsyncMock)
async def test_update_all_event_memories(mock_gemini, temp_db: str):
    mock_gemini.return_value = (
        '[{"title":"Game night","when":"Friday 7 PM","where":"my place",'
        '"people":"Alex, Sam","items":"Alex brings snacks","details":null}]'
    )
    settings = AppSettings(
        gemini_api_key="key",
        db_path=Path(temp_db),
        allowed_chat_ids={42},
        event_memory_window_hours=24,
    )
    from app.utils.database import store_message

    await store_message(temp_db, 42, 1, "alex", "Alex", "game night Friday")
    stats = await update_all_event_memories(settings)
    assert stats == {"updated": 1, "total_chats": 1}
    event = (await get_recent_event_memories(temp_db, 42))[0]
    assert event.items == "Alex brings snacks"


def test_event_job_is_registered_even_if_user_memory_is_disabled():
    from app.telegram_bot.router import register_jobs

    app = MagicMock()
    app.settings = {
        "app_settings": AppSettings(
            user_memory_enabled=False, event_memory_enabled=True
        )
    }
    app.job_queue.run_repeating = MagicMock()
    register_jobs(app)
    callbacks = [
        call.kwargs["callback"] for call in app.job_queue.run_repeating.call_args_list
    ]
    assert any(callback.__name__ == "event_memory_cron_job" for callback in callbacks)
