import os
import re
import urllib.request
from urllib.parse import urlsplit


def download_proxy(variable="DOWNLOAD_PROXY"):
    value = os.getenv(variable, "auto").strip()
    if value.lower() == "auto":
        # urllib considers *every* *_PROXY variable a proxy scheme. Our own
        # DOWNLOAD_PROXY/TELEGRAM_PROXY make its environment mapping nonempty,
        # which suppresses the Windows registry fallback even without HTTP_PROXY.
        proxies = {
            k: v for k, v in urllib.request.getproxies().items() if k in {"http", "https"} and v
        }
        if not proxies:
            registry = getattr(urllib.request, "getproxies_registry", None)
            if registry:
                proxies = registry()
        value = proxies.get("https") or proxies.get("http") or ""
    if not value:
        return ""
    if "://" not in value:
        value = "http://" + value
    parsed = urlsplit(value)
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        raise ValueError("DOWNLOAD_PROXY must be an HTTP(S) proxy URL, auto, or empty")
    return value


def safe_detail(value):
    text = re.sub(r"https?://\S+", "<url>", str(value))
    text = re.sub(r"\b\d{6,}:[A-Za-z0-9_-]{20,}", "<token>", text)
    return text[-1800:]


def classify_error(exc):
    chain, seen = [], set()
    current = exc
    while current is not None and id(current) not in seen:
        seen.add(id(current))
        chain.append(str(current))
        current = current.__cause__ or current.__context__
    detail = " | ".join(chain)
    text = detail.lower()
    if "drm" in text:
        code = "drm"
    elif any(
        s in text
        for s in (
            "sign in to confirm",
            "login required",
            "login_required",
            "log in",
            "cookies",
            "authentication",
        )
    ):
        code = "login_required"
    elif "ffmpeg" in text and any(
        s in text for s in ("not found", "not installed", "unable to find")
    ):
        code = "ffmpeg"
    elif any(
        s in text
        for s in (
            "non-public destination",
            "proxyerror",
            "connecterror",
            "connection",
            "connect to proxy",
            "timed out",
            "certificate",
        )
    ):
        code = "network"
    elif "requested format is not available" in text:
        code = "format_missing"
    elif any(s in text for s in ("too_large", "larger than", "max-filesize")):
        code = "too_large"
    elif any(s in text for s in ("403", "429", "fingerprint", "rate limit")):
        code = "site_blocked"
    elif isinstance(exc, (ImportError, ModuleNotFoundError)):
        code = "worker_error"
    else:
        code = "unavailable"
    return {"error": code, "detail": safe_detail(detail)}
