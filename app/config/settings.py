from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

# Basic env loading (could later use python-dotenv)


def _get(name: str, default: str | None = None, required: bool = False) -> str:
    val = os.getenv(name, default)
    if required and (val is None or val == ""):
        raise RuntimeError(f"Missing required environment variable: {name}")
    return val or ""


BASE_DIR = Path(os.getenv("APP_BASE_DIR", Path.cwd()))
DOWNLOAD_BASE_DIR = BASE_DIR / "downloads"
DOWNLOAD_BASE_DIR.mkdir(parents=True, exist_ok=True)

# Telegram limits
TELEGRAM_FILE_LIMIT_MB = 50
TELEGRAM_FILE_LIMIT_BYTES = TELEGRAM_FILE_LIMIT_MB * 1024 * 1024
TELEGRAM_UPLOAD_TIMEOUT = 120  # seconds
TELEGRAM_READ_TIMEOUT = 120  # seconds
TELEGRAM_WRITE_TIMEOUT = 120  # seconds

# Media file extensions
MEDIA_VIDEO_EXTENSIONS = {".mp4", ".mkv", ".webm", ".mov", ".avi", ".flv", ".wmv"}
MEDIA_IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png", ".gif", ".webp", ".bmp", ".tiff"}
MEDIA_AUDIO_EXTENSIONS = {".mp3", ".m4a", ".aac", ".ogg", ".wav", ".flac"}

# External tool timeouts
TIMEOUTS = {
    "yt_dlp": 600,
    "gallery_dl": 600,
    "ffmpeg": 900,
}

FROZEN_FRAME = {
    "sample_interval": 15,
    "similarity_threshold": 0.995,
}

SLIDESHOW = {
    "frame_duration": 2.5,
    "transition": "fade",
}

SLIDESHOW_MAX_IMAGES = 60
TELEGRAM_MAX_MEDIA_GROUP_SIZE = 10

LOG_LEVEL = _get("LOG_LEVEL", "INFO")
LOG_JSON = _get("LOG_JSON", "0") in {"1", "true", "True"}

API_TOKEN = _get("API_TOKEN", required=False)
GEMINI_API_KEY = _get("GEMINI_API_KEY", required=False)
AI_TRUTH_CHECK_ENABLED = _get("AI_TRUTH_CHECK_ENABLED", "0") in {"1", "true", "True"}

# Herbie is the public bot identity. Legacy mentions remain accepted while users
# update saved Telegram shortcuts and group-chat habits.
BOT_NAME = _get("BOT_NAME", "Herbie")
BOT_MENTION = _get("BOT_MENTION", "herbie").lstrip("@")
BOT_MENTION_ALIASES = frozenset({BOT_MENTION, "gork", "guys_being_dudes_bot"})
BOT_MENTION_PATTERN = "(?:" + "|".join(sorted(BOT_MENTION_ALIASES)) + ")"

INSTAGRAM_SESSIONID = _get("INSTAGRAM_SESSIONID", required=False)
# Netscape cookies.txt kept fresh by scripts/instagram_session/refresh_session.py
# and mounted into the container. Takes precedence over INSTAGRAM_SESSIONID.
INSTAGRAM_COOKIE_FILE = _get("INSTAGRAM_COOKIE_FILE", required=False)

# GitHub settings
GITHUB_TOKEN = _get("GITHUB_TOKEN", required=False)
GITHUB_REPO = _get("GITHUB_REPO", required=False)  # Format: "owner/repo"

# SQLite message store (mounted volume keeps it across container restarts)
SQLITE_DB_PATH = Path(_get("SQLITE_DB_PATH", "/data/bot_messages.db"))

# User memory feature settings
USER_MEMORY_ENABLED = _get("USER_MEMORY_ENABLED", "1") in {"1", "true", "True"}
USER_MEMORY_INTERVAL_HOURS = float(_get("USER_MEMORY_INTERVAL_HOURS", "24.0"))
USER_MEMORY_WINDOW_HOURS = float(_get("USER_MEMORY_WINDOW_HOURS", "24.0"))

# Shared event memory settings
EVENT_MEMORY_ENABLED = _get("EVENT_MEMORY_ENABLED", "1") in {"1", "true", "True"}
EVENT_MEMORY_INTERVAL_HOURS = float(_get("EVENT_MEMORY_INTERVAL_HOURS", "6.0"))
EVENT_MEMORY_WINDOW_HOURS = float(_get("EVENT_MEMORY_WINDOW_HOURS", "168.0"))

# Scheduled message settings. Times in user requests are interpreted here.
BOT_TIMEZONE = _get("BOT_TIMEZONE", "America/Chicago")

# Chat allowlist settings
# 1. Guys* Being Dudes: -1001400184101
# 3. Clints (Sams) wedding: -5199749336
DEFAULT_ALLOWED_CHAT_IDS = "-1001400184101,-5199749336"
ALLOWED_CHAT_IDS_RAW = _get("ALLOWED_CHAT_IDS", DEFAULT_ALLOWED_CHAT_IDS)
ALLOWED_CHAT_IDS = {
    int(cid.strip()) for cid in ALLOWED_CHAT_IDS_RAW.split(",") if cid.strip()
}

ADMIN_USERNAMES_RAW = _get("ADMIN_USERNAMES", "megadevx")
ADMIN_USERNAMES = {
    u.strip().lower().lstrip("@") for u in ADMIN_USERNAMES_RAW.split(",") if u.strip()
}

ADMIN_USER_IDS_RAW = _get("ADMIN_USER_IDS", "625304326")
ADMIN_USER_IDS = {
    int(uid.strip()) for uid in ADMIN_USER_IDS_RAW.split(",") if uid.strip()
}


@dataclass(slots=True)
class AppSettings:
    api_token: str = API_TOKEN
    gemini_api_key: str = GEMINI_API_KEY
    download_dir: Path = DOWNLOAD_BASE_DIR
    log_level: str = LOG_LEVEL
    log_json: bool = LOG_JSON
    timeouts: dict[str, int] = None  # type: ignore
    ai_truth_check_enabled: bool = AI_TRUTH_CHECK_ENABLED

    # Instagram authentication
    instagram_sessionid: str = INSTAGRAM_SESSIONID
    instagram_cookie_file: str = INSTAGRAM_COOKIE_FILE

    # GitHub settings
    github_token: str = GITHUB_TOKEN
    github_repo: str = GITHUB_REPO

    # SQLite message store
    db_path: Path = SQLITE_DB_PATH

    # User memory settings
    user_memory_enabled: bool = USER_MEMORY_ENABLED
    user_memory_interval_hours: float = USER_MEMORY_INTERVAL_HOURS
    user_memory_window_hours: float = USER_MEMORY_WINDOW_HOURS

    # Shared event memory settings
    event_memory_enabled: bool = EVENT_MEMORY_ENABLED
    event_memory_interval_hours: float = EVENT_MEMORY_INTERVAL_HOURS
    event_memory_window_hours: float = EVENT_MEMORY_WINDOW_HOURS

    # Scheduled messages
    bot_timezone: str = BOT_TIMEZONE

    # Chat allowlist settings
    allowed_chat_ids: set[int] = None  # type: ignore
    admin_usernames: set[str] = None  # type: ignore
    admin_user_ids: set[int] = None  # type: ignore

    # Telegram settings
    telegram_max_video_size: int = TELEGRAM_FILE_LIMIT_BYTES
    telegram_upload_timeout: int = TELEGRAM_UPLOAD_TIMEOUT
    telegram_read_timeout: int = TELEGRAM_READ_TIMEOUT
    telegram_write_timeout: int = TELEGRAM_WRITE_TIMEOUT

    # Media file extensions
    media_video_extensions: set[str] = None  # type: ignore
    media_image_extensions: set[str] = None  # type: ignore
    media_audio_extensions: set[str] = None  # type: ignore

    # Media limits
    slideshow_max_images: int = SLIDESHOW_MAX_IMAGES
    telegram_max_media_group_size: int = TELEGRAM_MAX_MEDIA_GROUP_SIZE

    def __post_init__(self):
        if self.timeouts is None:
            self.timeouts = TIMEOUTS.copy()
        if self.media_video_extensions is None:
            self.media_video_extensions = MEDIA_VIDEO_EXTENSIONS.copy()
        if self.media_image_extensions is None:
            self.media_image_extensions = MEDIA_IMAGE_EXTENSIONS.copy()
        if self.media_audio_extensions is None:
            self.media_audio_extensions = MEDIA_AUDIO_EXTENSIONS.copy()
        if self.allowed_chat_ids is None:
            self.allowed_chat_ids = ALLOWED_CHAT_IDS.copy()
        if self.admin_usernames is None:
            self.admin_usernames = ADMIN_USERNAMES.copy()
        if self.admin_user_ids is None:
            self.admin_user_ids = ADMIN_USER_IDS.copy()


def load_config() -> AppSettings:
    return AppSettings()
