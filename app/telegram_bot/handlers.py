import logging
import re

from telegram import Update
from telegram.ext import ContextTypes

from app.config.settings import BOT_MENTION_PATTERN, AppSettings
from app.config.strings import MESSAGES
from app.features.ai_truth_check import ai_truth_check
from app.features.github_issue import open_github_issue
from app.features.good_bot_catgirl import good_bot_catgirl
from app.features.mention_responder import respond_to_mention
from app.features.reprocess_bad_bot import reprocess_bad_bot
from app.features.scheduled_messages import schedule_message
from app.features.user_memory import show_user_memory
from app.media.detectors import (
    is_image_url,
    is_known_media_host,
    is_tiktok_photo_url,
    is_video_url,
)
from app.media.downloader import Downloader
from app.telegram_bot.status_messenger import StatusMessenger
from app.utils.concurrency import run_blocking
from app.utils.database import (
    get_recent_download_issues,
    record_user_interaction,
    store_message,
)
from app.utils.validation import extract_url, is_chat_allowed

logger = logging.getLogger(__name__)


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Sends a welcome message when the /start command is issued."""
    await update.message.reply_html(MESSAGES["start"], disable_notification=True)


async def handle_message(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """
    Handles incoming text messages, extracts a URL, and attempts to download the media.
    """
    logger.info(f"handle_message called with update: {update.update_id}")

    if not update.message or not update.message.text:
        logger.info("No message or text, returning")
        return

    url = extract_url(update.message.text)
    logger.info(f"Extracted URL: {url}")

    if not url:
        logger.info("No URL found, returning")
        return

    settings: AppSettings = context.application.settings["app_settings"]
    message_thread_id = update.message.message_thread_id if update.message else None
    status_messenger = StatusMessenger(
        bot=context.bot,
        chat_id=update.effective_chat.id,
        settings=settings,
        message_thread_id=message_thread_id,
    )
    downloader = Downloader(settings, status_messenger)

    try:
        if is_tiktok_photo_url(url):
            await status_messenger.send_message(MESSAGES["tiktok_photo_alert"])
        elif (
            await run_blocking(is_video_url, url, settings.timeouts["yt_dlp"])
            or is_image_url(url)
            or is_known_media_host(url)
        ):
            await status_messenger.send_message(MESSAGES["link_alert"])
        else:
            logger.info(f"Ignoring non-media URL: {url}")
            return

        await downloader.download_and_send_media(url, update.message)

    except Exception:
        # The downloader class should handle its own errors and status messages.
        # This is a final fallback.
        logger.exception("Unhandled error in handle_message for URL %s", url)
        await status_messenger.show_terminal_error(MESSAGES["error_generic"])
    finally:
        if (
            status_messenger.has_active_message()
            and not status_messenger.has_terminal_error()
        ):
            await status_messenger.delete_status_message()


async def handle_bad_bot_reply(
    update: Update, context: ContextTypes.DEFAULT_TYPE
) -> None:
    """
    Handles replies with 'bad bot' to a video message.
    """
    logger.info(f"handle_bad_bot_reply called with update: {update.update_id}")

    if not update.message:
        logger.info("handle_bad_bot_reply: No message, returning")
        return

    logger.info(
        f"handle_bad_bot_reply: Has reply_to_message: {update.message.reply_to_message is not None}"
    )

    if not update.message.reply_to_message:
        logger.info("handle_bad_bot_reply: No reply, returning")
        return

    if "bad bot" not in update.message.text.lower():
        logger.info("handle_bad_bot_reply: Not a 'bad bot' message, returning")
        return

    logger.info("handle_bad_bot_reply: Processing 'bad bot' message")
    settings: AppSettings = context.application.settings["app_settings"]
    await reprocess_bad_bot(update, context, settings)


async def handle_good_bot_reply(
    update: Update, context: ContextTypes.DEFAULT_TYPE
) -> None:
    """
    Handles 'good bot' messages from @McClintock96.
    """
    logger.info(f"handle_good_bot_reply called with update: {update.update_id}")

    if not update.message or not update.message.text:
        logger.info("handle_good_bot_reply: No message or text, returning")
        return

    if "good bot" not in update.message.text.lower():
        logger.info("handle_good_bot_reply: Not a 'good bot' message, returning")
        return

    logger.info("handle_good_bot_reply: Processing 'good bot' message")

    settings: AppSettings = context.application.settings["app_settings"]
    await good_bot_catgirl(update, context, settings)


async def handle_schedule_message(
    update: Update, context: ContextTypes.DEFAULT_TYPE
) -> None:
    """Handle a one-time automatic message request."""
    if not update.message or not update.message.text:
        return
    settings: AppSettings = context.application.settings["app_settings"]
    await schedule_message(update, context, settings)


async def handle_gork_is_this_real(
    update: Update, context: ContextTypes.DEFAULT_TYPE
) -> None:
    """
    Handles replies with '@gork is this real'.
    """
    logger.info(f"handle_gork_is_this_real called with update: {update.update_id}")

    if not update.message or not update.message.reply_to_message:
        logger.info("handle_gork_is_this_real: No message or no reply, returning")
        return

    if not re.search(
        rf"@{BOT_MENTION_PATTERN}\s+is\s+this\s+real",
        update.message.text,
        re.IGNORECASE,
    ):
        logger.info(
            "handle_gork_is_this_real: Not a '@gork is this real' message, returning"
        )
        return

    logger.info("handle_gork_is_this_real: Processing '@gork is this real' message")
    settings: AppSettings = context.application.settings["app_settings"]
    await ai_truth_check(update, context, settings)


async def handle_gork_open_issue(
    update: Update, context: ContextTypes.DEFAULT_TYPE
) -> None:
    """
    Handles '@gork open issue' or '@gork open an issue' commands.
    Creates a GitHub issue from recent chat messages.
    """
    logger.info(f"handle_gork_open_issue called with update: {update.update_id}")

    if not update.message or not update.message.text:
        logger.info("handle_gork_open_issue: No message or text, returning")
        return

    message_text = update.message.text.lower()

    if not re.search(
        rf"@{BOT_MENTION_PATTERN}\s+open\s+(an\s+)?issue",
        message_text,
        re.IGNORECASE,
    ):
        logger.info(
            "handle_gork_open_issue: Not a '@gork open issue' message, returning"
        )
        return

    logger.info("handle_gork_open_issue: Processing '@gork open issue' message")
    settings: AppSettings = context.application.settings["app_settings"]
    await open_github_issue(update, context, settings)


async def handle_guys_being_dudes_bot(
    update: Update, context: ContextTypes.DEFAULT_TYPE
) -> None:
    """
    Handles messages from @guys_being_dudes_bot and responds with a greeting.
    """
    logger.info(f"handle_guys_being_dudes_bot called with update: {update.update_id}")

    if not update.message:
        logger.info("handle_guys_being_dudes_bot: No message, returning")
        return

    if not update.message.from_user:
        logger.info("handle_guys_being_dudes_bot: No from_user, returning")
        return

    username = update.message.from_user.username
    is_bot = update.message.from_user.is_bot

    logger.info(f"handle_guys_being_dudes_bot: username={username}, is_bot={is_bot}")

    if is_bot and username == "guys_being_dudes_bot":
        logger.info(
            "handle_guys_being_dudes_bot: Detected message from guys_being_dudes_bot"
        )
        await update.message.reply_text(
            MESSAGES["guys_being_dudes_response"], disable_notification=True
        )


async def handle_user_memory(
    update: Update, context: ContextTypes.DEFAULT_TYPE
) -> None:
    """
    Handles '@gork memory' or '@guys_being_dudes_bot memory'.
    Spits out memories stored for the sender (or the replied-to user).
    """
    logger.info(f"handle_user_memory called with update: {update.update_id}")

    if not update.message:
        return

    settings: AppSettings = context.application.settings["app_settings"]
    await show_user_memory(update, context, settings)


async def handle_download_issues(
    update: Update, context: ContextTypes.DEFAULT_TYPE
) -> None:
    """
    Handles '@gork failed' or '@gork issues' to show recent download problems.
    """
    logger.info(f"handle_download_issues called with update: {update.update_id}")

    if not update.message:
        return

    settings: AppSettings = context.application.settings["app_settings"]
    db_path = str(settings.db_path)
    chat_id = update.effective_chat.id if update.effective_chat else 0

    issues = await get_recent_download_issues(
        db_path, chat_id=chat_id, hours=24.0, limit=5
    )
    if not issues:
        await update.message.reply_text(
            "Clean record! No failed downloads or incomplete albums tracked recently.",
            disable_notification=True,
        )
        return

    lines = ["Here are the recent download issues tracked in this chat:"]
    for issue in issues:
        sender = (
            issue.first_name
            or (f"@{issue.username}" if issue.username else None)
            or "someone"
        )
        if issue.issue_type == "incomplete_album":
            msg = (
                f"• [Incomplete Album] {issue.url}\n"
                f"  (only got {issue.downloaded_items or 0} of {issue.total_items or '?'} photos/items, requested by {sender})"
            )
        else:
            reason = issue.error_message or "Download failed"
            msg = f"• [Failed] {issue.url}\n  (reason: {reason}, requested by {sender})"
        lines.append(msg)

    lines.append(
        "Tip: Tag me with '@herbie open issue' (or the legacy '@gork open issue') if you want me to file a GitHub bug report for any of these."
    )
    await update.message.reply_text("\n\n".join(lines), disable_notification=True)


async def handle_mention(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """
    Handles generic @gork mentions (not covered by more specific handlers).
    Uses Gemini with the last 10 minutes of chat history as context.
    """
    logger.info(f"handle_mention called with update: {update.update_id}")

    if not update.message or not update.message.text:
        return

    settings: AppSettings = context.application.settings["app_settings"]
    await respond_to_mention(update, context, settings)


async def handle_guys_being_dudes_mention(
    update: Update, context: ContextTypes.DEFAULT_TYPE
) -> None:
    """
    Handles messages from @guys_being_dudes_bot using Gemini with chat history.
    Replaces the static 'sup dude 🤙' reply with a context-aware Gemini response.
    """
    logger.info(
        f"handle_guys_being_dudes_mention called with update: {update.update_id}"
    )

    if not update.message or not update.message.from_user:
        return

    username = update.message.from_user.username
    is_bot = update.message.from_user.is_bot

    if not (is_bot and username == "guys_being_dudes_bot"):
        return

    logger.info("handle_guys_being_dudes_mention: responding to guys_being_dudes_bot")
    settings: AppSettings = context.application.settings["app_settings"]
    await respond_to_mention(update, context, settings)


async def log_message_to_db(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """
    Passively logs every text message or caption to SQLite for use as conversation context.
    Runs in its own handler group so it never interferes with other handlers.
    """
    if not update.message:
        return

    text = update.message.text or update.message.caption
    if not text:
        return

    chat_id = update.effective_chat.id
    user = update.message.from_user
    user_id = user.id if user else None
    username = user.username if user else None
    first_name = user.first_name if user else None

    settings: AppSettings = context.application.settings["app_settings"]
    if not is_chat_allowed(update, settings):
        return

    db_path = str(settings.db_path)

    try:
        await store_message(db_path, chat_id, user_id, username, first_name, text)
        if user_id is not None and getattr(settings, "user_memory_enabled", True):
            await record_user_interaction(
                db_path, user_id, username, first_name, chat_id=chat_id
            )
    except Exception:
        logger.exception("log_message_to_db: failed to store message")
