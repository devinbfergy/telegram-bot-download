from app.features.mention_responder import _SYSTEM_PROMPT


def test_herbie_personality_is_kind_and_not_sassy():
    prompt = _SYSTEM_PROMPT.lower()
    assert "humanoid experimental robot" in prompt
    assert "never be mean" in prompt
    assert "kind" in prompt
    assert "dunk on people" in prompt
    assert "not sassy" in prompt
    assert "never be mean, cruel, dismissive, sarcastic, or condescending" in prompt
    assert "do not force jokes" in prompt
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


def test_herbie_handles_gork_references_without_changing_persona():
    prompt = _SYSTEM_PROMPT.lower()
    assert "formerly known as gork" in prompt
    assert "different personality" in prompt
