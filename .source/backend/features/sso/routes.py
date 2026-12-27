"""Pages of single sign-on: the way to the provider and back, linking on the profile and the
administrator's settings."""
import hmac
import time

from flask import (Blueprint, current_app, flash, redirect, render_template, request,
                   session, url_for)
from flask_login import current_user, login_required

from backend.extensions import db, limiter
from backend.models.users import User
from backend.utils import audit
from backend.utils.rbac import admin_required, readonly_required
from backend.utils.security import is_safe_redirect_target

from . import oidc, service
from .models import SsoSetting
from .oidc import SsoError

bp = Blueprint("sso", __name__)

FLOW_KEY = "sso_flow"
FLOW_SECONDS = 10 * 60


def redirect_uri():
    """Where the provider sends people back to. Has to be registered there."""
    extra = {"_scheme": "https"} if current_app.config.get("SESSION_COOKIE_SECURE") else {}
    return url_for("sso.callback", _external=True, **extra)


def _to_provider(row, mode, next_url="", remember=False):
    """Remember this sign-in in the session and return the provider's address for it."""
    doc = oidc.discover(row.issuer)
    flow = oidc.new_flow()
    session[FLOW_KEY] = dict(flow, mode=mode, issuer=row.issuer, started=int(time.time()),
                             redirect_uri=redirect_uri(), remember=remember,
                             user=current_user.get_id() if mode == "link" else None,
                             next=next_url if is_safe_redirect_target(next_url) else "")
    return oidc.authorization_url(doc, row.client_id, session[FLOW_KEY]["redirect_uri"], flow)


def _back(mode, message, category="danger"):
    flash(message, category)
    if mode == "link" and current_user.is_authenticated:
        return redirect(url_for("auth.profile"))
    return redirect(url_for("auth.login"))


def _provider_reason():
    """What the provider said went wrong. Comes from the address bar, so it is cut down to
    plain text of a limited length. Only reached with the state of this browser's sign-in."""
    def clean(name, limit):
        text = "".join(c for c in request.args.get(name, "") if c.isprintable())
        return " ".join(text.split())[:limit]

    error, description = clean("error", 60), clean("error_description", 250)
    if not error:
        return "no sign-in code."
    return f"{error} ({description})" if description else error


@bp.route("/sso/start")
@limiter.limit("20 per minute")
def start():
    row = service.active()
    if row is None:
        return redirect(url_for("auth.login"))
    if current_user.is_authenticated:
        return redirect(url_for("index"))
    try:
        return redirect(_to_provider(row, "signin", request.args.get("next", ""),
                                     remember=request.args.get("remember") == "1"))
    except SsoError as exc:
        return _back("signin", f"Signing in with {row.name} does not work right now. {exc}")


@bp.route("/sso/callback")
@limiter.limit("20 per minute")
def callback():
    row = service.active()
    flow = session.pop(FLOW_KEY, None)   # one use only
    if row is None:
        return redirect(url_for("auth.login"))
    if (not isinstance(flow, dict) or flow.get("issuer") != row.issuer
            or not hmac.compare_digest(request.args.get("state", "").encode(),
                                       str(flow.get("state", "")).encode())
            or not 0 <= time.time() - flow.get("started", 0) <= FLOW_SECONDS):
        return _back("signin", "That sign-in expired or was already used. Try again.", "warning")
    mode = flow.get("mode")
    if mode == "link" and (not current_user.is_authenticated or current_user.get_id() != flow.get("user")):
        return _back("signin", "Sign in first, then link the account on your profile.", "warning")
    code = request.args.get("code", "")
    if request.args.get("error") or not code:
        message = f"{row.name} did not sign you in. It answered: {_provider_reason()}"
        audit.record("auth.sso_failed", "user", None, row.name, username="", detail=message)
        return _back(mode, message, "warning")

    try:
        doc = oidc.discover(row.issuer)
        answered_by = request.args.get("iss")
        if answered_by is not None and answered_by != doc["issuer"]:
            raise SsoError("The answer came from another provider.")
        tokens = oidc.exchange(doc, row.client_id, service.client_secret(row), code,
                               flow["redirect_uri"], flow["verifier"])
        claims = oidc.verify_id_token(doc, row.client_id, tokens.get("id_token") or "", flow["nonce"])
        issuer, subject = doc["issuer"], claims["sub"]

        if mode == "link":
            user = current_user._get_current_object()
            service.link(user, issuer, subject)
            db.session.commit()
            audit.record("auth.sso_linked", "user", user.id, user.username)
            flash(f"Linked. You can now sign in with {row.name}.", "success")
            return redirect(url_for("auth.profile"))

        user = service.linked_user(issuer, subject)
        if user is None:
            if not row.allow_new_users:
                raise SsoError("No PrivateGlue user is linked to that account yet. Sign in with "
                               "your password and link it on your profile.")
            user = service.create_user(row, oidc.preferred_username(doc, tokens, claims), issuer, subject)
    except SsoError as exc:
        db.session.rollback()
        audit.record("auth.sso_failed", "user", None, row.name, username="", detail=str(exc))
        return _back(mode, str(exc))

    return _sign_in(user, flow.get("next") or "", flow.get("remember") is True)


def _sign_in(user, next_url, remember):
    from backend.features.two_factor import service as two_factor
    from backend.routes.auth import finish_sign_in
    if user.username == service.DEMO_USERNAME:
        return _back("signin", "The demo account cannot sign in this way.")
    trusted = service.trusts_second_factor()
    if trusted and two_factor.policy_applies(user) and not two_factor.is_enabled(user):
        # "The provider was enough" is remembered in the browser session only. A longer
        # "keep me signed in" would come back without it and ask to set up two-factor.
        remember = False
    if not trusted and two_factor.begin_sign_in(user, remember, next_url):
        return redirect(url_for("two_factor.verify"))
    response = finish_sign_in(user, remember, next_url)
    if trusted:
        session[service.SECOND_FACTOR_KEY] = user.get_id()
    return response


# --- linking, on the profile -----------------------------------------------------------------

@bp.route("/profile/sso/link", methods=["GET", "POST"])
@limiter.limit("5 per minute", methods=["POST"])
@login_required
@readonly_required
def link():
    row = service.active()
    if row is None or current_user.username == service.DEMO_USERNAME:
        return redirect(url_for("auth.profile"))
    if request.method == "POST":
        # A link is a new way into the account that outlives this session: ask the password.
        if not current_user.check_password(request.form.get("password", "")):
            return render_template("features/sso/link.html", name=row.name,
                                   error="That is not your password.")
        try:
            target = _to_provider(row, "link")
        except SsoError as exc:
            return _back("link", f"{row.name} cannot be reached right now. {exc}")
        # A page that moves on by itself: a redirect straight from this form would be
        # stopped by the content security policy (form-action).
        return render_template("features/sso/continue.html", name=row.name, target=target)
    return render_template("features/sso/link.html", name=row.name, error=None)


@bp.route("/profile/sso/unlink", methods=["POST"])
@login_required
@readonly_required
def unlink():
    user = current_user._get_current_object()
    if service.identity_of(user) is None:
        return redirect(url_for("auth.profile"))
    if service.has_no_password(user):
        flash("This account has no password of its own, so the link is the only way in. "
              "Ask an administrator to set a password first.", "warning")
        return redirect(url_for("auth.profile"))
    service.unlink(user.id)
    db.session.commit()
    audit.record("auth.sso_unlinked", "user", user.id, user.username)
    flash("Unlinked.", "success")
    return redirect(url_for("auth.profile"))


# --- administration --------------------------------------------------------------------------

@bp.route("/admin/users/<int:user_id>/sso/unlink", methods=["POST"])
@login_required
@admin_required
def admin_unlink(user_id):
    user = db.session.get(User, user_id)
    if user is None or service.identity_of(user) is None:
        return redirect(url_for("admin.list_users"))
    service.unlink(user.id)
    if user.id != current_user.id:
        user.invalidate_sessions()
    db.session.commit()
    audit.record("auth.sso_unlinked", "user", user.id, user.username)
    flash(f"Sign-in link of '{user.username}' removed.", "success")
    return redirect(url_for("admin.edit_user", user_id=user.id))


def _settings_page(form, error=None, status=200):
    return render_template("features/sso/settings.html", form=form, error=error,
                           callback=redirect_uri(), roles=service.ROLES_FOR_NEW_USERS), status


def _form_of(row):
    return {"enabled": bool(row and row.enabled), "name": row.name if row else "",
            "issuer": row.issuer if row else "", "client_id": row.client_id if row else "",
            "has_secret": bool(row and row.client_secret),
            "allow_new_users": bool(row and row.allow_new_users),
            "new_user_role": row.new_user_role if row else "readonly",
            "trust_second_factor": bool(row and row.trust_second_factor)}


@bp.route("/admin/sign-in-provider", methods=["GET", "POST"])
@login_required
@admin_required
def settings():
    if current_app.config.get("DEMO_MODE"):
        flash("The sign-in provider cannot be set up in demo mode.", "warning")
        return redirect(url_for("index"))
    row = service.setting()
    if request.method == "GET":
        return _settings_page(_form_of(row))

    form = _form_of(row)
    for field, limit in (("name", 60), ("issuer", 300), ("client_id", 300)):
        form[field] = request.form.get(field, "").strip()[:limit]
    for field in ("enabled", "allow_new_users", "trust_second_factor"):
        form[field] = request.form.get(field) == "1"
    role = request.form.get("new_user_role")
    form["new_user_role"] = role if role in service.ROLES_FOR_NEW_USERS else "readonly"
    secret = request.form.get("client_secret", "").strip()[:500]

    issuer_changed = row is not None and row.issuer and row.issuer != form["issuer"]
    keeps_secret = row is not None and row.client_secret and not issuer_changed
    problem = None
    if form["enabled"]:
        if not (form["name"] and form["issuer"] and form["client_id"]):
            problem = "Fill in the name, the provider address and the client ID."
        elif not secret and not keeps_secret:
            problem = ("Type the client secret again: the provider address changed."
                       if issuer_changed else "Fill in the client secret.")
        else:
            try:
                oidc.discover(form["issuer"])
            except SsoError as exc:
                problem = str(exc)
    if problem:
        return _settings_page(form, problem + " Nothing was saved.", 200)

    if row is None:
        row = SsoSetting(id=1)
        db.session.add(row)
    for field in ("enabled", "name", "issuer", "client_id", "allow_new_users",
                  "new_user_role", "trust_second_factor"):
        setattr(row, field, form[field])
    if secret:
        row.client_secret = service.encrypt(secret)
    elif issuer_changed:
        row.client_secret = None   # never send a stored secret to a new address
    db.session.commit()
    audit.record("settings.sso_changed",
                 detail=(f"On, {row.issuer}. " if row.enabled else "Off. ")
                 + ("New users allowed as " + row.new_user_role + "." if row.allow_new_users else ""))
    flash("Saved.", "success")
    return redirect(url_for("sso.settings"))
