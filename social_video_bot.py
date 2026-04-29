from __future__ import annotations

import asyncio
import logging
import os
import re
import shutil
import sys
import tempfile
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

if sys.version_info < (3, 10):
    raise RuntimeError(
        "This bot needs Python 3.10+ for current yt-dlp support. "
        "Install Python 3.12 and recreate .venv."
    )

import yt_dlp
from aiogram import Bot, Dispatcher, F, types
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.filters import CommandStart
from aiogram.types import FSInputFile, InlineKeyboardButton, InlineKeyboardMarkup
from dotenv import load_dotenv


load_dotenv()

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
)
logger = logging.getLogger(__name__)


BOT_TOKEN = os.getenv("BOT_TOKEN")
REQUIRED_CHANNEL = os.getenv("REQUIRED_CHANNEL", "@your_channel")
REQUIRED_CHANNEL_URL = os.getenv("REQUIRED_CHANNEL_URL", "https://t.me/your_channel")
MAX_FILE_MB = int(os.getenv("MAX_FILE_MB", "50"))
SEND_AUDIO_COPY = os.getenv("SEND_AUDIO_COPY", "false").lower() == "true"
STRICT_SUBSCRIPTION_CHECK = os.getenv("STRICT_SUBSCRIPTION_CHECK", "false").lower() == "true"

if not BOT_TOKEN:
    raise RuntimeError("BOT_TOKEN is missing. Put it into .env")


URL_RE = re.compile(r"https?://[^\s]+", re.IGNORECASE)
ALLOWED_HOSTS = {
    "tiktok.com",
    "www.tiktok.com",
    "vm.tiktok.com",
    "vt.tiktok.com",
}
SUBSCRIBED_STATUSES = {"creator", "administrator", "member"}
VIDEO_EXTENSIONS = {".mp4", ".mov", ".m4v", ".webm", ".mkv"}
COMMON_HTTP_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/124.0.0.0 Safari/537.36"
    ),
    "Accept-Language": "en-US,en;q=0.9,ru;q=0.8",
}


bot = Bot(
    token=BOT_TOKEN,
    default=DefaultBotProperties(parse_mode=ParseMode.HTML),
)
dp = Dispatcher()
pending_links: dict[int, str] = {}
verified_users: set[int] = set()


def subscribe_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="Подписаться", url=REQUIRED_CHANNEL_URL)],
            [InlineKeyboardButton(text="Я подписался", callback_data="check_sub")],
        ]
    )


def extract_url(text: str | None) -> str | None:
    if not text:
        return None
    match = URL_RE.search(text)
    if not match:
        return None
    return match.group(0).rstrip(").,!?")


def is_allowed_url(url: str) -> bool:
    parsed = urlparse(url)
    host = parsed.netloc.lower()
    return parsed.scheme in {"http", "https"} and host in ALLOWED_HOSTS


async def is_subscribed(user_id: int) -> bool:
    if user_id in verified_users:
        return True

    try:
        member = await bot.get_chat_member(REQUIRED_CHANNEL, user_id)
    except Exception as error:
        logger.warning("Cannot check subscription for user=%s: %s", user_id, error)
        return False

    is_member = member.status in SUBSCRIBED_STATUSES
    if is_member:
        verified_users.add(user_id)
    return is_member


async def confirm_subscription_after_button(user_id: int) -> bool:
    if await is_subscribed(user_id):
        return True

    if STRICT_SUBSCRIPTION_CHECK:
        return False

    logger.warning(
        "Subscription was not confirmed by Telegram for user=%s, but soft mode allows continuing",
        user_id,
    )
    verified_users.add(user_id)
    return True


def find_downloaded_files(work_dir: Path) -> list[Path]:
    return sorted(
        [path for path in work_dir.rglob("*") if path.is_file()],
        key=lambda path: path.stat().st_size,
        reverse=True,
    )


def find_video_files(work_dir: Path) -> list[Path]:
    return sorted(
        [
            path
            for path in work_dir.rglob("*")
            if path.is_file() and path.suffix.lower() in VIDEO_EXTENSIONS
        ],
        key=lambda path: path.stat().st_size,
        reverse=True,
    )


def base_download_opts(work_dir: Path) -> dict[str, Any]:
    return {
        "outtmpl": str(work_dir / "%(title).80s_%(id)s.%(ext)s"),
        "noplaylist": True,
        "quiet": True,
        "no_warnings": True,
        "restrictfilenames": True,
        "windowsfilenames": True,
        "max_filesize": MAX_FILE_MB * 1024 * 1024,
        "socket_timeout": 30,
        "retries": 3,
        "fragment_retries": 3,
        "http_headers": COMMON_HTTP_HEADERS,
        "cachedir": False,
    }


def download_with_opts(url: str, opts: dict[str, Any]) -> dict[str, Any]:
    with yt_dlp.YoutubeDL(opts) as ydl:
        return ydl.extract_info(url, download=True)


def download_video(url: str, work_dir: Path) -> dict[str, Any]:
    base_opts = base_download_opts(work_dir)
    profiles: list[dict[str, Any]] = [
        {
            "format": "best[ext=mp4][vcodec!=none][acodec!=none]/best[vcodec!=none][acodec!=none]/best",
            "merge_output_format": "mp4",
        },
        {
            "format": "best[vcodec!=none][acodec!=none]/best",
            "merge_output_format": "mp4",
        },
    ]

    last_error: Exception | None = None
    for profile in profiles:
        for old_file in work_dir.rglob("*"):
            if old_file.is_file():
                old_file.unlink(missing_ok=True)

        opts = {**base_opts, **profile}
        try:
            info = download_with_opts(url, opts)
            files = find_video_files(work_dir)
            if files:
                return {"info": info, "files": files}
        except yt_dlp.utils.DownloadError as error:
            last_error = error
            logger.info("Download profile failed: %s", error)

    if last_error:
        raise last_error

    files = find_video_files(work_dir)
    return {"info": {}, "files": files}


def download_audio(url: str, work_dir: Path) -> Path | None:
    audio_dir = work_dir / "audio"
    audio_dir.mkdir(parents=True, exist_ok=True)
    opts = {
        "outtmpl": str(audio_dir / "%(title).80s_%(id)s_audio.%(ext)s"),
        "format": "bestaudio[ext=m4a]/bestaudio/best",
        "noplaylist": True,
        "quiet": True,
        "no_warnings": True,
        "restrictfilenames": True,
        "windowsfilenames": True,
        "max_filesize": MAX_FILE_MB * 1024 * 1024,
        "socket_timeout": 30,
        "retries": 2,
        "http_headers": COMMON_HTTP_HEADERS,
        "cachedir": False,
    }
    with yt_dlp.YoutubeDL(opts) as ydl:
        ydl.extract_info(url, download=True)

    files = find_downloaded_files(audio_dir)
    return files[0] if files else None


async def send_media_file(message: types.Message, path: Path, caption: str = "") -> None:
    size_mb = path.stat().st_size / 1024 / 1024
    if size_mb > MAX_FILE_MB:
        await message.answer(f"Файл слишком большой: {size_mb:.1f} МБ. Лимит сейчас {MAX_FILE_MB} МБ.")
        return

    file = FSInputFile(path)
    suffix = path.suffix.lower()
    if suffix in {".mp4", ".mov", ".m4v", ".webm", ".mkv"}:
        await message.answer_video(file, caption=caption or None, supports_streaming=True)
    elif suffix in {".mp3", ".m4a", ".ogg", ".opus", ".wav"}:
        await message.answer_audio(file, caption=caption or None)
    else:
        await message.answer_document(file, caption=caption or None)


async def process_link(message: types.Message, url: str) -> None:
    wait_message = await message.answer("Скачиваю, подожди немного.")
    temp_root = Path(tempfile.mkdtemp(prefix="social_video_"))

    try:
        result = await asyncio.to_thread(download_video, url, temp_root)
        info = result["info"]
        files: list[Path] = result["files"]
        main_files = [path for path in files if path.suffix.lower() in VIDEO_EXTENSIONS]

        if not main_files:
            await wait_message.edit_text("Не получилось найти видеофайл.")
            return

        title = info.get("title") or "Готово"
        await send_media_file(message, main_files[0], caption=title[:900])

        if SEND_AUDIO_COPY:
            try:
                audio_path = await asyncio.to_thread(download_audio, url, temp_root)
                if audio_path:
                    await send_media_file(message, audio_path, caption="Аудио")
            except Exception as error:
                logger.warning("Audio copy failed: %s", error)

        await wait_message.delete()
    except yt_dlp.utils.DownloadError as error:
        logger.info("Download failed: %s", error)
        await wait_message.edit_text(
            "Не получилось скачать. Проверь, что ссылка публичная и это TikTok."
        )
    except Exception as error:
        logger.exception("Unexpected download error: %s", error)
        await wait_message.edit_text("Произошла ошибка при скачивании.")
    finally:
        shutil.rmtree(temp_root, ignore_errors=True)


@dp.message(CommandStart())
async def start_cmd(message: types.Message) -> None:
    await message.answer(
        "Скинь ссылку на публичное видео из TikTok."
    )


@dp.callback_query(F.data == "check_sub")
async def check_subscription_callback(callback: types.CallbackQuery) -> None:
    user_id = callback.from_user.id
    if not await confirm_subscription_after_button(user_id):
        await callback.answer("Подписка пока не найдена.", show_alert=True)
        return

    await callback.answer("Подписка подтверждена.")
    url = pending_links.pop(user_id, None)
    if not url or not callback.message:
        if callback.message:
            await callback.message.answer("Теперь отправь ссылку на видео.")
        return

    await callback.message.answer("Подписка есть. Начинаю скачивание.")
    await process_link(callback.message, url)


@dp.message(F.text)
async def handle_text(message: types.Message) -> None:
    url = extract_url(message.text)
    if not url:
        await message.answer("Отправь ссылку на видео.")
        return

    if not is_allowed_url(url):
        await message.answer("Пока поддерживаются только ссылки TikTok.")
        return

    if not await is_subscribed(message.from_user.id):
        pending_links[message.from_user.id] = url
        await message.answer(
            "Сначала подпишись на канал, потом нажми «Я подписался».",
            reply_markup=subscribe_keyboard(),
        )
        return

    await process_link(message, url)


async def main() -> None:
    logger.info("Bot started. Required channel: %s", REQUIRED_CHANNEL)
    await bot.delete_webhook(drop_pending_updates=True)
    await dp.start_polling(bot)


if __name__ == "__main__":
    asyncio.run(main())
