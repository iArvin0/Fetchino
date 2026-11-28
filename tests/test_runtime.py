import socket
import urllib.request
from unittest.mock import patch

import pytest

from fetchino.runtime import classify_error, download_proxy, safe_detail
from fetchino.security import install_network_guard


def test_windows_system_proxy_is_used(monkeypatch):
    monkeypatch.delenv("DOWNLOAD_PROXY", raising=False)
    monkeypatch.setattr(urllib.request, "getproxies", lambda: {"https": "127.0.0.1:10808"})
    assert download_proxy() == "http://127.0.0.1:10808"


def test_custom_proxy_variables_do_not_hide_windows_registry(monkeypatch):
    monkeypatch.setenv("DOWNLOAD_PROXY", "auto")
    monkeypatch.setenv("TELEGRAM_PROXY", "auto")
    monkeypatch.setattr(
        urllib.request, "getproxies", lambda: {"download": "auto", "telegram": "auto"}
    )
    monkeypatch.setattr(
        urllib.request,
        "getproxies_registry",
        lambda: {"https": "http://127.0.0.1:10808"},
        raising=False,
    )
    assert download_proxy() == "http://127.0.0.1:10808"
    assert download_proxy("TELEGRAM_PROXY") == "http://127.0.0.1:10808"


def test_explicit_direct_connection(monkeypatch):
    monkeypatch.setenv("DOWNLOAD_PROXY", "")
    monkeypatch.setattr(urllib.request, "getproxies", lambda: {"https": "http://127.0.0.1:10808"})
    assert download_proxy() == ""


def test_telegram_has_independent_proxy_setting(monkeypatch):
    monkeypatch.setenv("TELEGRAM_PROXY", "http://127.0.0.1:10808")
    monkeypatch.setenv("DOWNLOAD_PROXY", "")
    assert download_proxy("TELEGRAM_PROXY") == "http://127.0.0.1:10808"
    assert download_proxy() == ""


def test_only_selected_proxy_endpoint_is_trusted():
    original = (socket.getaddrinfo, socket.socket.connect, socket.socket.connect_ex)

    def resolve(host, port, *args, **kwargs):
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (host, port))]

    try:
        with patch.object(socket, "getaddrinfo", resolve):
            install_network_guard("http://127.0.0.1:10808")
            assert socket.getaddrinfo("127.0.0.1", 10808)
            for host, port in [("127.0.0.1", 80), ("169.254.169.254", 80), ("10.0.0.1", 10808)]:
                with pytest.raises(OSError):
                    socket.getaddrinfo(host, port)
    finally:
        socket.getaddrinfo, socket.socket.connect, socket.socket.connect_ex = original


@pytest.mark.parametrize(
    "message,code",
    [
        ("Sign in to confirm you're not a bot", "login_required"),
        ("ffmpeg is not installed", "ffmpeg"),
        ("Non-public destination blocked", "network"),
        ("HTTP Error 429", "site_blocked"),
        ("Requested format is not available", "format_missing"),
    ],
)
def test_actionable_failure_categories(message, code):
    assert classify_error(ValueError(message))["error"] == code


def test_nested_error_is_not_lost():
    try:
        try:
            raise OSError("Unable to connect to proxy")
        except OSError as cause:
            raise LookupError("Media not found") from cause
    except LookupError as error:
        assert classify_error(error)["error"] == "network"


def test_diagnostics_strip_urls_and_tokens():
    text = safe_detail(
        "failure https://name:secret@proxy.example/file?a=secret 123456789:" + "x" * 35
    )
    assert "secret" not in text
    assert "x" * 35 not in text
