import logging
import socket

import pytest

from fetchino.main import Lock, Redact
from fetchino.security import install_network_guard, normalize_url, public_ip, service_for


@pytest.mark.parametrize(
    "url",
    [
        "file:///etc/passwd",
        "http://127.0.0.1/a",
        "http://169.254.169.254/",
        "https://[::1]/",
        "https://example.com:8080/",
        "https://user:pass@example.com/",
        "http://localhost/",
        "https://host.internal/",
        "http://example.com/\n",
        "ftp://example.com/",
        "http://2130706433/",
    ],
)
def test_unsafe_inputs_rejected(url):
    with pytest.raises(ValueError):
        normalize_url(url)


def test_domain_matching_does_not_allow_lookalikes():
    assert service_for(normalize_url("https://www.instagram.com/p/abc/?igsh=x")) == "instagram"
    assert service_for(normalize_url("https://instagram.com.evil.example/p/abc")) == "other"
    assert (
        normalize_url("https://youtube.com/watch?v=abc&list=xyz&utm_source=foo#x")
        == "https://youtube.com/watch?v=abc&list=xyz"
    )


@pytest.mark.parametrize(
    "ip",
    [
        "127.0.0.1",
        "10.0.0.1",
        "169.254.169.254",
        "::1",
        "::ffff:127.0.0.1",
        "224.0.0.1",
        "100.64.0.1",
    ],
)
def test_private_addresses(ip):
    assert not public_ip(ip)


def test_dns_guard_rejects_private_redirects(monkeypatch):
    original = (socket.getaddrinfo, socket.socket.connect, socket.socket.connect_ex)
    monkeypatch.setattr(
        socket,
        "getaddrinfo",
        lambda *a, **k: [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("127.0.0.1", 443))],
    )
    try:
        install_network_guard()
        with pytest.raises(OSError, match="Non-public"):
            socket.getaddrinfo("public-looking.example", 443)
    finally:
        socket.getaddrinfo, socket.socket.connect, socket.socket.connect_ex = original


def test_token_redaction():
    token = "123456789:" + "a" * 35
    record = logging.LogRecord("x", logging.ERROR, "", 0, "Request /bot%s/getMe", (token,), None)
    Redact(token).filter(record)
    assert token not in record.getMessage()


def test_single_instance_lock(tmp_path):
    with Lock(tmp_path / "lock"):
        with pytest.raises(RuntimeError, match="Another"):
            with Lock(tmp_path / "lock"):
                pass
