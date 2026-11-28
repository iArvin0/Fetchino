from __future__ import annotations

import asyncio
import contextlib
import hashlib
import json
import logging
import os
import shutil
import signal
import sys
import time
from contextlib import ExitStack
from pathlib import Path

from telegram import (
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    InputFile,
    InputMediaPhoto,
    InputMediaVideo,
)
from telegram.error import BadRequest, RetryAfter, TelegramError

from .i18n import tr
from .runtime import download_proxy, safe_detail

log = logging.getLogger(__name__)


def cache_key(url, mode, max_file_mb, max_items):
    return hashlib.sha256(f"v1|{url}|{mode}|{max_file_mb}|{max_items}".encode()).hexdigest()


def kind(path):
    suffix = Path(path).suffix.lower()
    if suffix in {".jpg", ".jpeg", ".png"}:
        return "photo"
    if suffix in {".mp4", ".m4v"}:
        return "video"
    if suffix in {".mp3", ".m4a"}:
        return "audio"
    return "document"


def trim_telegram(text, units):
    """Telegram length limits count UTF-16 code units, including emoji pairs."""
    return text.encode("utf-16-le")[: units * 2].decode("utf-16-le", errors="ignore")


def workspace_size(directory):
    total = 0
    for path in directory.rglob("*"):
        try:
            if path.is_file():
                total += path.stat().st_size
        except FileNotFoundError:
            # Extractors rename/remove fragments while this monitor is running.
            continue
    return total


async def telegram_call(fn, **kwargs):
    """Retry only explicit rate limits; ambiguous timeouts must not duplicate media."""
    for attempt in range(4):
        try:
            return await fn(**kwargs)
        except RetryAfter as exc:
            if attempt == 3:
                raise
            delay = exc.retry_after
            seconds = delay.total_seconds() if hasattr(delay, "total_seconds") else delay
            await asyncio.sleep(seconds + 0.2)


class Jobs:
    def __init__(self, config, db, bot, membership):
        self.config, self.db, self.bot, self.membership = config, db, bot, membership
        self.tasks = []
        self.processes = {}
        self.root = config.data / "downloads"
        self.root.mkdir(exist_ok=True)

    async def start(self):
        self.db.recover()
        # Only UUID job folders created by this application are removed.
        for p in self.root.iterdir():
            if p.is_dir() and len(p.name) == 16 and all(c in "0123456789abcdef" for c in p.name):
                shutil.rmtree(p)
        self.tasks = [
            asyncio.create_task(self.loop(), name=f"download-{i}")
            for i in range(self.config.workers)
        ]
        self.tasks.append(asyncio.create_task(self.housekeeping(), name="retention"))

    async def stop(self):
        for task in self.tasks:
            task.cancel()
        await asyncio.gather(*self.tasks, return_exceptions=True)

    async def housekeeping(self):
        while True:
            now = time.time()
            self.db.execute(
                "DELETE FROM jobs WHERE finished IS NOT NULL AND finished<?", (now - 90 * 86400,)
            )
            self.db.execute("DELETE FROM audit WHERE created<?", (now - 90 * 86400,))
            self.db.execute("DELETE FROM requests WHERE created<?", (now - 3600,))
            self.db.execute("DELETE FROM cache WHERE created<?", (now - 30 * 86400,))
            self.db.execute(
                "DELETE FROM deliveries WHERE campaign IN (SELECT id FROM campaigns WHERE created<?)",
                (now - 90 * 86400,),
            )
            self.db.execute("DELETE FROM campaigns WHERE created<?", (now - 90 * 86400,))
            await asyncio.sleep(3600)

    def active(self, key):
        row = self.db.one("SELECT status FROM jobs WHERE id=?", (key,))
        return row and row["status"] == "running"

    async def status(self, row, key, cancel=False, detail=""):
        user = self.db.user(row["user_id"])
        text = tr(user["lang"] if user else self.config.language, key)
        if detail:
            text += "\n" + detail
        markup = (
            InlineKeyboardMarkup([[InlineKeyboardButton("✖", callback_data=f"cancel:{row['id']}")]])
            if cancel
            else None
        )
        try:
            if row.get("message_id"):
                await telegram_call(
                    self.bot.edit_message_text,
                    chat_id=row["chat_id"],
                    message_id=row["message_id"],
                    text=text,
                    reply_markup=markup,
                )
            else:
                msg = await telegram_call(
                    self.bot.send_message, chat_id=row["chat_id"], text=text, reply_markup=markup
                )
                row["message_id"] = msg.message_id
                self.db.execute(
                    "UPDATE jobs SET message_id=? WHERE id=?", (msg.message_id, row["id"])
                )
        except TelegramError:
            log.info("Could not update job status %s", row["id"])

    async def loop(self):
        while True:
            try:
                row = self.db.claim()
            except Exception:
                log.exception("Cannot claim a queued download; retrying")
                await asyncio.sleep(5)
                continue
            if row is None:
                await asyncio.sleep(0.5)
                continue
            try:
                await self.process(row)
            except asyncio.CancelledError:
                self.db.finish(row["id"], "interrupted", "shutdown")
                raise
            except Exception:
                log.exception("Job %s failed", row["id"])
                saved = self.db.one("SELECT sent FROM jobs WHERE id=?", (row["id"],))
                state = "partial" if saved and saved["sent"] else "failed"
                self.db.finish(row["id"], state, "delivery")
                await self.status(row, "partial" if state == "partial" else "unavailable")

    async def process(self, row):
        key = row["id"]
        user = self.db.user(row["user_id"])
        if not user or user["blocked"]:
            self.db.finish(key, "failed", "blocked")
            return
        if self.db.setting("maintenance", False) or not self.db.setting(
            "service:" + row["service"], True
        ):
            self.db.finish(key, "failed", "disabled")
            await self.status(row, "disabled")
            return
        if not await self.membership(row["user_id"]):
            self.db.finish(key, "failed", "membership")
            await self.status(row, "join")
            return
        row["cache_key"] = cache_key(
            row["url"],
            row["mode"],
            self.db.setting("max_file_mb", self.config.max_file_mb),
            self.db.setting("max_items", self.config.max_items),
        )
        self.db.execute("UPDATE jobs SET cache_key=? WHERE id=?", (row["cache_key"], key))
        cached = self.db.cache_get(row["cache_key"])
        if cached:
            try:
                await self.status(row, "uploading", True)
                await self.deliver(row, cached)
                if not self.active(key):
                    await self.status(row, "cancelled")
                    return
                self.db.finish(key, "success")
                await self.status(row, "done")
                return
            except BadRequest:
                self.db.execute("DELETE FROM cache WHERE key=?", (row["cache_key"],))
                if self.db.one("SELECT sent FROM jobs WHERE id=?", (key,))["sent"]:
                    raise
        directory = self.root / key
        directory.mkdir()
        try:
            await self.status(row, "running", True)
            spec = {
                "url": row["url"],
                "mode": row["mode"],
                "service": row["service"],
                "max_file_mb": self.db.setting("max_file_mb", self.config.max_file_mb),
                "max_items": self.db.setting("max_items", self.config.max_items),
                "proxy": download_proxy(),
                "ffmpeg_location": os.getenv("FFMPEG_LOCATION", ""),
                "workspace_mb": self.config.workspace_mb,
            }
            (directory / "request.json").write_text(json.dumps(spec), encoding="utf-8")
            result = await self.download(key, directory)
            if not self.active(key):
                await self.status(row, "cancelled")
                return
            if "error" in result:
                log.warning(
                    "Download %s (%s): %s — %s",
                    key,
                    row["service"],
                    result["error"],
                    result.get("detail", ""),
                )
                self.db.finish(key, "failed", result["error"])
                detail = ""
                if result.get("size_bytes"):
                    detail = f"{result['size_bytes'] / 1048576:.1f} MB > {spec['max_file_mb']} MB"
                await self.status(row, result["error"], detail=detail)
                return
            if not await self.membership(row["user_id"]):
                self.db.finish(key, "failed", "membership")
                await self.status(row, "join")
                return
            caption = result.get("caption", "")[:850]
            media = []
            for name in result["files"]:
                p = (directory / name).resolve()
                if not p.is_relative_to(directory.resolve()) or not p.is_file() or p.is_symlink():
                    raise ValueError("Unsafe worker output")
                size = p.stat().st_size
                if size > spec["max_file_mb"] * 1024 * 1024:
                    result["skipped"] = result.get("skipped", 0) + 1
                    continue
                media_kind = kind(p)
                if media_kind == "photo" and size > 9 * 1024 * 1024:
                    media_kind = "document"
                media.append(
                    {"path": str(p), "kind": media_kind, "bytes": size, "caption": caption}
                )
            if not media:
                self.db.finish(key, "failed", "too_large")
                await self.status(row, "too_large")
                return
            await self.status(row, "uploading", True)
            saved = await self.deliver(row, media)
            if not self.active(key):
                await self.status(row, "cancelled")
                return
            state = "partial" if result.get("skipped") else "success"
            if state == "success":
                self.db.cache_put(row["cache_key"], saved)
            self.db.finish(key, state)
            await self.status(row, "partial" if state == "partial" else "done")
        finally:
            shutil.rmtree(directory, ignore_errors=True)

    async def download(self, key, directory):
        env = {
            k: v
            for k, v in os.environ.items()
            if k.upper() in {"PATH", "SYSTEMROOT", "WINDIR", "TEMP", "TMP", "LANG", "VIRTUAL_ENV"}
        }
        env["PYTHONPATH"] = str(Path(__file__).resolve().parent.parent)
        env["PYTHONIOENCODING"] = "utf-8"
        options = {"start_new_session": True} if os.name != "nt" else {}
        with (directory / "worker.log").open("wb") as stream:
            process = await asyncio.create_subprocess_exec(
                sys.executable,
                "-m",
                "fetchino.worker",
                str(directory),
                stdout=stream,
                stderr=stream,
                env=env,
                **options,
            )
            self.processes[key] = process
            started = time.monotonic()
            try:
                while process.returncode is None:
                    if not self.active(key):
                        return {"error": "cancelled"}
                    total = workspace_size(directory)
                    if (
                        time.monotonic() - started > self.config.timeout
                        or total > self.config.workspace_mb * 1024 * 1024
                    ):
                        return {"error": "timeout"}
                    try:
                        await asyncio.wait_for(process.wait(), timeout=0.5)
                    except TimeoutError:
                        continue
                path = directory / "result.json"
                if not path.exists() or path.stat().st_size > 100_000:
                    stream.flush()
                    with (directory / "worker.log").open("rb") as error_log:
                        error_log.seek(max(0, error_log.seek(0, 2) - 4000))
                        detail = safe_detail(error_log.read().decode("utf-8", errors="replace"))
                    return {"error": "worker_error", "detail": detail}
                return json.loads(path.read_text(encoding="utf-8"))
            finally:
                await self.kill(process)
                self.processes.pop(key, None)

    @staticmethod
    async def kill(process):
        if os.name != "nt":
            with contextlib.suppress(ProcessLookupError):
                os.killpg(process.pid, signal.SIGKILL)
        elif process.returncode is None:
            child = await asyncio.create_subprocess_exec(
                "taskkill",
                "/PID",
                str(process.pid),
                "/T",
                "/F",
                stdout=asyncio.subprocess.DEVNULL,
                stderr=asyncio.subprocess.DEVNULL,
            )
            try:
                await asyncio.wait_for(child.wait(), timeout=3)
            except TimeoutError:
                with contextlib.suppress(ProcessLookupError):
                    child.kill()
                await child.wait()
            # taskkill may be denied by restricted Windows environments. Always
            # ensure the direct worker exits rather than waiting for its workload.
            if process.returncode is None:
                with contextlib.suppress(ProcessLookupError):
                    process.kill()
        await process.wait()

    async def deliver(self, row, media):
        saved = []
        pos = 0
        while pos < len(media):
            if not self.active(row["id"]):
                return saved
            user = self.db.user(row["user_id"])
            if not user or user["blocked"]:
                raise PermissionError("blocked")
            batch = []
            for item in media[pos : pos + 10]:
                if item["kind"] not in {"photo", "video"}:
                    break
                batch.append(item)
            if len(batch) < 2:
                batch = [media[pos]]
            brand = self.db.setting("caption", "🐙 Fetchino")[:150]
            with ExitStack() as stack:

                def source(item):
                    if item.get("file_id"):
                        return item["file_id"]
                    handle = stack.enter_context(open(item["path"], "rb"))
                    return InputFile(
                        handle, filename=Path(item["path"]).name, read_file_handle=False
                    )

                caption = trim_telegram(
                    (
                        trim_telegram(batch[0].get("caption", ""), 850)
                        + "\n\n"
                        + trim_telegram(brand, 150)
                    ).strip(),
                    1024,
                )
                args = {
                    "chat_id": row["chat_id"],
                    "read_timeout": 3600 if self.config.local_api else 90,
                    "write_timeout": 3600 if self.config.local_api else 180,
                    "connect_timeout": 20,
                    "pool_timeout": 30,
                }
                if len(batch) > 1:
                    group = [
                        (InputMediaPhoto if x["kind"] == "photo" else InputMediaVideo)(
                            source(x), caption=caption if i == 0 else None
                        )
                        for i, x in enumerate(batch)
                    ]
                    try:
                        messages = await telegram_call(
                            self.bot.send_media_group, media=group, **args
                        )
                    except BadRequest:
                        if not all("path" in item for item in batch):
                            raise
                        # Telegram explicitly rejected the album. Preserve the files
                        # as documents instead of failing the whole download.
                        for item in batch:
                            item["kind"] = "document"
                        continue
                else:
                    item = batch[0]
                    try:
                        message = await telegram_call(
                            getattr(self.bot, "send_" + item["kind"]),
                            **{item["kind"]: source(item)},
                            caption=caption,
                            **args,
                        )
                    except BadRequest:
                        if item["kind"] != "photo" or "path" not in item:
                            raise
                        item["kind"] = "document"
                        message = await telegram_call(
                            self.bot.send_document, document=source(item), caption=caption, **args
                        )
                    messages = [message]
                for item, message in zip(batch, messages, strict=True):
                    # Telegram may classify a sent document (e.g. a JPEG cover)
                    # as another media type. Cache the actual response type.
                    obj = None
                    actual_kind = item["kind"]
                    for candidate in (
                        item["kind"],
                        "document",
                        "photo",
                        "video",
                        "audio",
                        "animation",
                    ):
                        value = getattr(message, candidate, None)
                        if candidate == "photo":
                            value = value[-1] if value else None
                        if value is not None and isinstance(getattr(value, "file_id", None), str):
                            obj, actual_kind = value, candidate
                            break
                    self.db.execute(
                        "UPDATE jobs SET sent=sent+1,bytes=bytes+? WHERE id=?",
                        (item.get("bytes", 0), row["id"]),
                    )
                    if obj is None:
                        raise RuntimeError(
                            "Telegram confirmed delivery without a reusable media file_id"
                        )
                    saved.append(
                        {
                            "kind": actual_kind,
                            "file_id": obj.file_id,
                            "bytes": item.get("bytes", 0),
                            "caption": item.get("caption", ""),
                        }
                    )
            pos += len(batch)
            await asyncio.sleep(0.1)
        return saved
