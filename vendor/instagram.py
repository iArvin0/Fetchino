from __future__ import annotations
import html
import logging
import re
import time
from dataclasses import dataclass
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urlparse
import instaloader
import requests
import yt_dlp
logger = logging.getLogger(__name__)
POST_PATH_RE = re.compile(r"^/(?:p|reel|reels|tv)/([\w-]+)", re.IGNORECASE)
MAX_BOT_FILE = 49 * 1024 * 1024
@dataclass(slots=True)
class DownloadResult:
    files: list[Path]
    caption: str
    source_url: str


class OpenGraphParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.values: dict[str, list[str]] = {}

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag.lower() != "meta":
            return
        attributes = {key.lower(): value or "" for key, value in attrs}
        key = (attributes.get("property") or attributes.get("name") or "").lower()
        content = html.unescape(attributes.get("content", "")).strip()
        if key and content:
            self.values.setdefault(key, []).append(content)


class InstagramDownloader:
    def __init__(self) -> None:
        self._instaloader_blocked_until = 0.0
        self.loader = instaloader.Instaloader(
            dirname_pattern="{target}",
            filename_pattern="{date_utc:%Y%m%d_%H%M%S}_{shortcode}",
            download_pictures=True,
            download_videos=True,
            download_video_thumbnails=False,
            download_geotags=False,
            download_comments=False,
            save_metadata=False,
            compress_json=False,
            post_metadata_txt_pattern="",
            storyitem_metadata_txt_pattern="",
            max_connection_attempts=1,
            request_timeout=30,
            quiet=True,
        )

    def download(self, url: str, directory: Path) -> DownloadResult:
        parsed = urlparse(url)
        path = parsed.path.rstrip("/") + "/"
        post_match = POST_PATH_RE.match(path)
        if post_match:
            if time.monotonic() >= self._instaloader_blocked_until:
                try:
                    return self._download_post(post_match.group(1), url, directory)
                except instaloader.InstaloaderException as exc:
                    self._instaloader_blocked_until = time.monotonic() + 15 * 60
                    logger.warning("Instaloader was blocked; trying anonymous fallback: %s", exc)
            return self._download_with_ytdlp(url, directory)
        raise ValueError("This Instagram link type is not supported.")

    def _download_post(self, shortcode: str, url: str, directory: Path) -> DownloadResult:
        post = instaloader.Post.from_shortcode(self.loader.context, shortcode)
        sources: list[tuple[str, str]] = []
        if post.typename == "GraphSidecar":
            for node in post.get_sidecar_nodes():
                media_url = node.video_url if node.is_video else node.display_url
                if media_url:
                    sources.append((media_url, ".mp4" if node.is_video else ".jpg"))
        elif post.is_video:
            if post.video_url:
                sources.append((post.video_url, ".mp4"))
        else:
            sources.append((post.url, ".jpg"))

        if not sources:
            raise LookupError("Media not found or temporarily unavailable. Please try again later.")

        files: list[Path] = []
        for index, (media_url, suffix) in enumerate(sources, start=1):
            destination = directory / f"{index:02d}{suffix}"
            self.loader.context.get_and_write_raw(media_url, str(destination))
            if destination.is_file() and destination.stat().st_size > 0:
                files.append(destination)

        logger.info("Downloaded %d/%d media files for %s", len(files), len(sources), shortcode)
        if not files:
            raise LookupError("Media not found or temporarily unavailable. Please try again later.")
        caption = post.caption or ""
        return DownloadResult(files, caption, url)

    @staticmethod
    def _download_with_ytdlp(url: str, directory: Path) -> DownloadResult:
        options = {
            "outtmpl": str(directory / "fallback_%(autonumber)02d_%(id)s.%(ext)s"),
            "format": "best[ext=mp4]/best",
            "quiet": True,
            "no_warnings": True,
            "noprogress": True,
            "nopart": True,
            "overwrites": True,
            "retries": 2,
            "socket_timeout": 30,
        }
        try:
            with yt_dlp.YoutubeDL(options) as ydl:
                info = ydl.extract_info(url, download=True)
        except yt_dlp.utils.DownloadError as exc:
            logger.warning("Anonymous yt-dlp fallback failed: %s", exc)
            try:
                return InstagramDownloader._download_with_embed_service(url, directory)
            except (LookupError, requests.RequestException, OSError) as embed_exc:
                logger.warning("Public embed fallback failed: %s", embed_exc)
                raise LookupError(
                    "Media not found or temporarily unavailable. Please try again later."
                ) from embed_exc

        files = sorted(
            path
            for path in directory.rglob("*")
            if path.is_file()
            and path.suffix.lower() in {".mp4", ".m4v", ".mov", ".webm", ".jpg", ".jpeg", ".png"}
            and path.stat().st_size > 0
        )
        if not files:
            raise LookupError("Media not found or temporarily unavailable. Please try again later.")

        caption = ""
        if isinstance(info, dict):
            caption = str(info.get("description") or info.get("title") or "")
        logger.info("Anonymous fallback downloaded %d media file(s)", len(files))
        return DownloadResult(files, caption, url)

    @staticmethod
    def _download_with_embed_service(url: str, directory: Path) -> DownloadResult:
        parsed_url = urlparse(url)
        service_url = f"https://oginstagram.com{parsed_url.path}"
        headers = {
            "User-Agent": "TelegramBot (compatible; InstagramMediaDownloader/1.0)",
            "Accept": "text/html,application/xhtml+xml",
            "Accept-Language": "en-US,en;q=0.9",
        }
        page = requests.get(service_url, headers=headers, timeout=(15, 45))
        page.raise_for_status()

        parser = OpenGraphParser()
        parser.feed(page.text)
        video_urls = InstagramDownloader._unique_meta_values(
            parser, "og:video", "og:video:url", "og:video:secure_url", "twitter:player:stream"
        )
        image_urls = InstagramDownloader._unique_meta_values(
            parser, "og:image", "og:image:url", "og:image:secure_url", "twitter:image"
        )
        media_urls = video_urls or image_urls
        if not media_urls:
            raise LookupError("Media not found or temporarily unavailable. Please try again later.")

        files: list[Path] = []
        for index, media_url in enumerate(media_urls[:10], start=1):
            InstagramDownloader._validate_public_media_url(media_url)
            media = requests.get(media_url, headers=headers, stream=True, timeout=(15, 120))
            media.raise_for_status()
            InstagramDownloader._validate_public_media_url(str(media.url))
            content_type = media.headers.get("Content-Type", "").split(";", 1)[0].lower()
            if content_type.startswith("video/"):
                suffix = ".mp4"
            elif content_type == "image/png":
                suffix = ".png"
            elif content_type.startswith("image/"):
                suffix = ".jpg"
            else:
                raise LookupError("The downloaded media format is not supported.")
            destination = directory / f"embed_{index:02d}{suffix}"
            with destination.open("wb") as output:
                for chunk in media.iter_content(chunk_size=256 * 1024):
                    if chunk:
                        output.write(chunk)
            if destination.stat().st_size > 0:
                files.append(destination)

        if not files:
            raise LookupError("Media not found or temporarily unavailable. Please try again later.")
        caption_values = InstagramDownloader._unique_meta_values(parser, "og:description")
        caption = caption_values[0] if caption_values else ""
        logger.info("Public embed fallback downloaded %d media file(s)", len(files))
        return DownloadResult(files, caption, url)

    @staticmethod
    def _unique_meta_values(parser: OpenGraphParser, *keys: str) -> list[str]:
        values: list[str] = []
        for key in keys:
            for value in parser.values.get(key, []):
                if value not in values:
                    values.append(value)
        return values

    @staticmethod
    def _validate_public_media_url(url: str) -> None:
        parsed = urlparse(url)
        hostname = (parsed.hostname or "").lower()
        allowed_hosts = (
            "oginstagram.com",
            "cdninstagram.com",
            "fbcdn.net",
            "fbsbx.com",
        )
        if parsed.scheme != "https" or not any(
            hostname == host or hostname.endswith(f".{host}") for host in allowed_hosts
        ):
            raise LookupError("The media source returned an invalid URL.")

