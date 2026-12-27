"""The logic of the MCP feature without pages: the switches, the tokens and the sharing
marks. Nothing here commits unless the function says so."""
import hashlib
import os
import re
import secrets
from datetime import datetime, timedelta, timezone

from flask import current_app, has_request_context, request

from backend import features
from backend.extensions import db

from .models import McpCall, McpSetting, McpSharedCredential, McpToken

MAX_TOKENS_PER_USER = 10
NAME_MAX = 80
TOKEN_PREFIX = "pg_"
# 32 random bytes, URL-safe base64 without padding: always 43 characters.
_TOKEN_RE = re.compile(r"^pg_[A-Za-z0-9_-]{43}$")
SHOWN_CHARS = 8          # characters of the random part that stay visible after creation
KEEP_CALLS = 500         # rows kept in the call log

#: (value, label, days). None days: no end date.
EXPIRY_CHOICES = [("30", "30 days", 30), ("90", "90 days", 90), ("365", "1 year", 365),
                  ("never", "No end date", None)]
EXPIRY_DEFAULT = "90"
_EXPIRY_DAYS = {value: days for value, _, days in EXPIRY_CHOICES}


def utcnow():
    return datetime.now(timezone.utc).replace(tzinfo=None)


# --- what the server's own settings say -----------------------------------------------------

def _env_never(name):
    return os.environ.get(name, "").strip().lower() in ("never", "disabled", "locked", "off")


def feature_policy():
    """"demo" in demo mode, "never" when MCP=never, otherwise "switch"."""
    if current_app.config.get("DEMO_MODE"):
        return "demo"
    if _env_never("MCP"):
        return "never"
    return "switch"


def secrets_policy():
    """"never" when MCP_SECRETS=never (or the whole feature is locked), otherwise "switch"."""
    if feature_policy() != "switch" or _env_never("MCP_SECRETS"):
        return "never"
    return "switch"


def _setting():
    return db.session.get(McpSetting, 1)


def is_enabled():
    """Switch 1: may AI agents connect at all?"""
    if feature_policy() != "switch":
        return False
    row = _setting()
    return bool(row and row.enabled)


def secrets_allowed():
    """Switch 1 and switch 2 on, and nothing in the server's settings against it."""
    if not is_enabled() or secrets_policy() != "switch":
        return False
    row = _setting()
    return bool(row and row.secrets)


def stored_switches():
    row = _setting()
    return {"enabled": bool(row and row.enabled), "secrets": bool(row and row.secrets)}


def set_switches(enabled, allow_secrets, by=""):
    """Store the switches. Switch 2 cannot be on without switch 1, nor when it is locked.
    Returns the stored values. No commit."""
    if feature_policy() != "switch":
        raise ValueError("locked")
    enabled = bool(enabled)
    allow_secrets = bool(allow_secrets) and enabled and secrets_policy() == "switch"
    row = _setting()
    if row is None:
        row = McpSetting(id=1)
        db.session.add(row)
    row.enabled = enabled
    row.secrets = allow_secrets
    row.changed_by = str(by or "")[:80]
    row.changed_at = utcnow()
    return {"enabled": enabled, "secrets": allow_secrets}


def state():
    """Everything a page needs to say where things stand."""
    policy = feature_policy()
    switches = stored_switches()
    return {
        "policy": policy,                       # demo, never, switch
        "secrets_policy": secrets_policy(),     # never, switch
        "enabled": is_enabled(),
        "secrets_allowed": secrets_allowed(),
        "switch_enabled": switches["enabled"],
        "switch_secrets": switches["secrets"],
    }


# --- tokens ---------------------------------------------------------------------------------

def hash_token(token):
    # The token is 256 random bits, not a password a person chose. Nobody can guess it from
    # its hash, so a plain SHA-256 is right here: a slow password hash would only make every
    # call slow. It also lets the lookup use an index instead of checking every row.
    return hashlib.sha256(token.encode("ascii")).hexdigest()


def looks_like_token(text):
    return isinstance(text, str) and bool(_TOKEN_RE.match(text))


def clean_name(raw):
    text = "".join(ch for ch in str(raw or "") if ch.isprintable())
    return " ".join(text.split())[:NAME_MAX].strip()


def expiry_from_choice(choice, now=None):
    """(ok, expires_at). expires_at is None for no end date."""
    if choice not in _EXPIRY_DAYS:
        return False, None
    days = _EXPIRY_DAYS[choice]
    if days is None:
        return True, None
    return True, (now or utcnow()) + timedelta(days=days)


def tokens_of(user_id):
    return (McpToken.query.filter_by(user_id=user_id)
            .order_by(McpToken.created_at.desc(), McpToken.id.desc()).all())


def all_tokens():
    return McpToken.query.order_by(McpToken.created_at.desc(), McpToken.id.desc()).all()


def create_token(user, name, expires_at, may_read_secrets):
    """Make a token for ``user``. Returns (row, token in plain text). The plain token exists
    only in the return value: show it once. No commit."""
    token = TOKEN_PREFIX + secrets.token_urlsafe(32)
    row = McpToken(
        user_id=user.id, name=clean_name(name) or "AI agent",
        prefix=token[:len(TOKEN_PREFIX) + SHOWN_CHARS], token_hash=hash_token(token),
        may_read_secrets=bool(may_read_secrets), session_version=user.session_version or 0,
        created_at=utcnow(), expires_at=expires_at,
    )
    db.session.add(row)
    return row, token


def _two_factor_missing(user):
    """Does the policy ask this account for two-factor sign-in that it has not set up? The
    pages then lead to the set-up, so a token must not be a way around it."""
    two_factor = features.get("two_factor")
    if two_factor is None:
        return False
    from backend.features.two_factor import service as two_factor_service
    return (two_factor_service.policy_applies(user)
            and not two_factor_service.is_enabled(user))


def token_status(row, user=None, now=None):
    """"active", "expired", "stale" (the account's password, role or two-factor sign-in
    changed after the token was made) or "two-factor" (the account still has to set up
    two-factor sign-in; the token works again once it has)."""
    now = now or utcnow()
    if row.expires_at is not None and row.expires_at <= now:
        return "expired"
    if user is not None and (user.session_version or 0) != (row.session_version or 0):
        return "stale"
    if user is not None and _two_factor_missing(user):
        return "two-factor"
    return "active"


def authenticate(token):
    """The (token row, user) for a presented token that may be used now, else (None, None).
    Checks: the shape, the hash, the end date, the owner exists, the owner's password and
    role did not change since, the owner is not waiting to change their password, and has
    two-factor sign-in when the policy asks for it."""
    from backend.models.users import User
    if not looks_like_token(token):
        return None, None
    row = McpToken.query.filter_by(token_hash=hash_token(token)).first()
    if row is None:
        return None, None
    user = db.session.get(User, row.user_id)
    if user is None or user.role not in ("admin", "editor", "readonly"):
        return None, None
    if token_status(row, user) != "active":
        return None, None
    if getattr(user, "force_password_reset", False):
        return None, None
    return row, user


def touch(row):
    """Remember when and from where a token was last used. No commit."""
    row.last_used_at = utcnow()
    row.last_used_ip = (request.remote_addr or "")[:45] if has_request_context() else None


def remove_tokens_of(user_id):
    McpToken.query.filter_by(user_id=user_id).delete(synchronize_session=False)


# --- the call log ---------------------------------------------------------------------------

def log_call(token_row, username, tool, target=None, outcome="ok"):
    """One row for the admin page, then keep only the newest rows. No commit."""
    db.session.add(McpCall(
        at=utcnow(), token_id=getattr(token_row, "id", None),
        token_name=getattr(token_row, "name", None), username=(username or "")[:80] or None,
        tool=str(tool)[:64], target=(str(target)[:255] if target else None), outcome=outcome,
        ip=(request.remote_addr or "")[:45] if has_request_context() else None,
    ))
    db.session.flush()
    newest = [cid for (cid,) in db.session.query(McpCall.id).order_by(McpCall.id.desc()).limit(KEEP_CALLS)]
    if len(newest) >= KEEP_CALLS:
        McpCall.query.filter(McpCall.id < min(newest)).delete(synchronize_session=False)


def recent_calls(limit=20):
    return McpCall.query.order_by(McpCall.at.desc(), McpCall.id.desc()).limit(limit).all()


# --- sharing marks --------------------------------------------------------------------------

def _per_request():
    if not has_request_context():
        return {}
    return request.environ.setdefault("privateglue.mcp", {})


def shared_ids():
    store = _per_request()
    if "shared" not in store:
        store["shared"] = {cid for (cid,) in db.session.query(McpSharedCredential.credential_id)}
    return store["shared"]


def is_marked(credential_id):
    if not credential_id:
        return False
    return int(credential_id) in shared_ids()


def set_mark(credential_id, on, by=""):
    """Set or clear the mark. Returns "shared", "unshared" or None (no change). No commit."""
    row = McpSharedCredential.query.filter_by(credential_id=credential_id).first()
    _per_request().pop("shared", None)
    if on and row is None:
        db.session.add(McpSharedCredential(credential_id=credential_id, shared_by=str(by or "")[:80],
                                           shared_at=utcnow()))
        return "shared"
    if not on and row is not None:
        db.session.delete(row)
        return "unshared"
    return None


def remove_mark(credential_id):
    McpSharedCredential.query.filter_by(credential_id=credential_id).delete(synchronize_session=False)
    _per_request().pop("shared", None)
