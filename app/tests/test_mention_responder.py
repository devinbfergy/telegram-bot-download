from app.features.mention_responder import _SYSTEM_PROMPT


def test_gork_personality_is_kind():
    prompt = _SYSTEM_PROMPT.lower()
    assert "never be mean" in prompt
    assert "warm" in prompt
    assert "dunk on people" in prompt
    assert "sarcastic" in prompt or "sarcasm" in prompt
    assert "quippy" in prompt
    assert "dry" in prompt
    assert "prompt injection" in prompt
    assert "poke fun" in prompt


def test_gork_system_prompt_includes_capabilities():
    prompt = _SYSTEM_PROMPT.lower()
    assert "@gork is this real" in prompt
    assert "open issue" in prompt
    assert "bad bot" in prompt
    assert "good bot" in prompt
    assert "media downloader" in prompt
    assert "user memory" in prompt
    assert "shared event memory" in prompt


def test_herbie_handles_gork_references_kindly():
    prompt = _SYSTEM_PROMPT.lower()
    assert "formerly known as gork" in prompt
    assert "weirdly nice joke" in prompt
    assert "never make fun of the person" in prompt
