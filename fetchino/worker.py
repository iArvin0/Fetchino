"""Isolated download process. Receives no Telegram token or administrator credentials."""

from __future__ import annotations

import asyncio
import json
import logging
import os
import sys
from pathlib import Path

from .runtime import classify_error
from .security import install_network_guard, normalize_url

MEDIA = {
    ".mp4",
    ".mkv",
    ".webm",
    ".mov",
    ".m4v",
    ".mp3",
    ".m4a",
    ".ogg",
    ".opus",
    ".flac",
    ".wav",
    ".jpg",
    ".jpeg",
    ".png",
    ".webp",
    ".avif",
    ".gif",
    ".vtt",
    ".srt",
}


def install_extractor_guards():
    # Native Python HTTP clients use the guarded socket layer. Do not let a C curl
    # transport or an external downloader bypass it. FFmpeg local postprocessing
    # remains available; remote protocols needing FFmpeg downloading fail closed.
    from yt_dlp.downloader.external import ExternalFD
    from yt_dlp.networking.common import _REQUEST_HANDLERS

    _REQUEST_HANDLERS.pop("CurlCFFI", None)

    def denied(*args, **kwargs):
        raise ValueError("External network downloader is disabled")

    ExternalFD.real_download = denied


def ytdlp(spec, directory):
    import yt_dlp

    mode = spec["mode"]
    audio = mode in {"audio", "audio96"} or (
        mode in {"auto", "playlist"} and spec["service"] == "soundcloud"
    )
    height = int(mode) if mode.isdigit() else 720
    ceiling = spec["max_file_mb"] * 1024 * 1024
    fmt = (
        f"bv*[height<={height}][filesize<={ceiling}]+ba/"
        f"b[height<={height}][filesize<={ceiling}]/"
        f"bv*[height<={height}]+ba/b[height<={height}]"
    )
    opts = {
        "outtmpl": str(directory / "%(autonumber)03d_%(id).80s.%(ext)s"),
        "format": ("bestaudio[abr<=128]/bestaudio/best" if mode == "audio96" else "bestaudio/best")
        if audio
        else fmt,
        "noplaylist": mode != "playlist",
        "playlistend": spec["max_items"],
        # Audio source size differs from the final re-encoded MP3 size.
        # The parent enforces the aggregate workspace budget during processing.
        "max_filesize": spec.get("workspace_mb", 300) * 1024 * 1024 if audio else ceiling,
        "socket_timeout": 20,
        "retries": 1,
        "fragment_retries": 1,
        "concurrent_fragment_downloads": 1,
        "quiet": True,
        "no_warnings": True,
        "cachedir": False,
        "proxy": spec.get("proxy", ""),
        "ffmpeg_location": spec.get("ffmpeg_location") or None,
        "restrictfilenames": True,
        "merge_output_format": "mp4",
        "writethumbnail": False,
        "hls_prefer_native": True,
        "external_downloader": None,
        "js_runtimes": {"deno": {}, "node": {}},
        "logger": logging.getLogger("extractor"),
    }
    if audio:
        opts["postprocessors"] = [
            {
                "key": "FFmpegExtractAudio",
                "preferredcodec": "mp3",
                "preferredquality": "96" if mode == "audio96" else "192",
            },
            {"key": "FFmpegMetadata"},
        ]
    if mode in {"cover", "subs"}:
        opts.update(skip_download=True)
        if mode == "cover":
            opts["writethumbnail"] = True
        else:
            opts.update(
                writesubtitles=True,
                writeautomaticsub=True,
                subtitleslangs=["fa", "en"],
                subtitlesformat="vtt/srt/best",
            )
    with yt_dlp.YoutubeDL(opts) as ydl:
        if spec["service"] == "other":
            # Do not permit arbitrary generic URLs, files or internal HTTP services.
            if not any(
                ie.ie_key() != "Generic" and ie.suitable(spec["url"]) for ie in ydl._ies.values()
            ):
                raise ValueError("unsupported")
        info = ydl.extract_info(spec["url"], download=True)
    if not info:
        raise ValueError("unavailable")
    return str(info.get("title") or "")[:800]


def gallery(spec, directory, *, photos_only=False):
    from gallery_dl import config, job

    config.clear()
    # Container root is read-only; keep extractor caches inside this job's budget.
    config.set(("cache",), "file", str(directory / "gallery-cache.sqlite3"))
    config.set(("extractor",), "base-directory", str(directory))
    config.set(("extractor",), "directory", [])
    config.set(("extractor",), "filename", "{num:03}_{filename}.{extension}")
    config.set(("extractor",), "timeout", 20)
    config.set(("extractor",), "retries", 1)
    config.set(("extractor",), "cookies", None)
    config.set(("extractor",), "proxy", spec.get("proxy") or None)
    config.set(("extractor",), "image-range", f"1-{spec['max_items']}")
    config.set(
        ("extractor",),
        "image-filter",
        "extension not in ('mp4', 'webm', 'mkv')" if photos_only else None,
    )
    config.set(("extractor",), "videos", not photos_only)
    if spec["service"] == "twitter":
        # Preserve the anonymous photo route used by the original X bot.
        config.set(("extractor", "twitter"), "tweet-endpoint", "restid")
        config.set(("extractor", "twitter"), "cards", False)
        config.set(("extractor", "twitter"), "quoted", False)
    config.set(("downloader",), "filesize-max", spec["max_file_mb"] * 1024 * 1024)
    download = job.DownloadJob(spec["url"])
    download.run()
    return ""


async def radiojavan(spec, directory):
    from .vendor.radiojavan import RadioJavanClient

    async with RadioJavanClient() as client:
        track = await client.resolve(spec["url"])
        result = await client.download(
            track, directory, max_bytes=spec["max_file_mb"] * 1024 * 1024
        )
        return f"{track.title}\n{track.artist or ''}\n{result.candidate.quality}".strip()


def run(spec, directory, loop=None):
    spec["url"] = normalize_url(spec["url"])
    service, mode = spec["service"], spec["mode"]
    caption = ""
    if service == "radiojavan" and mode == "auto":
        caption = (
            loop.run_until_complete(radiojavan(spec, directory))
            if loop
            else asyncio.run(radiojavan(spec, directory))
        )
    elif service == "instagram" and mode == "auto":
        from .vendor.instagram import InstagramDownloader

        caption = InstagramDownloader().download(spec["url"], directory).caption
    elif service == "pinterest" and mode == "auto":
        caption = gallery(spec, directory)
    elif service in {"twitter", "reddit", "tiktok"} and mode == "auto":
        errors = []
        try:
            caption = ytdlp(spec, directory)
        except Exception as exc:
            errors.append(type(exc).__name__)
        try:
            gallery(spec, directory, photos_only=True)
        except Exception as exc:
            errors.append(type(exc).__name__)
        if not any(p.suffix.lower() in MEDIA for p in directory.rglob("*")):
            raise ValueError("unavailable: " + ",".join(errors))
    else:
        caption = ytdlp(spec, directory)
    files = []
    skipped = 0
    oversized = []
    for path in sorted(directory.rglob("*")):
        if path.is_file() and path.suffix.lower() in MEDIA:
            if path.stat().st_size > spec["max_file_mb"] * 1024 * 1024:
                skipped += 1
                oversized.append(path.stat().st_size)
            elif path.stat().st_size:
                files.append(str(path.relative_to(directory)))
    skipped += max(0, len(files) - spec["max_items"])
    files = files[: spec["max_items"]]
    if not files:
        if oversized:
            return {"error": "too_large", "size_bytes": min(oversized)}
        raise ValueError("too_large" if skipped else "unavailable")
    return {"files": files, "caption": caption[:3000], "skipped": skipped}


def main():
    directory = Path(sys.argv[1]).resolve()
    # Only use the operator-selected proxy passed by the parent, never user input.
    for key in list(os.environ):
        if "proxy" in key.lower() or "token" in key.lower() or "cookie" in key.lower():
            os.environ.pop(key, None)
    # Initialize Windows asyncio's internal socketpair before outbound network guards.
    loop = asyncio.new_event_loop()
    logging.basicConfig(level=logging.WARNING, stream=sys.stderr)
    spec = json.loads((directory / "request.json").read_text(encoding="utf-8"))
    try:
        proxy = spec.get("proxy", "")
        os.environ["HTTP_PROXY"] = proxy
        os.environ["HTTPS_PROXY"] = proxy
        os.environ["NO_PROXY"] = "" if proxy else "*"
        install_network_guard(proxy)
        install_extractor_guards()
        result = run(spec, directory, loop)
    except Exception as exc:
        logging.exception("Downloader failed (%s)", type(exc).__name__)
        result = classify_error(exc)
    (directory / "result.json").write_text(json.dumps(result, ensure_ascii=False), encoding="utf-8")
    loop.close()


if __name__ == "__main__":
    main()
