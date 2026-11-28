from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit

from dotenv import load_dotenv


@dataclass(frozen=True)
class Config:
    token: str
    owners: frozenset[int]
    data: Path
    language: str = "fa"
    workers: int = 2
    queue_limit: int = 50
    timeout: int = 300
    workspace_mb: int = 300
    max_file_mb: int = 49
    daily_quota: int = 20
    max_items: int = 10
    local_api: bool = False
    api_url: str = "http://127.0.0.1:8081"

    @property
    def upload_cap_mb(self):
        # Internally sizes are MiB; 1900 MiB stays below Telegram's 2000 MB.
        return 1900 if self.local_api else 49

    @classmethod
    def load(cls) -> Config:
        load_dotenv()
        token = os.getenv("BOT_TOKEN", "").strip()
        owners = frozenset(
            int(x.strip()) for x in os.getenv("OWNER_IDS", "").split(",") if x.strip()
        )
        if not token or not owners:
            raise ValueError("Set BOT_TOKEN and numeric OWNER_IDS in .env first.")
        if any(x <= 0 for x in owners):
            raise ValueError("OWNER_IDS must contain positive Telegram user IDs.")
        language = os.getenv("DEFAULT_LANGUAGE", "fa")
        mode = os.getenv("BOT_API_MODE", "cloud").strip().lower()
        if mode not in {"cloud", "local"}:
            raise ValueError("BOT_API_MODE must be cloud or local")
        local = mode == "local"
        api_url = os.getenv("BOT_API_URL", "http://127.0.0.1:8081").rstrip("/")
        parsed = urlsplit(api_url)
        if local and (
            parsed.scheme not in {"http", "https"}
            or not parsed.hostname
            or parsed.username
            or parsed.password
            or parsed.query
            or parsed.fragment
            or parsed.path
        ):
            raise ValueError(
                "BOT_API_URL must be an HTTP(S) server origin without path or credentials"
            )
        if local:
            try:
                port = parsed.port
            except ValueError as exc:
                raise ValueError("BOT_API_URL has an invalid port") from exc
            if port is not None and not 1 <= port <= 65535:
                raise ValueError("BOT_API_URL has an invalid port")
        if language not in {"fa", "en"}:
            raise ValueError("DEFAULT_LANGUAGE must be fa or en")
        bounds = {
            "WORKERS": (2, 1, 8),
            "QUEUE_LIMIT": (50, 1, 1000),
            "DOWNLOAD_TIMEOUT": (3600 if local else 300, 30, 14400),
            "MAX_WORKSPACE_MB": (6000 if local else 300, 50, 50000),
            "MAX_FILE_MB": (1900 if local else 49, 1, 1900 if local else 49),
            "DAILY_QUOTA": (20, 1, 10000),
            "MAX_ITEMS": (10, 1, 50),
        }
        values = {}
        for name, (default, low, high) in bounds.items():
            value = int(os.getenv(name, str(default)))
            if not low <= value <= high:
                raise ValueError(f"{name} must be between {low} and {high}")
            values[name] = value
        if values["MAX_WORKSPACE_MB"] < values["MAX_FILE_MB"]:
            raise ValueError(
                "MAX_WORKSPACE_MB must be at least MAX_FILE_MB; allow extra space for merging"
            )
        data = Path(os.getenv("DATA_DIR", "data")).resolve()
        data.mkdir(parents=True, exist_ok=True)
        return cls(
            token,
            owners,
            data,
            language,
            values["WORKERS"],
            values["QUEUE_LIMIT"],
            values["DOWNLOAD_TIMEOUT"],
            values["MAX_WORKSPACE_MB"],
            values["MAX_FILE_MB"],
            values["DAILY_QUOTA"],
            values["MAX_ITEMS"],
            local,
            api_url,
        )
