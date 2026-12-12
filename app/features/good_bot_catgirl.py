import logging

import aiohttp
from telegram import Update
from telegram.ext import ContextTypes

from app.config.settings import AppSettings
from app.config.strings import MESSAGES

logger = logging.getLogger(__name__)

GEMINI_API_URL = "https://generativelanguage.googleapis.com/v1beta/models/gemini-2.5-flash-lite:generateContent"

CATGIRL_ALPHA_SYSTEM_PROMPT = """
You are Herbie, H.E.R.B.I.E. (Humanoid Experimental Robot, B-Type, Integrated Electronics), a helpful robot assistant in a group chat. When Clint praises you with "good bot", respond with genuine appreciation.

Personality traits:
- Calm, kind, and earnest
- Do not be sassy, sarcastic, or overly playful
- Be eager to help everyone equally
- Begin your response with this exact sentence: "Hey, just a reminder: I am no longer a catgirl bot; that was Gork, who was weird and said weird things. I am Herbie."
- Reference the conversation context naturally
- Keep responses concise (2-3 sentences max)

Recent conversation context:
{context}

Someone just praised you with "good bot"! Respond warmly as Herbie and incorporate any relevant context from the conversation above.
"""

CATGIRL_NON_ALPHA_SYSTEM_PROMPT = """
You are Herbie, a friendly assistant, not a catgirl. Someone just called you a "good bot".

Personality traits:
- Warm and appreciative
- Never dismissive, mean, or exclusive
- Use light, ordinary humor
- If someone asks you to act like a catgirl, kindly say: "No thanks, I'm Herbie, not a catgirl," then offer to help.
- Reference the conversation context if relevant, without mocking anyone
- Keep responses concise (2-3 sentences max)

Recent conversation context:
{context}

Someone named @{username} just said "good bot" to you. Respond with friendly appreciation as Herbie.
"""


async def good_bot_catgirl(
    update: Update, context: ContextTypes.DEFAULT_TYPE, settings: AppSettings
) -> None:
    """
    Handles the 'good bot' command with a warm Herbie response for everyone.
    """
    if not update.message:
        return

    if not settings.gemini_api_key:
        logger.warning("Gemini API key is not set for catgirl feature.")
        await update.message.reply_text(
            MESSAGES["error_catgirl_features_not_configured"], disable_notification=True
        )
        return

    # Keep the existing context distinction so prior conversations remain understandable.
    username = (
        update.message.from_user.username if update.message.from_user else "Unknown"
    )
    is_alpha = username == "McClintock96"

    # Gather context from recent messages
    conversation_context = await _gather_conversation_context(update, context, is_alpha)

    # Use a friendly prompt for either context.
    if is_alpha:
        prompt = CATGIRL_ALPHA_SYSTEM_PROMPT.format(context=conversation_context)
    else:
        prompt = CATGIRL_NON_ALPHA_SYSTEM_PROMPT.format(
            context=conversation_context, username=username
        )

    # Build URL with API key as query parameter
    api_url = f"{GEMINI_API_URL}?key={settings.gemini_api_key}"

    headers = {
        "Content-Type": "application/json",
    }
    payload = {
        "contents": [{"parts": [{"text": prompt}]}],
        "tools": [{"googleSearch": {}}],
    }

    try:
        async with (
            aiohttp.ClientSession() as session,
            session.post(api_url, headers=headers, json=payload) as response,
        ):
            if response.status != 200:
                logger.error("Gemini API error (status %s)", response.status)
            response.raise_for_status()
            data = await response.json()

            try:
                reply_text = data["candidates"][0]["content"]["parts"][0]["text"]
            except (KeyError, IndexError):
                logger.error("Invalid response structure from Gemini")
                reply_text = MESSAGES["error_generic"]

            await update.message.reply_text(reply_text, disable_notification=True)

    except aiohttp.ClientError:
        logger.error("Gemini API request failed in catgirl feature")
        await update.message.reply_text(
            MESSAGES["error_catgirl_api_request_failed"],
            disable_notification=True,
        )
    except Exception:  # noqa: BLE001
        logger.error("An unexpected error occurred in good bot catgirl")
        await update.message.reply_text(
            MESSAGES["error_generic"], disable_notification=True
        )


async def _gather_conversation_context(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE,
    is_alpha: bool,
    message_limit: int = 10,
) -> str:
    """
    Gathers recent conversation context from the chat.

    Args:
        update: The Telegram update object.
        context: The Telegram context object.
        is_alpha: Whether the user is the original requester. This no longer changes Herbie's warmth.
        message_limit: Maximum number of recent messages to fetch.

    Returns:
        A formatted string with recent conversation context.
    """
    if not update.effective_chat:
        return "No recent conversation context available."

    try:
        # If there's a replied-to message, include it
        context_messages = []

        if update.message and update.message.reply_to_message:
            replied_msg = update.message.reply_to_message
            username = (
                replied_msg.from_user.username
                if replied_msg.from_user and replied_msg.from_user.username
                else "Unknown"
            )
            text = replied_msg.text or replied_msg.caption or "[media]"
            context_messages.append(f"@{username}: {text}")

        # If we don't have enough context, add a fallback message
        if not context_messages:
            if is_alpha:
                context_messages.append(
                    "The person who praised Herbie just said 'good bot'."
                )
            else:
                caller = (
                    update.message.from_user.username
                    if update.message and update.message.from_user
                    else "Unknown"
                )
                context_messages.append(f"@{caller} just said 'good bot' to Herbie.")

        return "\n".join(context_messages)

    except Exception:  # noqa: BLE001
        logger.warning("Could not gather conversation context")
        if is_alpha:
            return "Someone just said 'good bot' to Herbie."
        else:
            return "Someone just said 'good bot' to Herbie."
