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


# --- the address actually connected to -------------------------------------------------------
#
# check_url() and check_host() look the name up and refuse internal addresses, but the HTTP
# and SMTP libraries then look the name up again to connect. A name whose answer changes
# between the two lookups (DNS rebinding) would pass the check and still reach an internal
# address. So in public mode the name is looked up once more, every answer must be public,
# and the connection goes to exactly one of those answers: nothing is opened to an internal
# address. check_peer() then confirms the other end before anything, TLS included, is sent.


def connect_checked(host, port, timeout, source_address=None, socket_options=()):
    """A socket connected to a public address of ``host`` (only used in public mode)."""
    host = host.strip("[]")
    addresses = _resolve(host, port)
    if not addresses or not all(is_public_address(a) for a in addresses):
        raise TargetRefused("This server only sends to public internet addresses, and "
                            f"{host} points to an internal or private one.")
    error = None
    for address in addresses:
        sock = socket.socket(socket.AF_INET6 if ":" in address else socket.AF_INET,
                             socket.SOCK_STREAM)
        try:
            for option in socket_options or ():
                sock.setsockopt(*option)
            if timeout is None or isinstance(timeout, (int, float)):
                sock.settimeout(timeout)
            if source_address:
                sock.bind(source_address)
            sock.connect((address, port))
        except OSError as exc:
            sock.close()
            error = exc
            continue
        check_peer(sock)
        return sock
    raise error

def check_peer(sock):
    """Close and refuse a connected socket whose other end is not a public address."""
    if not public_only():
        return
    try:
        peer = sock.getpeername()[0]
    except OSError:
        peer = ""
    if not is_public_address(peer):
        try:
            sock.close()
        except OSError:
            pass
        raise TargetRefused("This server only sends to public internet addresses, and the "
                            "address it connected to is an internal or private one.")


def http_session():
    """A requests session that checks every connection it opens with check_peer().

    It ignores proxy settings from the environment: through a proxy the other end of the
    socket is the proxy, so the check would say nothing about the real target."""
    import requests
    from requests.adapters import HTTPAdapter
    from urllib3.connection import HTTPConnection, HTTPSConnection
    from urllib3.connectionpool import HTTPConnectionPool, HTTPSConnectionPool
    from urllib3.exceptions import ConnectTimeoutError, NameResolutionError, NewConnectionError

    def _open(conn):
        try:
            return connect_checked(conn._dns_host, conn.port, conn.timeout,
                                   conn.source_address, conn.socket_options)
        except socket.gaierror as exc:
            raise NameResolutionError(conn.host, conn, exc) from exc
        except socket.timeout as exc:
            raise ConnectTimeoutError(
                conn, f"Connection to {conn.host} timed out. (connect timeout={conn.timeout})") from exc
        except OSError as exc:
            raise NewConnectionError(conn, f"Failed to establish a new connection: {exc}") from exc

    class _CheckedHTTPConnection(HTTPConnection):
        def _new_conn(self):
            return _open(self) if public_only() else super()._new_conn()

    class _CheckedHTTPSConnection(HTTPSConnection):
        def _new_conn(self):
            return _open(self) if public_only() else super()._new_conn()

    class _CheckedHTTPPool(HTTPConnectionPool):
        ConnectionCls = _CheckedHTTPConnection

    class _CheckedHTTPSPool(HTTPSConnectionPool):
        ConnectionCls = _CheckedHTTPSConnection

    class _CheckedAdapter(HTTPAdapter):
        def init_poolmanager(self, *args, **kwargs):
            super().init_poolmanager(*args, **kwargs)
            self.poolmanager.pool_classes_by_scheme = {"http": _CheckedHTTPPool,
                                                       "https": _CheckedHTTPSPool}

    session = requests.Session()
    session.trust_env = False
    adapter = _CheckedAdapter()
    session.mount("http://", adapter)
    session.mount("https://", adapter)
    return session


def _checked_smtp_classes():
    import smtplib

    class CheckedSMTP(smtplib.SMTP):
        def _get_socket(self, host, port, timeout):
            if not public_only():
                return super()._get_socket(host, port, timeout)
            return connect_checked(host, port, timeout, self.source_address)

    class CheckedSMTP_SSL(smtplib.SMTP_SSL):
        def _get_socket(self, host, port, timeout):
            if not public_only():
                return super()._get_socket(host, port, timeout)
            sock = connect_checked(host, port, timeout, self.source_address)
            return self.context.wrap_socket(sock, server_hostname=self._host)

    return CheckedSMTP, CheckedSMTP_SSL


CheckedSMTP, CheckedSMTP_SSL = _checked_smtp_classes()
