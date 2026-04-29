# TT Bot

Telegram bot MVP: user sends a public TikTok link, the bot checks subscription to one Telegram channel, then sends the downloaded TikTok video back.

Use only for content where you have rights or permission, and do not use it for private, DRM-protected, or access-restricted videos.

## Setup

Create `.env` near `social_video_bot.py`:

```env
BOT_TOKEN=your_botfather_token
REQUIRED_CHANNEL=@your_channel
REQUIRED_CHANNEL_URL=https://t.me/your_channel
MAX_FILE_MB=50
SEND_AUDIO_COPY=false
STRICT_SUBSCRIPTION_CHECK=true
```

Important: add the bot as an admin in `REQUIRED_CHANNEL`, otherwise Telegram may not allow it to check channel membership.

`STRICT_SUBSCRIPTION_CHECK=true` means users must be subscribed before the bot sends TikTok videos.

## Run

```bash
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
python -m pip install -r social_video_requirements.txt
python social_video_bot.py
```

Use Python 3.10 or newer for current `yt-dlp` support.

## How It Works

1. User sends a link.
2. Bot checks if the user is subscribed to `REQUIRED_CHANNEL`.
3. If not subscribed, bot shows a subscribe button and a check button.
4. If subscribed, bot downloads the public TikTok video with `yt-dlp`.
5. Bot sends the file and deletes temporary local files.

Subscription confirmation is cached while the bot process is running, so the same user is not asked to subscribe again on every link.

## Supported Links

Allowed hosts:

```text
tiktok.com
vm.tiktok.com
vt.tiktok.com
```

## Notes

`SEND_AUDIO_COPY=true` tries to send an extra audio file, but it may increase download time and traffic.

Standard Telegram Bot API uploads are limited to 50 MB for files uploaded by the bot. Keep `MAX_FILE_MB=50` unless you run your own local Bot API server.
