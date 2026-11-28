from __future__ import annotations

import argparse
import asyncio
import importlib.metadata
import logging
import os
import re
import shutil
import sys
from logging.handlers import RotatingFileHandler

from dotenv import load_dotenv

from .config import Config


class Redact(logging.Filter):
    def __init__(self, token):
        super().__init__()
        self.token = token

    def filter(self, record):
        text = (
            record.getMessage().replace(self.token, "<redacted>")
            if self.token
            else record.getMessage()
        )
        text = re.sub(r"\b\d{6,}:[A-Za-z0-9_-]{25,}", "<redacted>", text)
        record.msg, record.args = text, ()
        return True


class RedactingFormatter(logging.Formatter):
    def __init__(self, token):
        super().__init__("%(asctime)s %(levelname)s %(name)s %(message)s")
        self.token = token

    def format(self, record):
        text = super().format(record)
        if self.token:
            text = text.replace(self.token, "<redacted>")
        return re.sub(r"\b\d{6,}:[A-Za-z0-9_-]{25,}", "<redacted>", text)


class Lock:
    """OS-held lock; process death releases it without stale PID handling."""

    def __init__(self, path):
        self.file = open(path, "a+b")

    def __enter__(self):
        self.file.seek(0)
        self.file.write(b"0")
        self.file.flush()
        self.file.seek(0)
        try:
            if sys.platform == "win32":
                import msvcrt

                msvcrt.locking(self.file.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl

                fcntl.flock(self.file, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            self.file.close()
            raise RuntimeError("Another Fetchino instance is using this data directory.") from exc
        return self

    def __exit__(self, *args):
        self.file.close()


def doctor():
    load_dotenv()
    good = True
    print("Fetchino doctor (no token or network required)")
    for package in (
        "python-telegram-bot",
        "yt-dlp",
        "gallery-dl",
        "instaloader",
        "mutagen",
        "beautifulsoup4",
    ):
        try:
            print(f"OK {package}: {importlib.metadata.version(package)}")
        except importlib.metadata.PackageNotFoundError:
            print(f"MISSING {package}")
            good = False
    for command in ("ffmpeg", "ffprobe"):
        location = os.getenv("FFMPEG_LOCATION", "").strip()
        from pathlib import Path

        binary = Path(location) / (command + (".exe" if sys.platform == "win32" else ""))
        found = str(binary) if location and binary.is_file() else shutil.which(command)
        print(f"{'OK' if found else 'MISSING'} {command}: {found or 'install FFmpeg'}")
        good &= bool(found)
    print(
        "YouTube JS runtime:",
        shutil.which("deno") or shutil.which("node") or "not found; some YouTube formats may fail",
    )
    return 0 if good else 1


def main():
    parser = argparse.ArgumentParser(description="Fetchino Telegram downloader")
    parser.add_argument(
        "--check", action="store_true", help="Check local dependencies without connecting"
    )
    parser.add_argument(
        "--logout-cloud",
        action="store_true",
        help="Log the bot out of the cloud Bot API before local migration; stop polling first",
    )
    parser.add_argument(
        "--check-api",
        action="store_true",
        help="Check configured Telegram API getMe without polling or sending messages",
    )
    args = parser.parse_args()
    if args.check:
        raise SystemExit(doctor())
    try:
        config = Config.load()
    except (ValueError, OSError) as exc:
        raise SystemExit(str(exc)) from None
    if args.check_api:
        from .bot import Fetchino
        from .runtime import safe_detail

        instance = Fetchino(config)
        application = instance.application()

        async def probe():
            try:
                await application.initialize()
                print("Telegram API getMe: OK (" + ("local" if config.local_api else "cloud") + ")")
            finally:
                await application.shutdown()

        try:
            asyncio.run(probe())
        except Exception as exc:
            raise SystemExit("Telegram API check failed: " + safe_detail(exc)) from None
        finally:
            instance.db.close()
        return
    if args.logout_cloud:
        from telegram import Bot
        from telegram.request import HTTPXRequest

        from .runtime import download_proxy

        async def logout():
            request = HTTPXRequest(
                proxy=download_proxy("TELEGRAM_PROXY") or None, httpx_kwargs={"trust_env": False}
            )
            async with Bot(config.token, request=request) as bot:
                if not await bot.log_out():
                    raise RuntimeError("Cloud logout was not confirmed")
            print(
                "Cloud logout confirmed. Start the Local Bot API server and Fetchino in local mode."
            )

        with Lock(config.data / "fetchino.lock"):
            asyncio.run(logout())
        return
    handlers = [
        logging.StreamHandler(),
        RotatingFileHandler(
            config.data / "fetchino.log", maxBytes=2_000_000, backupCount=3, encoding="utf-8"
        ),
    ]
    for handler in handlers:
        handler.addFilter(Redact(config.token))
        handler.setFormatter(RedactingFormatter(config.token))
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
        handlers=handlers,
    )
    logging.getLogger("httpx").setLevel(logging.WARNING)
    logging.getLogger("httpcore").setLevel(logging.WARNING)
    from .bot import Fetchino

    with Lock(config.data / "fetchino.lock"):
        Fetchino(config).application().run_polling(
            allowed_updates=["message", "callback_query"],
            drop_pending_updates=False,
            bootstrap_retries=10 if config.local_api else 3,
        )


if __name__ == "__main__":
    main()
