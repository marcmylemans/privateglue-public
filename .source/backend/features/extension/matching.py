"""Which saved logins belong to the page the browser extension is on.

Pure functions, no database: the routes hand in the page address and, per credential, the
places it is used (its address and the devices it is linked to).

Three outcomes for a credential:

* ``exact``: the page's host is the credential's address host (same port when the address
  has one), or the IP address or host name of a device the credential is linked to. Only
  this one may be filled.
* ``insecure``: the same host, but the page uses http while the saved address uses https.
  Someone may be in between, so no fill.
* ``lookalike``: a different host that looks like a saved one (a letter swapped, a digit for
  a letter, letters from another alphabet, the saved name as the start of a longer name).
  This is how fake login pages work, so no fill, and the extension says so.
"""
import ipaddress
import unicodedata
from urllib.parse import urlsplit

WEB_SCHEMES = ("http", "https")
DEFAULT_PORTS = {"http": 80, "https": 443}
MAX_URL = 2000

# Letters from other alphabets that look like Latin ones, and digits that pass for letters.
_CONFUSABLE = {
    "а": "a", "е": "e", "о": "o", "р": "p", "с": "c", "у": "y", "х": "x", "і": "i", "ј": "j",
    "ѕ": "s", "ԁ": "d", "ɡ": "g", "һ": "h", "ӏ": "l", "ο": "o", "α": "a", "ν": "v", "ρ": "p",
    "τ": "t", "ι": "i", "κ": "k", "0": "o", "1": "l", "3": "e", "5": "s", "|": "l", "i": "l",
}


class Page:
    """The parts of a page address that matter here."""

    def __init__(self, scheme, host, port):
        self.scheme = scheme
        self.host = host
        self.port = port

    @property
    def origin(self):
        default = DEFAULT_PORTS.get(self.scheme)
        host = f"[{self.host}]" if ":" in self.host else self.host
        return f"{self.scheme}://{host}" + ("" if self.port == default else f":{self.port}")


def parse_page(url):
    """A Page for an http(s) address, else None (chrome:// pages, files, rubbish)."""
    if not isinstance(url, str) or not url or len(url) > MAX_URL:
        return None
    try:
        parts = urlsplit(url.strip())
        port = parts.port
    except ValueError:
        return None
    scheme = (parts.scheme or "").lower()
    host = (parts.hostname or "").lower().rstrip(".")
    if scheme not in WEB_SCHEMES or not host:
        return None
    return Page(scheme, host, port or DEFAULT_PORTS[scheme])


def parse_saved(address):
    """(scheme or None, host, port or None) for a saved address, or None when it has no host
    a browser could visit. "10.0.0.1:8443" and "nas.home.lan" count, with https assumed only
    when nothing is said."""
    text = (address or "").strip()
    if not text or len(text) > MAX_URL:
        return None
    lowered = text.lower()
    if "://" in lowered:
        scheme = lowered.split("://", 1)[0]
        if scheme not in WEB_SCHEMES:
            return None
        candidate = text
    else:
        scheme = None
        candidate = "https://" + text
    try:
        parts = urlsplit(candidate)
        port = parts.port
    except ValueError:
        return None
    host = (parts.hostname or "").lower().rstrip(".")
    if not host:
        return None
    if scheme is not None and port is None:
        port = DEFAULT_PORTS[scheme]
    return scheme, host, port


def is_ip(host):
    try:
        ipaddress.ip_address(host)
        return True
    except ValueError:
        return False


def _unicode_host(host):
    labels = []
    for label in host.split("."):
        if label.startswith("xn--"):
            try:
                label = label.encode("ascii").decode("idna")
            except (UnicodeError, ValueError):
                pass
        labels.append(label)
    return ".".join(labels)


def skeleton(host):
    """The host as it looks: other alphabets, look-alike digits and hyphens folded away."""
    text = unicodedata.normalize("NFKC", _unicode_host(host)).lower()
    text = "".join(_CONFUSABLE.get(ch, ch) for ch in text)
    return text.replace("rn", "m").replace("vv", "w").replace("-", "")


def _distance(a, b, limit=3):
    """Edit distance (insert, delete, change, swap of neighbours), stopping above ``limit``."""
    if abs(len(a) - len(b)) > limit:
        return limit + 1
    prev2, prev = None, list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        cur = [i] + [0] * len(b)
        for j, cb in enumerate(b, 1):
            cost = 0 if ca == cb else 1
            cur[j] = min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + cost)
            if prev2 is not None and i > 1 and j > 1 and ca == b[j - 2] and a[i - 2] == cb:
                cur[j] = min(cur[j], prev2[j - 2] + 1)
        prev2, prev = prev, cur
    return prev[-1]


def _numbered_siblings(a, b):
    """sw01.home.lan and sw02.home.lan: the same length, different only in digits. That is
    how people number their own machines, not how fake pages are named."""
    if len(a) != len(b):
        return False
    pairs = [(x, y) for x, y in zip(a, b) if x != y]
    return bool(pairs) and all(x.isdigit() and y.isdigit() for x, y in pairs)


def looks_like(page_host, saved_host):
    """True when ``page_host`` is not ``saved_host`` but could pass for it."""
    if page_host == saved_host or is_ip(page_host):
        return False
    if is_ip(saved_host):
        # 192.168.10.2.example.net, 192-168-10-2.login-portal.example
        dashed = saved_host.replace(".", "-").replace(":", "-")
        return page_host.startswith(saved_host + ".") or dashed in page_host
    if page_host.startswith(saved_host + "."):
        return True   # nas.home.lan.example.net
    if skeleton(page_host) == skeleton(saved_host):
        return True   # nas.h0me.lan, nаs.home.lan (Cyrillic a), my-nas.lan / mynas.lan
    if len(saved_host) >= 6 and not _numbered_siblings(page_host, saved_host) \
            and _distance(page_host, saved_host, 2) <= 2:
        return True   # nas.hom.lan, nsa.home.lan
    page_first, _, page_rest = page_host.partition(".")
    saved_first, _, saved_rest = saved_host.partition(".")
    if len(saved_first) >= 4 and page_first == saved_first and page_rest and saved_rest \
            and page_rest != saved_rest:
        return True   # unifi.home-lan.com for unifi.home.lan
    return False


def targets(address, device_hosts):
    """The places one credential is used: [(kind, scheme, host, port)]. ``device_hosts`` are
    the IP addresses and host names of its devices; those match on any port and scheme."""
    found = []
    saved = parse_saved(address)
    if saved is not None:
        found.append(("address",) + saved)
    for host in device_hosts:
        host = (host or "").strip().lower().strip("[]").rstrip(".")
        if host:
            found.append(("device", None, host, None))
    return found


def judge(page, address, device_hosts):
    """("exact" | "insecure" | "lookalike" | None, the saved host it was compared with)."""
    saved = parse_saved(address)
    if saved is not None and saved[0] == "https" and page.scheme == "http" and saved[1] == page.host \
            and (saved[2] == page.port or saved[2] == DEFAULT_PORTS["https"]):
        return "insecure", saved[1]
    best, best_host = None, None
    rank = {"exact": 3, "insecure": 2, "lookalike": 1}
    for _kind, scheme, host, port in targets(address, device_hosts):
        outcome = None
        if host == page.host:
            both_default = (scheme is not None and port == DEFAULT_PORTS[scheme]
                            and page.port == DEFAULT_PORTS[page.scheme])
            if port is not None and port != page.port and not both_default:
                outcome = None   # same machine, another service on another port
            elif scheme == "https" and page.scheme == "http":
                outcome = "insecure"
            else:
                outcome = "exact"
        elif looks_like(page.host, host):
            outcome = "lookalike"
        if outcome and (best is None or rank[outcome] > rank[best]):
            best, best_host = outcome, host
    return best, best_host
