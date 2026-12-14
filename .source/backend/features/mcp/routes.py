"""Pages of the MCP feature and the /mcp address itself.

Two blueprints:

* ``mcp_api``: only ``/mcp``, for AI agents. Exempt from CSRF because it never uses the
  session cookie: a bearer token is the only way in, and the cookie is removed from these
  requests before Flask sees them (see ``strip_cookies``).
* ``mcp``: the pages for people (profile, administration), with the usual sign-in, role
  checks and CSRF tokens.
"""
import hashlib
import json

from flask import (Blueprint, Response, current_app, flash, jsonify, redirect, render_template,
                   request, url_for)
from flask_login import current_user, login_required

from backend import features
from backend.extensions import db, limiter
from backend.models.users import User
from backend.utils import audit
from backend.utils.rbac import admin_required, readonly_required

from . import protocol, service, tools
from .models import McpToken

api_bp = Blueprint("mcp_api", __name__)
bp = Blueprint("mcp", __name__)

MCP_PATH = "/mcp"
MAX_BODY = 256 * 1024
FAILED_TOKEN_LIMIT = "20 per minute"     # per address, only answers that were 401
CALL_LIMIT = "120 per minute"            # per token
ALL_METHODS = ["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"]
_QUERY_TOKEN_KEYS = {"token", "access_token", "accesstoken", "api_key", "apikey", "key", "auth",
                     "authorization", "bearer"}


# --- keeping /mcp free of cookies -------------------------------------------------------------

class strip_cookies:
    """WSGI wrapper: requests to /mcp arrive without their Cookie header, and answers leave
    without Set-Cookie. So a signed-in browser session can never act on /mcp, and none of the
    app's session checks (forced password change, two-factor policy, session version) see a
    signed-in user there."""

    def __init__(self, wsgi_app):
        self.wsgi_app = wsgi_app
        self.pg_mcp_wrapped = True

    def __call__(self, environ, start_response):
        path = environ.get("PATH_INFO") or ""
        if path != MCP_PATH and not path.startswith(MCP_PATH + "/"):
            return self.wsgi_app(environ, start_response)
        environ.pop("HTTP_COOKIE", None)

        def start(status, headers, exc_info=None):
            headers = [(k, v) for k, v in headers if k.lower() != "set-cookie"]
            return start_response(status, headers, exc_info) if exc_info else start_response(status, headers)

        return self.wsgi_app(environ, start)


# --- /mcp -----------------------------------------------------------------------------------

def _json(payload, status):
    response = Response(json.dumps(payload, ensure_ascii=False, separators=(",", ":")),
                        status=status, mimetype="application/json")
    return response


def _token_key():
    raw = request.headers.get("Authorization", "")
    return "mcp-token:" + hashlib.sha256(raw.encode("utf-8", "replace")).hexdigest()[:32]


def _too_many(limit):
    response = _json({"error": "too_many_requests",
                      "error_description": "Too many requests. Wait a minute and try again."}, 429)
    response.headers["Retry-After"] = "60"
    return response


def _origin_ok():
    """No Origin header (AI tools are not browsers), or this server's own origin."""
    origin = request.headers.get("Origin")
    if origin is None:
        return True
    own = request.host_url.rstrip("/").lower()
    return origin.strip().rstrip("/").lower() == own


def _token_in_query():
    for key, value in request.args.items(multi=True):
        if key.lower() in _QUERY_TOKEN_KEYS or service.TOKEN_PREFIX in (value or "") or \
                service.TOKEN_PREFIX in key:
            return True
    return False


def _bearer():
    header = request.headers.get("Authorization", "")
    scheme, _, value = header.strip().partition(" ")
    if scheme.lower() != "bearer":
        return None
    return value.strip() or None


def _unauthorized(presented):
    realm = 'Bearer realm="PrivateGlue"'
    if presented:
        challenge = realm + ', error="invalid_token", error_description="The token is not valid"'
        description = ("The token is not valid. It may be mistyped, revoked, past its end date, or "
                       "the account's password changed. Make a new one on your profile page in PrivateGlue.")
    else:
        challenge = realm
        description = "Send a PrivateGlue token in the Authorization header: Authorization: Bearer pg_..."
    response = _json({"error": "invalid_token" if presented else "unauthorized",
                      "error_description": description}, 401)
    response.headers["WWW-Authenticate"] = challenge
    return response


class _Dispatcher:
    def __init__(self, token_row, user):
        self.token = token_row
        self.user = user

    def tools_list(self, version, modern):
        return tools.listed(self.token)

    def tools_call(self, name, arguments, version, modern):
        tool = tools.get(name)
        if tool is None:
            raise protocol.UnknownTool(name)
        ctx = {"token": self.token, "user": self.user}
        target = None
        try:
            args = tools.validate(tool["inputSchema"], arguments)
            structured, target = tools.HANDLERS[name](args, ctx)
            outcome = "ok"
            result = {"content": [{"type": "text", "text": json.dumps(structured, ensure_ascii=False,
                                                                       separators=(",", ":"))}],
                      "structuredContent": structured, "isError": False}
        except tools.ToolError as exc:
            target = ctx.get("target")
            outcome = "refused" if name == tools.SECRET_TOOL else "error"
            result = {"content": [{"type": "text", "text": str(exc)}], "isError": True}
        except Exception as exc:  # a bug must not leak details or leave the session broken
            db.session.rollback()
            print(f"[mcp] {name} failed: {type(exc).__name__}")
            if current_app.testing:
                raise
            outcome = "error"
            result = {"content": [{"type": "text", "text": "Something went wrong in PrivateGlue. Try again later."}],
                      "isError": True}
        self._record(name, target, outcome, ctx.get("secret_read") if outcome == "ok" else None)
        return result

    def _record(self, name, target, outcome, secret_read):
        target_type, target_id, label = target if target else (None, None, None)
        username = self.user.username
        service.log_call(self.token, username, name, label, outcome)
        db.session.commit()
        detail = f'{name}, by token "{self.token.name}".'
        if outcome == "refused":
            detail = f'{name}, by token "{self.token.name}". Refused.'
        audit.record("mcp.tool_called", target_type, target_id, label, detail=detail, username=username)
        if secret_read:
            audit.record("credential.secret_read_by_agent", "credential", target_id, label,
                         detail=f'{secret_read} read by AI agent token "{self.token.name}".',
                         username=username)


@api_bp.route(MCP_PATH, methods=ALL_METHODS, provide_automatic_options=False)
@limiter.limit(FAILED_TOKEN_LIMIT, deduct_when=lambda response: response.status_code == 401,
               on_breach=_too_many)
@limiter.limit(CALL_LIMIT, key_func=_token_key, on_breach=_too_many)
def endpoint():
    if not service.is_enabled():
        # As if the address did not exist, so nobody can tell the feature is there.
        return render_template("errors/404.html"), 404
    if not _origin_ok():
        return _json(protocol.error(None, protocol.INVALID_REQUEST,
                                    "Requests from web pages on other sites are refused."), 403)
    if request.method != "POST":
        # No event stream to open (GET) and no session to end (DELETE).
        response = _json({"error": "method_not_allowed", "error_description": "Use POST."}, 405)
        response.headers["Allow"] = "POST"
        return response
    if _token_in_query():
        return _json({"error": "invalid_request",
                      "error_description": ("Do not put the token in the address: addresses end up in logs. "
                                            "Send it in the Authorization header, and revoke a token that was "
                                            "sent this way.")}, 400)
    presented = _bearer()
    token_row, user = service.authenticate(presented) if presented else (None, None)
    if token_row is None:
        return _unauthorized(bool(presented or request.headers.get("Authorization")))

    service.touch(token_row)
    db.session.commit()

    if request.content_length is not None and request.content_length > MAX_BODY:
        return _json(protocol.error(None, protocol.INVALID_REQUEST, "The request is too large."), 413)
    body = request.get_data(cache=False)
    if len(body) > MAX_BODY:
        return _json(protocol.error(None, protocol.INVALID_REQUEST, "The request is too large."), 413)

    status, payload = protocol.handle(body, request.headers, _Dispatcher(token_row, user))
    if payload is None:
        return Response(status=status)
    return _json(payload, status)


# --- the profile: tokens of the signed-in user ------------------------------------------------

def _user_key():
    return "mcp-token-create:" + str(getattr(current_user, "id", "none"))


def _two_factor_service():
    """The two-factor feature's checks, or None when that feature is not installed."""
    if features.get("two_factor") is None:
        return None
    from backend.features.two_factor import service as two_factor
    return two_factor


def _needs_code(user):
    tf = _two_factor_service()
    return tf is not None and tf.is_enabled(user)


def _refuse_demo_user():
    if getattr(current_user, "username", None) == "demo":
        flash("The demo account cannot use this.", "warning")
        return redirect(url_for("index"))
    return None


def _form_page(error=None, values=None):
    user = current_user._get_current_object()
    return render_template("features/mcp/new_token.html", error=error, values=values or {},
                           state=service.state(), needs_code=_needs_code(user),
                           choices=service.EXPIRY_CHOICES, default_expiry=service.EXPIRY_DEFAULT,
                           count=len(service.tokens_of(user.id)), max_tokens=service.MAX_TOKENS_PER_USER)


@bp.route("/profile/ai-agents/new", methods=["GET", "POST"])
@limiter.limit("10 per minute", methods=["POST"])
@limiter.limit("30 per hour", methods=["POST"], key_func=lambda: _user_key())
@login_required
@readonly_required
def new_token():
    refused = _refuse_demo_user()
    if refused:
        return refused
    user = current_user._get_current_object()
    if not service.is_enabled():
        flash("An administrator has not turned on access for AI agents.", "warning")
        return redirect(url_for("auth.profile"))
    if len(service.tokens_of(user.id)) >= service.MAX_TOKENS_PER_USER:
        flash(f"You have {service.MAX_TOKENS_PER_USER} tokens, the most there can be. Revoke one first.", "warning")
        return redirect(url_for("auth.profile"))
    if request.method == "GET":
        return _form_page()

    values = {"name": service.clean_name(request.form.get("name")),
              "expiry": request.form.get("expiry", ""),
              "secrets": request.form.get("may_read_secrets") == "1"}
    ok, expires_at = service.expiry_from_choice(values["expiry"])
    if not values["name"]:
        return _form_page("Give the token a name, so you know later where it is used.", values)
    if not ok:
        return _form_page("Choose when the token ends from the list.", values)
    allow_secrets = values["secrets"] and service.secrets_policy() == "switch"

    # Password first: a wrong password must not use up a good code.
    good = user.check_password(request.form.get("password", ""))
    tf = _two_factor_service()
    if good and tf is not None and tf.is_enabled(user):
        good = bool(tf.check_code_or_recovery(tf.enabled_account(user.id), request.form.get("code", "")[:64]))
    if not good:
        db.session.commit()   # a used recovery code stays used, like on the two-factor pages
        audit.record("mcp.token_refused", "user", user.id, user.username,
                     detail="Wrong password or code when making a token.")
        return _form_page("The password or the code is not right.", values)

    row, token = service.create_token(user, values["name"], expires_at, allow_secrets)
    db.session.commit()
    ends = row.expires_at.strftime("%d %b %Y") if row.expires_at else "no end date"
    audit.record("mcp.token_created", "user", user.id, user.username,
                 detail=f'Token "{row.name}", ends {ends}, '
                        f'{"may" if row.may_read_secrets else "may not"} read secrets.')
    return render_template("features/mcp/token_created.html", token=token, row=row,
                           address=url_for("mcp_api.endpoint", _external=True), state=service.state())


@bp.route("/profile/ai-agents/<int:token_id>/revoke", methods=["POST"])
@login_required
@readonly_required
def revoke_own(token_id):
    row = db.session.get(McpToken, token_id)
    if row is None or row.user_id != current_user.id:
        flash("That token no longer exists.", "info")
        return redirect(url_for("auth.profile"))
    name = _revoke(row, current_user.username)
    flash(f'Token "{name}" revoked. It no longer works.', "success")
    return redirect(url_for("auth.profile") + "#mcpPanelTitle")


def _revoke(row, owner_name):
    """Delete a token. Returns its name."""
    name, user_id = row.name, row.user_id
    db.session.delete(row)
    db.session.commit()
    audit.record("mcp.token_revoked", "user", user_id, owner_name, detail=f'Token "{name}".')
    return name


# --- administration ----------------------------------------------------------------------------

@bp.route("/admin/ai-agents")
@login_required
@admin_required
def admin_page():
    users = {u.id: u for u in User.query.all()}
    tokens = [(row, users.get(row.user_id)) for row in service.all_tokens()]
    return render_template("features/mcp/admin.html", state=service.state(), tokens=tokens,
                           calls=service.recent_calls(20), now=service.utcnow(),
                           address=url_for("mcp_api.endpoint", _external=True),
                           token_status=service.token_status)


@bp.route("/admin/ai-agents/settings", methods=["POST"])
@login_required
@admin_required
def save_settings():
    policy = service.feature_policy()
    if policy == "demo":
        flash("This cannot be turned on in demo mode.", "warning")
        return redirect(url_for("mcp.admin_page"))
    if policy == "never":
        flash("Access for AI agents is turned off in this server's settings.", "warning")
        return redirect(url_for("mcp.admin_page"))
    before = service.stored_switches()
    after = service.set_switches(request.form.get("enabled") == "1", request.form.get("secrets") == "1",
                                 by=current_user.username)
    db.session.commit()
    if after != before:
        audit.record("mcp.settings_changed",
                     detail=(f"AI agents may connect: {'on' if after['enabled'] else 'off'}. "
                             f"May read shared secrets: {'on' if after['secrets'] else 'off'}."))
    flash("Saved.", "success")
    return redirect(url_for("mcp.admin_page"))


@bp.route("/admin/ai-agents/tokens/<int:token_id>/revoke", methods=["POST"])
@login_required
@admin_required
def revoke_any(token_id):
    row = db.session.get(McpToken, token_id)
    if row is None:
        flash("That token no longer exists.", "info")
        return redirect(url_for("mcp.admin_page"))
    owner = db.session.get(User, row.user_id)
    name = _revoke(row, owner.username if owner else None)
    flash(f'Token "{name}" revoked. It no longer works.', "success")
    return redirect(url_for("mcp.admin_page"))
