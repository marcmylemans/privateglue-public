"""/api/extension: what the PrivateGlue browser extension talks to.

The extension signs in with the user's own username and password (and two-factor code when
the user has that on) and gets a short-lived token. After that it only sends the token, in
the Authorization header. The session cookie is removed from these requests before Flask
sees them (see ``strip_cookies``), so a signed-in browser tab can never act here and a forged
cross-site form has nothing to ride on: no CSRF token is needed.

Everything answers 404 unless the server sets BROWSER_EXTENSION=on.
"""
import hashlib
import hmac
import json
import secrets

from flask import Blueprint, Response, current_app, request
from itsdangerous import BadSignature, URLSafeTimedSerializer
from sqlalchemy.orm import selectinload

from backend import features
from backend.extensions import db, limiter
from backend.models.credentials import Credential
from backend.models.devices import Device
from backend.models.users import User
from backend.utils import audit, paths

from . import matching, service

PREFIX = "/api/extension"
api_bp = Blueprint("extension_api", __name__, url_prefix=PREFIX)

MAX_BODY = 16 * 1024
SEARCH_LIMIT = 25
CODE_SECONDS = 5 * 60
CODE_MAX_FAILURES = 5
PURPOSES = ("fill", "copy_password", "copy_code")


# --- keeping /api/extension free of cookies -------------------------------------------------

class strip_cookies:
    """WSGI wrapper: requests to /api/extension arrive without their Cookie header, and
    answers leave without Set-Cookie."""

    def __init__(self, wsgi_app):
        self.wsgi_app = wsgi_app
        self.pg_extension_wrapped = True

    def __call__(self, environ, start_response):
        path = environ.get("PATH_INFO") or ""
        if path != PREFIX and not path.startswith(PREFIX + "/"):
            return self.wsgi_app(environ, start_response)
        environ.pop("HTTP_COOKIE", None)

        def start(status, headers, exc_info=None):
            headers = [(k, v) for k, v in headers if k.lower() != "set-cookie"]
            return start_response(status, headers, exc_info) if exc_info else start_response(status, headers)

        return self.wsgi_app(environ, start)


# --- small helpers --------------------------------------------------------------------------

def _json(payload, status=200):
    return Response(json.dumps(payload, ensure_ascii=False, separators=(",", ":")),
                    status=status, mimetype="application/json")


def _error(code, message, status):
    return _json({"error": code, "message": message}, status)


def _too_many(limit):
    response = _error("too_many_requests", "Too many attempts. Wait a minute and try again.", 429)
    response.headers["Retry-After"] = "60"
    return response


def _body():
    if request.content_length is not None and request.content_length > MAX_BODY:
        return None
    data = request.get_json(silent=True, cache=True)
    return data if isinstance(data, dict) else None


def _text(data, key, limit):
    value = data.get(key) if isinstance(data, dict) else None
    return value[:limit] if isinstance(value, str) else ""


def _username_key():
    data = request.get_json(silent=True, cache=True) or {}
    name = data.get("username") if isinstance(data, dict) else ""
    return "ext-login-user:" + (name if isinstance(name, str) else "").strip().lower()[:64]


def _token_key():
    raw = request.headers.get("Authorization", "")
    return "ext-token:" + hashlib.sha256(raw.encode("utf-8", "replace")).hexdigest()[:32]


def _bearer():
    scheme, _, value = request.headers.get("Authorization", "").strip().partition(" ")
    return value.strip() if scheme.lower() == "bearer" and value.strip() else None


def _serializer():
    return URLSafeTimedSerializer(current_app.secret_key, salt="privateglue-extension-two-factor")


def _two_factor():
    if features.get("two_factor") is None:
        return None
    from backend.features.two_factor import service as two_factor
    return two_factor


@api_bp.before_request
def _gate():
    if not service.is_enabled():
        # As if the address did not exist, so nobody can tell the feature is there.
        return _error("not_found", "Not found.", 404)
    origin = (request.headers.get("Origin") or "").strip().rstrip("/").lower()
    if origin and not origin.startswith(("chrome-extension://", "moz-extension://")) \
            and origin != request.host_url.rstrip("/").lower():
        return _error("forbidden", "Requests from web pages on other sites are refused.", 403)
    if request.method == "POST" and _body() is None:
        return _error("bad_request", "Send a JSON body.", 400)
    return None


def _signed_in():
    """(row, user) for the token in the request, touched; or (None, None)."""
    row, user = service.authenticate(_bearer())
    if row is None:
        return None, None
    service.touch(row)
    db.session.commit()
    return row, user


def _locked():
    return _error("signed_out", "Signed out. Unlock the extension with your password.", 401)


def _issue(user, how):
    row, token = service.start(user)
    db.session.commit()
    audit.record("extension.signed_in", "user", user.id, user.username, detail=how,
                 username=user.username)
    return _json({"token": token, "expires_in": int(service.LIFETIME.total_seconds()),
                  "idle_seconds": int(service.IDLE.total_seconds()),
                  "user": {"username": user.username, "role": user.role}})


# --- the routes -----------------------------------------------------------------------------

@api_bp.route("/hello", methods=["GET"])
@limiter.limit("60 per minute")
def hello():
    """For the set-up screen: is this a PrivateGlue server with the extension turned on?"""
    return _json({"app": "PrivateGlue", "version": paths.read_version(), "extension": True})


@api_bp.route("/signin", methods=["POST"])
@limiter.limit("5 per minute", on_breach=_too_many)
@limiter.limit("20 per hour", key_func=_username_key, on_breach=_too_many)
def signin():
    data = _body()
    username = _text(data, "username", 64).strip()
    password = _text(data, "password", 1024)
    user = User.query.filter_by(username=username).first() if username else None
    # The same work for a name that does not exist, so the time gives no username away.
    good = user.check_password(password) if user else User.check_no_password(password)
    if not good or not password:
        audit.record("auth.sign_in_failed", "user", user.id if user else None, username[:80],
                     detail="Browser extension.", username=username[:80])
        return _error("invalid_credentials", "Wrong username or password.", 401)
    if user.role not in service.ROLES:
        return _error("not_allowed", "This account cannot use the browser extension.", 403)
    if getattr(user, "force_password_reset", False):
        return _error("password_change_required",
                      "Sign in to PrivateGlue in a browser tab and change your password first.", 403)
    tf = _two_factor()
    if tf is not None and tf.is_enabled(user):
        account = tf.enabled_account(user.id)
        nonce = secrets.token_urlsafe(24)
        account.sign_in_nonce = nonce
        account.sign_in_failures = 0
        db.session.commit()
        ticket = _serializer().dumps({"uid": user.id, "ver": user.session_version or 0, "nonce": nonce})
        return _json({"step": "code", "ticket": ticket, "username": user.username})
    if service.two_factor_missing(user):
        return _error("two_factor_setup_required",
                      "Your administrator asks for two-factor sign-in. Set it up in PrivateGlue first.", 403)
    return _issue(user, "Browser extension.")


@api_bp.route("/signin/code", methods=["POST"])
@limiter.limit("10 per minute", on_breach=_too_many)
def signin_code():
    data = _body()
    tf = _two_factor()
    expired = _error("start_again", "That took too long. Enter your password again.", 401)
    if tf is None:
        return expired
    try:
        ticket = _serializer().loads(_text(data, "ticket", 1024), max_age=CODE_SECONDS)
        user = db.session.get(User, int(ticket.get("uid")))
    except (BadSignature, TypeError, ValueError, AttributeError):
        return expired
    account = tf.enabled_account(user.id) if user is not None else None
    nonce = ticket.get("nonce")
    if (user is None or account is None or (user.session_version or 0) != ticket.get("ver")
            or not account.sign_in_nonce or not isinstance(nonce, str)
            or not hmac.compare_digest(account.sign_in_nonce, nonce)):
        return expired
    kind = tf.check_code_or_recovery(account, _text(data, "code", 64))
    if not kind:
        account.sign_in_failures = (account.sign_in_failures or 0) + 1
        audit.record("auth.two_factor_failed", "user", user.id, user.username,
                     detail="Browser extension.", username=user.username)
        if account.sign_in_failures >= CODE_MAX_FAILURES:
            account.sign_in_nonce = None
            account.sign_in_failures = 0
            db.session.commit()
            return _error("start_again", "Too many wrong codes. Enter your password again.", 401)
        db.session.commit()
        return _error("wrong_code", "That code did not work. Wait for the next one and try again.", 401)
    account.sign_in_nonce = None
    account.sign_in_failures = 0
    db.session.commit()
    if kind == "recovery":
        audit.record("auth.recovery_code_used", "user", user.id, user.username, username=user.username)
    return _issue(user, "Browser extension, with two-factor code.")


@api_bp.route("/signout", methods=["POST"])
@limiter.limit("30 per minute")
def signout():
    row, user = service.authenticate(_bearer())
    if row is not None:
        service.end(row)
        db.session.commit()
        audit.record("extension.signed_out", "user", user.id, user.username, username=user.username)
    return Response(status=204)


# --- PIN unlock -----------------------------------------------------------------------------

def _pin_key():
    data = request.get_json(silent=True, cache=True) or {}
    pid = data.get("pin_id") if isinstance(data, dict) else ""
    return "ext-pin:" + (pid if isinstance(pid, str) else "")[:32]


def _pin_gone():
    return _error("pin_removed", "The PIN no longer works in this browser. Unlock with your password.", 401)


@api_bp.route("/pin", methods=["POST"])
@limiter.limit("10 per minute", key_func=_token_key, on_breach=_too_many)
def pin_set():
    """Set a PIN for this browser. Only while signed in, so only after a full sign-in."""
    row, user = _signed_in()
    if row is None:
        return _locked()
    data = _body()
    pin = data.get("pin")
    problem = service.pin_problem(pin)
    if problem:
        return _error("weak_pin", problem, 400)
    _, public_id, secret = service.set_pin(user, pin, replace_id=_text(data, "replace", 32) or None)
    db.session.commit()
    audit.record("extension.pin_set", "user", user.id, user.username,
                 detail="Browser extension.", username=user.username)
    return _json({"pin_id": public_id, "pin_secret": secret,
                  "expires_in": int(service.PIN_LIFETIME.total_seconds()),
                  "tries": service.PIN_MAX_FAILURES})


@api_bp.route("/pin/unlock", methods=["POST"])
@limiter.limit("10 per minute", on_breach=_too_many)
@limiter.limit("10 per minute", key_func=_pin_key, on_breach=_too_many)
def pin_unlock():
    data = _body()
    secret = _text(data, "pin_secret", 64)
    row, user = service.find_pin(_text(data, "pin_id", 32), secret)
    if row is None:
        db.session.commit()      # find_pin may have removed a record that can't be used again
        return _pin_gone()
    if service.two_factor_missing(user):
        return _error("two_factor_setup_required",
                      "Your administrator asks for two-factor sign-in. Set it up in PrivateGlue first.", 403)
    if not service.check_pin(row, secret, data.get("pin")):
        removed = row.failures >= service.PIN_MAX_FAILURES
        left = service.PIN_MAX_FAILURES - row.failures
        db.session.commit()
        audit.record("auth.sign_in_failed", "user", user.id, user.username,
                     detail="Browser extension, wrong PIN.", username=user.username)
        if removed:
            audit.record("extension.pin_removed", "user", user.id, user.username,
                         detail="Too many wrong PINs.", username=user.username)
            return _error("pin_removed", "Too many wrong PINs, so the PIN is removed. Unlock with your password.", 401)
        return _json({"error": "wrong_pin", "tries_left": left,
                      "message": f"Wrong PIN. {left} {'try' if left == 1 else 'tries'} left before you need your password."}, 401)
    db.session.commit()
    return _issue(user, "Browser extension, with PIN.")


@api_bp.route("/pin/forget", methods=["POST"])
@limiter.limit("30 per minute")
def pin_forget():
    """Remove this browser's PIN. The device secret is proof enough: no sign-in needed."""
    data = _body()
    row, user = service.find_pin(_text(data, "pin_id", 32), _text(data, "pin_secret", 64))
    if row is not None:
        db.session.delete(row)
        audit.record("extension.pin_removed", "user", user.id, user.username,
                     detail="Removed in the browser extension.", username=user.username)
    db.session.commit()
    return Response(status=204)


def _device_hosts(cred):
    hosts = []
    for device in cred.devices:
        hosts.extend(h for h in (device.ip_address, device.hostname) if h)
    return hosts


def _has_code_ids(ids):
    if not ids or features.get("totp") is None:
        return set()
    from backend.features.totp import CredentialTotp
    return {cid for (cid,) in db.session.query(CredentialTotp.credential_id)
            .filter(CredentialTotp.credential_id.in_(ids))}


def _item(cred, with_code, outcome=None, saved_host=None):
    item = {"id": cred.id, "title": cred.title, "username": cred.username or "",
            "address": (cred.address or "") if hasattr(cred, "address") else "",
            "devices": sorted((d.hostname for d in cred.devices), key=str.lower),
            "has_code": cred.id in with_code}
    if outcome:
        item["match"] = outcome
        item["saved_host"] = saved_host
    return item


def _candidates():
    query = Credential.query.options(selectinload(Credential.devices))
    return query.order_by(Credential.title, Credential.id).all()


@api_bp.route("/match", methods=["GET"])
@limiter.limit("120 per minute", key_func=_token_key)
def match():
    row, user = _signed_in()
    if row is None:
        return _locked()
    page = matching.parse_page(request.args.get("url", ""))
    if page is None:
        return _json({"page": None, "exact": [], "warnings": []})
    exact, warnings = [], []
    for cred in _candidates():
        outcome, saved_host = matching.judge(page, getattr(cred, "address", None), _device_hosts(cred))
        if outcome == "exact":
            exact.append((cred, outcome, saved_host))
        elif outcome:
            warnings.append((cred, outcome, saved_host))
    with_code = _has_code_ids([c.id for c, _, _ in exact + warnings])
    return _json({
        "page": {"origin": page.origin, "host": page.host, "scheme": page.scheme},
        "exact": [_item(c, with_code, o, h) for c, o, h in exact],
        # Only worth a warning when nothing on this page is a saved address.
        "warnings": [] if exact else [_item(c, with_code, o, h) for c, o, h in warnings],
    })


def _like(text):
    escaped = text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"%{escaped}%"


@api_bp.route("/search", methods=["GET"])
@limiter.limit("120 per minute", key_func=_token_key)
def search():
    row, user = _signed_in()
    if row is None:
        return _locked()
    text = (request.args.get("q") or "").strip()[:100]
    if not text:
        return _json({"query": "", "credentials": [], "more": False})
    like = _like(text)
    conditions = [Credential.title.ilike(like, escape="\\"), Credential.username.ilike(like, escape="\\")]
    if hasattr(Credential, "address"):
        conditions.append(Credential.address.ilike(like, escape="\\"))
    on_device = (db.session.query(Credential.id).join(Credential.devices)
                 .filter(db.or_(Device.hostname.ilike(like, escape="\\"),
                                Device.ip_address.ilike(like, escape="\\"))))
    conditions.append(Credential.id.in_(on_device))
    found = (Credential.query.options(selectinload(Credential.devices))
             .filter(db.or_(*conditions)).order_by(Credential.title, Credential.id)
             .limit(SEARCH_LIMIT + 1).all())
    with_code = _has_code_ids([c.id for c in found])
    return _json({"query": text, "credentials": [_item(c, with_code) for c in found[:SEARCH_LIMIT]],
                  "more": len(found) > SEARCH_LIMIT})


@api_bp.route("/secret", methods=["POST"])
@limiter.limit("60 per minute", key_func=_token_key)
def secret():
    row, user = _signed_in()
    if row is None:
        return _locked()
    data = _body()
    purpose = _text(data, "purpose", 20)
    if purpose not in PURPOSES:
        return _error("bad_request", "Say what the secret is for: " + ", ".join(PURPOSES) + ".", 400)
    try:
        cred = db.session.get(Credential, int(data.get("credential_id")))
    except (TypeError, ValueError):
        cred = None
    if cred is None:
        return _error("not_found", "That login no longer exists.", 404)

    if purpose == "fill":
        # The extension checks this too. Checked here again so a fill can only ever go to a
        # page that is the login's saved address, whatever the extension's code says.
        page = matching.parse_page(_text(data, "url", matching.MAX_URL))
        outcome = matching.judge(page, getattr(cred, "address", None), _device_hosts(cred))[0] if page else None
        if outcome != "exact":
            audit.record("credential.fill_refused", "credential", cred.id, cred.title,
                         detail="The page was not a saved address of this login.", username=user.username)
            return _error("not_this_page", "This page is not a saved address of this login, so it is not filled.", 403)
        password = cred.get_decrypted_password()
        if password == "[Unable to decrypt]":
            return _error("unreadable", "The stored password cannot be read.", 500)
        audit.record("credential.filled_by_extension", "credential", cred.id, cred.title,
                     detail=f"Filled on {page.origin}.", username=user.username)
        return _json({"username": cred.username or "", "password": password, "origin": page.origin})

    if purpose == "copy_password":
        password = cred.get_decrypted_password()
        if password == "[Unable to decrypt]":
            return _error("unreadable", "The stored password cannot be read.", 500)
        audit.record("credential.password_copied", "credential", cred.id, cred.title,
                     detail="In the browser extension.", username=user.username)
        return _json({"password": password})

    # copy_code
    if features.get("totp") is None:
        return _error("no_code", "This login has no one-time code.", 404)
    from backend.features import totp as totp_feature
    code_row = totp_feature.CredentialTotp.query.filter_by(credential_id=cred.id).first()
    found = totp_feature.current_code(code_row) if code_row is not None else None
    if found is None:
        return _error("no_code", "This login has no one-time code.", 404)
    audit.record("credential.code_copied", "credential", cred.id, cred.title,
                 detail="In the browser extension.", username=user.username)
    return _json({"code": found["code"], "seconds_left": found["seconds_left"]})
