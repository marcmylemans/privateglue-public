"""Which addresses PrivateGlue may send to.

``NOTIFICATION_TARGETS=any`` (the default) allows every address, which is what a
self-hosted install wants: the ntfy server or Home Assistant is usually on the same network.
``NOTIFICATION_TARGETS=public`` is for a hosted install, where letting an admin make the
server call an internal address would be a way to probe the host's network. Then every
address a name resolves to must be a public one, checked when saving and again just before
each send.
"""
import ipaddress
import os
import socket
from urllib.parse import urlsplit


class TargetRefused(Exception):
    """The address may not be used. The message is for people."""


def mode():
    value = (os.environ.get("NOTIFICATION_TARGETS") or "any").strip().lower()
    return "public" if value == "public" else "any"


def public_only():
    return mode() == "public"


def _resolve(host, port):
    """All addresses of a name. Separate so tests can replace it."""
    infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    return [info[4][0] for info in infos]


def is_public_address(text):
    try:
        ip = ipaddress.ip_address(text.split("%", 1)[0])
    except ValueError:
        return False
    if isinstance(ip, ipaddress.IPv6Address):
        mapped = ip.ipv4_mapped or ip.sixtofour
        if mapped is not None:
            ip = mapped
    if ip.is_loopback or ip.is_private or ip.is_link_local or ip.is_multicast \
            or ip.is_reserved or ip.is_unspecified:
        return False
    return ip.is_global


def check_host(host, port):
    """Refuse a host that is, or resolves to, an internal address (only in public mode)."""
    if not public_only():
        return
    host = (host or "").strip().strip("[]")
    if not host:
        raise TargetRefused("The address has no server name.")
    try:
        addresses = _resolve(host, port)
    except (socket.gaierror, UnicodeError, OSError):
        raise TargetRefused(f"The server name {host} could not be found.")
    if not addresses or not all(is_public_address(a) for a in addresses):
        raise TargetRefused("This server only sends to public internet addresses, and "
                            f"{host} points to an internal or private one.")


def check_url(url):
    """An http(s) address that may be used. Returns (scheme, host, port)."""
    try:
        parts = urlsplit((url or "").strip())
        port = parts.port
    except ValueError:
        raise TargetRefused("The address cannot be read.")
    scheme = parts.scheme.lower()
    if scheme not in ("http", "https") or not parts.hostname:
        raise TargetRefused("The address must start with http:// or https:// and name a server.")
    if parts.username or parts.password:
        raise TargetRefused("Put no user name or password in the address.")
    port = port or (443 if scheme == "https" else 80)
    check_host(parts.hostname, port)
    return scheme, parts.hostname, port
