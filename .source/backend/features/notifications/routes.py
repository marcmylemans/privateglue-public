"""The admin page: channels, what to send, and what was sent lately."""
import re
from datetime import datetime
from urllib.parse import urlsplit

from flask import Blueprint, abort, current_app, flash, redirect, render_template, request, url_for
from flask_login import login_required

from backend import features
from backend.extensions import db, limiter
from backend.utils import audit
from backend.utils.rbac import admin_required

from . import channels as channel_mod
from . import engine, targets

bp = Blueprint("notifications", __name__)

_TIME = re.compile(r"^([01]\d|2[0-3]):([0-5]\d)$")
BASE_URL_MAX = 300


def _demo_refused():
    if current_app.config.get("DEMO_MODE"):
        flash("Notifications cannot be changed or sent in demo mode.", "warning")
        return True
    return False


def _kind_or_404(kind):
    if kind not in channel_mod.CHANNELS:
        abort(404)
    return channel_mod.CHANNELS[kind]


def clean_base_url(raw):
    """(value, problem). Empty is fine: messages then carry no links."""
    raw = (raw or "").strip().rstrip("/")
    if not raw:
        return None, None
    try:
        parts = urlsplit(raw)
        parts.port  # noqa: B018
    except ValueError:
        return None, "The address of this PrivateGlue cannot be read."
    if (parts.scheme.lower() not in ("http", "https") or not parts.hostname or parts.query
            or parts.fragment or parts.username or parts.password or len(raw) > BASE_URL_MAX):
        return None, "The address of this PrivateGlue should look like https://glue.example.com."
    return raw, None


@bp.route("/admin/notifications")
@login_required
@admin_required
def settings_page():
    s = engine.settings_row()
    rows = {kind: engine.channel_row(kind) for kind in channel_mod.KINDS}
    db.session.commit()
    server_now = datetime.now().astimezone()
    recent = engine.recent()
    return render_template(
        "features/notifications/settings.html",
        s=s, channels=channel_mod.CHANNELS, rows=rows, security_kinds=engine.SECURITY_KINDS,
        recent=[(m, engine.describe(m)) for m in recent],
        server_time=server_now.strftime("%H:%M"), server_zone=server_now.tzname() or "",
        public_only=targets.public_only(), has_dates=features.get("dates") is not None,
        has_passwords=features.get("password_age") is not None,
        catch_up_days=engine.CATCH_UP_DAYS,
    )


@bp.route("/admin/notifications/<kind>", methods=["POST"])
@login_required
@admin_required
def save_channel(kind):
    spec = _kind_or_404(kind)
    if _demo_refused():
        return redirect(url_for("notifications.settings_page"))
    ch = engine.channel_row(kind)
    settings, secrets, problems = channel_mod.read_form(kind, request.form, ch.settings, ch.secrets)
    if channel_mod.needs_secret_again(kind, request.form, ch.settings, ch.secrets, settings):
        for problem in problems:
            flash(problem, "danger")
        flash("Nothing was saved.", "warning")
        return redirect(url_for("notifications.settings_page") + f"#channel-{kind}")
    if not problems:
        try:
            channel_mod.check_target(kind, settings)
        except channel_mod.SendError as exc:
            problems.append(str(exc))
    wanted_on = request.form.get("enabled") == "on"
    mode = request.form.get("mode")
    mode = mode if mode in ("digest", "item") else spec["default_mode"]
    was_on = ch.enabled

    ch.settings, ch.secrets = settings, secrets
    if ch.mode == "digest" and mode == "item":
        engine.release_held(kind)
    ch.mode = mode
    ch.enabled = wanted_on and not problems
    if was_on and not ch.enabled:
        engine.forget_waiting(kind)
    ch.last_error, ch.last_error_at = None, None  # new settings: the old error may not apply
    db.session.commit()

    for problem in problems:
        flash(problem, "danger")
    if problems and wanted_on:
        flash(f"{spec['label']} stays turned off until this is fixed.", "warning")
    if not problems:
        audit.record("notifications.settings_saved", None, None, spec["label"],
                     detail=f"{spec['label']} turned {'on' if ch.enabled else 'off'}.")
        flash(f"{spec['label']} settings saved.", "success")
    return redirect(url_for("notifications.settings_page") + f"#channel-{kind}")


@bp.route("/admin/notifications/<kind>/test", methods=["POST"])
@limiter.limit("30 per hour", methods=["POST"])
@login_required
@admin_required
def test_channel(kind):
    spec = _kind_or_404(kind)
    if _demo_refused():
        return redirect(url_for("notifications.settings_page"))
    ch = engine.channel_row(kind)
    db.session.commit()
    # The test uses what is in the form now, so a setting can be tried before it is saved.
    settings, secrets, problems = channel_mod.read_form(kind, request.form, ch.settings, ch.secrets)
    if problems:
        for problem in problems:
            flash(problem, "danger")
        return redirect(url_for("notifications.settings_page") + f"#channel-{kind}")
    error = engine.send_test(kind, settings, secrets)
    audit.record("notifications.test_sent", None, None, spec["label"],
                 detail="It was sent." if error is None else "It could not be sent.")
    if error is None:
        flash(f"Test message sent by {spec['label'].lower()}. Check that it arrived.", "success")
    else:
        flash(f"The test message was not sent. {error}", "danger")
    return redirect(url_for("notifications.settings_page") + f"#channel-{kind}")


@bp.route("/admin/notifications/what", methods=["POST"])
@login_required
@admin_required
def save_what():
    if _demo_refused():
        return redirect(url_for("notifications.settings_page"))
    s = engine.settings_row()
    problems = []
    base_url, problem = clean_base_url(request.form.get("base_url"))
    if problem:
        problems.append(problem)
    else:
        s.base_url = base_url
    when = (request.form.get("digest_time") or "").strip()[:5]
    if _TIME.match(when):
        s.digest_time = when
    else:
        problems.append("Pick the time of the daily summary as hours and minutes, such as 08:00.")
    s.send_dates = request.form.get("send_dates") == "on"
    s.send_passwords = request.form.get("send_passwords") == "on"
    for _key, (column, _label, _desc) in engine.SECURITY_KINDS.items():
        setattr(s, column, request.form.get(column) == "on")
    db.session.commit()
    for problem in problems:
        flash(problem, "danger")
    if not problems:
        audit.record("notifications.settings_saved", None, None, "What to send")
        flash("Saved.", "success")
    return redirect(url_for("notifications.settings_page") + "#what")
