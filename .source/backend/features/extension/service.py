"""The logic of the browser extension feature without routes: the server switch, sign-ins
and their tokens. Nothing here commits unless the function says so."""
import hashlib
import hmac
import os
import re
import secrets
from datetime import datetime, timedelta, timezone

from flask import current_app, has_request_context, request

from backend import features
from backend.extensions import db

from .models import ExtensionPin, ExtensionSession

TOKEN_PREFIX = "pge_"
_TOKEN_RE = re.compile(r"^pge_[A-Za-z0-9_-]{43}$")
#: A sign-in lasts at most this long, and ends sooner when the extension is not used.
LIFETIME = timedelta(hours=12)
IDLE = timedelta(minutes=30)
MAX_PER_USER = 10
ROLES = ("admin", "editor", "readonly")


def utcnow():
    return datetime.now(timezone.utc).replace(tzinfo=None)


def is_enabled():
    """Off unless the server says BROWSER_EXTENSION=on. Never in demo mode."""
    if current_app.config.get("DEMO_MODE"):
        return False
    return os.environ.get("BROWSER_EXTENSION", "").strip().lower() in ("on", "true", "1", "yes")


def hash_token(token):
    # 256 random bits, not a password a person chose: a plain SHA-256 is enough and lets the
    # lookup use an index.
    return hashlib.sha256(token.encode("ascii")).hexdigest()


def looks_like_token(text):
    return isinstance(text, str) and bool(_TOKEN_RE.match(text))


def _ip():
    return (request.remote_addr or "")[:45] if has_request_context() else None


def start(user, now=None):
    """A new sign-in for ``user``. Returns (row, token). The token exists only in the return
    value. The oldest sign-ins go when the user has too many. No commit."""
    now = now or utcnow()
    prune(user.id, now)
    rows = (ExtensionSession.query.filter_by(user_id=user.id)
            .order_by(ExtensionSession.created_at.desc(), ExtensionSession.id.desc()).all())
    for old in rows[MAX_PER_USER - 1:]:
        db.session.delete(old)
    token = TOKEN_PREFIX + secrets.token_urlsafe(32)
    row = ExtensionSession(user_id=user.id, token_hash=hash_token(token),
                           session_version=user.session_version or 0, created_at=now,
                           expires_at=now + LIFETIME, last_used_at=now, last_used_ip=_ip())
    db.session.add(row)
    return row, token


def prune(user_id, now=None):
    """Forget the user's sign-ins that ended. No commit."""
    now = now or utcnow()
    for row in ExtensionSession.query.filter_by(user_id=user_id).all():
        if not _alive(row, now):
            db.session.delete(row)


def _alive(row, now):
    return row.expires_at > now and row.last_used_at + IDLE > now


def two_factor_missing(user):
    """Does the policy ask this account for two-factor sign-in that it has not set up? Then
    neither a sign-in nor a token that is still running may be a way around the set-up."""
    if features.get("two_factor") is None:
        return False
    from backend.features.two_factor import service as two_factor
    return two_factor.policy_applies(user) and not two_factor.is_enabled(user)


def authenticate(token, now=None):
    """(row, user) for a token that may be used now, else (None, None). Checks the shape, the
    hash, both time limits, the owner, the owner's session version, role and forced password
    change."""
    from backend.models.users import User
    now = now or utcnow()
    if not looks_like_token(token):
        return None, None
    row = ExtensionSession.query.filter_by(token_hash=hash_token(token)).first()
    if row is None or not _alive(row, now):
        return None, None
    user = db.session.get(User, row.user_id)
    if user is None or user.role not in ROLES or getattr(user, "force_password_reset", False):
        return None, None
    if (user.session_version or 0) != (row.session_version or 0):
        return None, None
    if two_factor_missing(user):
        return None, None
    return row, user


def touch(row, now=None):
    row.last_used_at = now or utcnow()
    row.last_used_ip = _ip()


def end(row):
    db.session.delete(row)


def remove_for_user(user_id):
    ExtensionSession.query.filter_by(user_id=user_id).delete(synchronize_session=False)
    ExtensionPin.query.filter_by(user_id=user_id).delete(synchronize_session=False)


def count_for(user_id, now=None):
    now = now or utcnow()
    return sum(1 for r in ExtensionSession.query.filter_by(user_id=user_id).all() if _alive(r, now))


# --- PIN unlock -----------------------------------------------------------------------------

#: A PIN works this long after it was set. Then the password is needed again.
PIN_LIFETIME = timedelta(days=30)
#: Wrong PINs in a row before the PIN is removed and the password is needed again.
PIN_MAX_FAILURES = 5
PIN_MIN, PIN_MAX = 6, 64
PINS_PER_USER = 10
_PIN_ID_RE = re.compile(r"^[A-Za-z0-9_-]{16,32}$")
_SECRET_RE = re.compile(r"^[A-Za-z0-9_-]{43}$")


def pin_problem(pin):
    """Why ``pin`` can't be used, or None. Digits or any characters, at least six."""
    if not isinstance(pin, str) or not (PIN_MIN <= len(pin) <= PIN_MAX):
        return f"Use {PIN_MIN} to {PIN_MAX} digits or characters."
    if len(set(pin)) == 1 or pin in "01234567890123" or pin in "98765432109876":
        return "Pick a PIN that is harder to guess than a run like 123456 or 111111."
    return None


def _pin_check(secret, pin):
    return hmac.new(secret.encode("ascii"), pin.encode("utf-8"), hashlib.sha256).hexdigest()


def set_pin(user, pin, replace_id=None, now=None):
    """A PIN for one browser. Returns (row, public_id, secret); the secret exists only in the
    return value. ``replace_id`` removes that browser's earlier PIN of the same user. No commit."""
    now = now or utcnow()
    if replace_id:
        ExtensionPin.query.filter_by(user_id=user.id, public_id=str(replace_id)[:32]).delete(
            synchronize_session=False)
    for old in ExtensionPin.query.filter_by(user_id=user.id).all():
        if old.expires_at <= now:
            db.session.delete(old)
    rows = (ExtensionPin.query.filter_by(user_id=user.id)
            .order_by(ExtensionPin.created_at.desc(), ExtensionPin.id.desc()).all())
    for old in rows[PINS_PER_USER - 1:]:
        db.session.delete(old)
    public_id = secrets.token_urlsafe(18)
    secret = secrets.token_urlsafe(32)
    row = ExtensionPin(public_id=public_id, user_id=user.id, secret_hash=hash_token(secret),
                       pin_check=_pin_check(secret, pin), failures=0,
                       session_version=user.session_version or 0, created_at=now,
                       expires_at=now + PIN_LIFETIME)
    db.session.add(row)
    return row, public_id, secret


def find_pin(public_id, secret, now=None):
    """(row, user) for a browser's PIN record that may still be used, else (None, None).
    A record that can never be used again (expired, user changed) is deleted. No commit."""
    from backend.models.users import User
    now = now or utcnow()
    if not (isinstance(public_id, str) and _PIN_ID_RE.match(public_id)
            and isinstance(secret, str) and _SECRET_RE.match(secret)):
        return None, None
    row = ExtensionPin.query.filter_by(public_id=public_id).first()
    if row is None or not hmac.compare_digest(row.secret_hash, hash_token(secret)):
        return None, None
    user = db.session.get(User, row.user_id)
    if (row.expires_at <= now or user is None or user.role not in ROLES
            or getattr(user, "force_password_reset", False)
            or (user.session_version or 0) != (row.session_version or 0)):
        db.session.delete(row)
        return None, None
    return row, user


def check_pin(row, secret, pin, now=None):
    """True when ``pin`` is right. A wrong PIN counts; at PIN_MAX_FAILURES the record is
    deleted. No commit."""
    ok = isinstance(pin, str) and hmac.compare_digest(row.pin_check, _pin_check(secret, pin[:PIN_MAX]))
    if ok:
        row.failures = 0
        row.last_used_at = now or utcnow()
        return True
    row.failures = (row.failures or 0) + 1
    if row.failures >= PIN_MAX_FAILURES:
        db.session.delete(row)
    return False


def pin_count_for(user_id, now=None):
    now = now or utcnow()
    return sum(1 for r in ExtensionPin.query.filter_by(user_id=user_id).all() if r.expires_at > now)
