from __future__ import annotations

import ipaddress
import socket
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

SERVICES = {
    "instagram": ("instagram.com",),
    "pinterest": ("pinterest.com", "pin.it"),
    "soundcloud": ("soundcloud.com", "snd.sc"),
    "radiojavan": ("radiojavan.com", "rj.app"),
    "twitter": ("x.com", "twitter.com", "t.co"),
    "youtube": ("youtube.com", "youtu.be", "youtube-nocookie.com"),
    "tiktok": ("tiktok.com",),
    "reddit": ("reddit.com", "redd.it"),
    "aparat": ("aparat.com",),
    "facebook": ("facebook.com", "fb.watch"),
    "vimeo": ("vimeo.com",),
    "dailymotion": ("dailymotion.com", "dai.ly"),
    "twitch": ("twitch.tv",),
}


def public_ip(value):
    ip = ipaddress.ip_address(value.split("%")[0])
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped:
        ip = ip.ipv4_mapped
    return ip.is_global and not ip.is_multicast


def normalize_url(value):
    if len(value) > 2048 or any(ord(c) < 33 for c in value):
        raise ValueError("invalid_url")
    p = urlsplit(value)
    if p.scheme not in {"https", "http"} or not p.hostname or p.username or p.password:
        raise ValueError("invalid_url")
    host = p.hostname.lower().rstrip(".")
    if p.port not in {None, 80, 443} or ":" in host or host == "localhost" or "." not in host:
        raise ValueError("invalid_url")
    try:
        ipaddress.ip_address(host)
    except ValueError:
        pass
    else:
        raise ValueError("invalid_url")
    if host.endswith((".local", ".internal", ".localhost")):
        raise ValueError("invalid_url")
    query = [
        (k, v)
        for k, v in parse_qsl(p.query, keep_blank_values=True)
        if not k.lower().startswith("utm_") and k.lower() not in {"fbclid", "igsh", "si"}
    ]
    return urlunsplit((p.scheme, host, p.path or "/", urlencode(query), ""))


def service_for(url):
    host = urlsplit(url).hostname
    for service, domains in SERVICES.items():
        if any(host == d or host.endswith("." + d) for d in domains):
            return service
    return "other"


def install_network_guard(trusted_proxy=""):
    """Worker-only DNS and socket guards; reject private destinations including redirects."""
    original_resolve = socket.getaddrinfo
    original_connect = socket.socket.connect
    original_connect_ex = socket.socket.connect_ex
    proxy = urlsplit(trusted_proxy) if trusted_proxy else None
    trusted = set()
    if proxy and proxy.hostname:
        port = proxy.port or (443 if proxy.scheme == "https" else 80)
        trusted = {
            (row[4][0], port)
            for row in original_resolve(proxy.hostname, port, type=socket.SOCK_STREAM)
        }

    def resolve(host, port, *args, **kwargs):
        results = original_resolve(host, port, *args, **kwargs)
        if any(
            not public_ip(row[4][0]) and (row[4][0], row[4][1]) not in trusted for row in results
        ):
            raise OSError("Non-public destination blocked")
        return results

    def connect(sock, address):
        if sock.family in (socket.AF_INET, socket.AF_INET6):
            for row in resolve(address[0], address[1], sock.family, sock.type):
                if not public_ip(row[4][0]) and (row[4][0], row[4][1]) not in trusted:
                    raise OSError("Non-public destination blocked")
            # Pin the connect to the address actually checked, preventing a second DNS lookup.
            target = list(address)
            target[0] = resolve(address[0], address[1], sock.family, sock.type)[0][4][0]
            return original_connect(sock, tuple(target))
        return original_connect(sock, address)

    def connect_ex(sock, address):
        if sock.family in (socket.AF_INET, socket.AF_INET6):
            target = list(address)
            target[0] = resolve(address[0], address[1], sock.family, sock.type)[0][4][0]
            return original_connect_ex(sock, tuple(target))
        return original_connect_ex(sock, address)

    socket.getaddrinfo = resolve
    socket.socket.connect = connect
    socket.socket.connect_ex = connect_ex
