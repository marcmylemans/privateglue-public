"""One-time link to set the first admin's password.

Used by hosted instances, where nobody may become admin just by being the first visitor.
The hosting node starts the instance with PG_ADMIN_USERNAME and PG_ADMIN_SETUP=link. The
app then creates that admin with a random password nobody knows, and the node writes
<data>/setup_link.json:

    {"username": "marc", "sha256": "<hex of the token>", "expires": <unix time>}

Only the hash is stored. The token itself is in the link the customer gets by email:
https://<instance>/setup/<token>. The link works once: setting the password deletes the
file. Writing a new file (for example from the control panel) replaces the old link.

Self-hosted installs never have this file, so /setup/... answers 404 there.
"""
import hashlib
import json
import os
import re
import time

from backend.utils import paths
from backend.utils.security import constant_time_equals

FILE_NAME = "setup_link.json"
TOKEN_RE = re.compile(r"^[A-Za-z0-9_-]{32,128}$")


def _path():
    return os.path.join(paths.DATA_DIR, FILE_NAME)


def read():
    """The pending link as a dict, or None when there is none or it is unreadable."""
    try:
        with open(_path(), encoding="utf-8") as fh:
            data = json.load(fh)
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict):
        return None
    if not all(k in data for k in ("username", "sha256", "expires")):
        return None
    return data


def check(token, now=None):
    """Return the username the token is for, or None if the token is wrong, used or expired."""
    if not token or not TOKEN_RE.match(token):
        return None
    data = read()
    if not data:
        return None
    try:
        if float(data["expires"]) < (now if now is not None else time.time()):
            return None
    except (TypeError, ValueError):
        return None
    digest = hashlib.sha256(token.encode()).hexdigest()
    if not constant_time_equals(digest, str(data["sha256"]).lower()):
        return None
    return str(data["username"])


def consume():
    """The link has been used: remove it so it can never work again."""
    try:
        os.remove(_path())
    except FileNotFoundError:
        pass


def write(username, token, expires):
    """Write a link (used by tests; the hosting node writes the same file itself)."""
    os.makedirs(paths.DATA_DIR, exist_ok=True)
    with open(_path(), "w", encoding="utf-8") as fh:
        json.dump({"username": username,
                   "sha256": hashlib.sha256(token.encode()).hexdigest(),
                   "expires": expires}, fh)
