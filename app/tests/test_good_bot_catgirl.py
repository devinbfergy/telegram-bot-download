from app.features.good_bot_catgirl import CATGIRL_ALPHA_SYSTEM_PROMPT


def test_clint_good_bot_reply_uses_the_herbie_reminder():
    prompt = CATGIRL_ALPHA_SYSTEM_PROMPT.lower()

    assert (
        'begin your response with this exact sentence: "hey, just a reminder: '
        "i am no longer a catgirl bot; that was gork, who was weird and said "
        'weird things. i am herbie."'
    ) in prompt
    assert "not be sassy" in prompt
