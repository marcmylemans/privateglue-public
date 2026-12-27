"""Settings, the list of copies and "fetch" for off-site backups (admins only)."""
from flask import Blueprint, current_app, flash, redirect, render_template, request, url_for
from flask_login import login_required

from backend import features
from backend.extensions import limiter
from backend.utils import audit
from backend.utils.rbac import admin_required

from .s3 import S3Error

bp = Blueprint("offsite_backups", __name__)


def _back():
    return redirect(url_for("admin.about_page") + "#offsite-backups")


def _demo_blocked():
    if current_app.config.get("DEMO_MODE"):
        flash("Off-site backups are turned off in demo mode.", "warning")
        return True
    return False


@bp.route("/admin/backup/offsite", methods=["POST"])
@login_required
@admin_required
@limiter.limit("20 per hour")
def save():
    if _demo_blocked():
        return _back()
    from . import clean

    feature = features.get("offsite_backups")
    if request.form.get("forget") == "1":
        feature.forget()
        audit.record("backup.settings_changed", detail="Off-site storage removed.")
        flash("The storage settings and keys are removed. Copies already there stay.", "success")
        return _back()
    enabled = request.form.get("enabled") == "1"
    if not enabled and feature.settings().enabled and not request.form.get("endpoint", "").strip():
        feature.turn_off()
        return _back()
    settings, problem = clean(request.form)
    stored_access, stored_secret = feature.keys()
    access_key = request.form.get("access_key", "").strip() or stored_access
    secret_key = request.form.get("secret_key", "").strip() or stored_secret
    if not problem and not (access_key and secret_key):
        problem = "Enter the access key and the secret key."
    if not problem and not (access_key.isascii() and access_key.isprintable()):
        problem = "That is not an access key."
    if not problem and enabled and not feature.has_password():
        problem = "Set a backup password first, under Backup settings. Copies are only sent with one."
    if problem:
        flash(problem + " Nothing was saved.", "danger")
        return _back()
    can_remove = True
    if enabled:
        try:
            can_remove = feature.test(settings, access_key, secret_key)
        except S3Error as exc:
            flash(f"{exc} Nothing was saved.", "danger")
            return _back()
    feature.save(enabled, settings, access_key, secret_key)
    audit.record("backup.settings_changed",
                 detail=f"Off-site copies {'on' if enabled else 'off'}: {settings['bucket']}.")
    if not can_remove:
        flash("Saved. Copies work, but these keys cannot remove files, so old copies stay in the "
              "bucket. A test file named privateglue-connection-test stays there too.", "warning")
    elif enabled:
        flash("The connection works. The newest backup with a password is copied within a few "
              "minutes; if there is none yet, click Create backup.", "success")
    else:
        flash("Off-site settings saved. Copies are off.", "success")
    return _back()


@bp.route("/admin/backup/offsite/copies")
@login_required
@admin_required
def copies():
    if _demo_blocked():
        return _back()
    feature = features.get("offsite_backups")
    found, problem = [], None
    try:
        found = feature.copies()
    except S3Error as exc:
        problem = str(exc)
    return render_template("features/offsite_backups/copies.html", copies=found, problem=problem,
                           settings=feature.shown())


@bp.route("/admin/backup/offsite/fetch", methods=["POST"])
@login_required
@admin_required
@limiter.limit("10 per hour")
def fetch():
    if _demo_blocked():
        return _back()
    try:
        name = features.get("offsite_backups").fetch(request.form.get("name", ""))
    except S3Error as exc:
        flash(str(exc), "danger")
        return redirect(url_for("offsite_backups.copies"))
    audit.record("backup.offsite_fetched", detail=name)
    return redirect(url_for("admin.restore_backup", filename=name))
