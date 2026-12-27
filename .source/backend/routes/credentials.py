import os
from flask import Blueprint, abort, jsonify, render_template, request, redirect, url_for, flash
from flask_login import current_user, login_required
from sqlalchemy.orm import selectinload
from backend.extensions import db, limiter
from backend.models.credentials import Credential, device_credential_link
from backend.models.devices import Device
from backend.utils.encryption import fernet
from backend.utils.rbac import admin_required, editor_required, readonly_required
from backend.utils import audit, edit_state, paging
from backend.utils.device_picker import device_choices, device_ids
from backend.utils.sqltext import sort_key
from backend import features

credentials_bp = Blueprint("credentials", __name__, template_folder="../templates")


@credentials_bp.route("/credentials")
@login_required
@readonly_required
def list_credentials():
    filter_device = request.args.get("device_id", type=int)
    search = paging.search_text(request.args)

    # "IN (one subquery)" and not a per-row EXISTS (.any()), which took seconds on 15,000
    # credentials.
    link = device_credential_link.c
    query = Credential.query
    if filter_device:
        query = query.filter(Credential.id.in_(
            db.select(link.credential_id).where(link.device_id == filter_device)))
    query = features.refine("credential_query", query, request.args)
    if search:
        linked = Credential.id.in_(
            db.select(link.credential_id).join(Device, Device.id == link.device_id)
            .where(paging.like(Device.hostname, search)))
        query = query.filter(db.or_(
            paging.matches_any([Credential.title, Credential.username], search),
            linked,
            *features.collect("credential_search", search),
        ))
    # One page at a time, with the linked devices loaded in one go instead of per row.
    query = query.options(selectinload(Credential.devices))
    page = paging.paginate(query.order_by(sort_key(Credential.title), Credential.id), request.args)

    return render_template(
        "credentials/index.html",
        credentials=page.items,
        pager=page,
        search=search,
        filter_device=filter_device,
        has_any=bool(page.total) or db.session.query(Credential.id).first() is not None,
    )

@credentials_bp.route("/credentials/clear_filters")
@login_required
@readonly_required
def clear_filters():
    return redirect(url_for("credentials.list_credentials"))


@credentials_bp.route("/credentials/view/<int:id>")
@login_required
@readonly_required
def view_credential(id):
    cred = Credential.query.get_or_404(id)
    audit.record("credential.viewed", "credential", cred.id, cred.title)
    features.emit("credential_viewed", cred)
    db.session.commit()
    return render_template("credentials/view.html", credential=cred,
                           has_password=cred.read_password() != "")


def _per_user_key():
    return f"secret:{current_user.id}" if current_user.is_authenticated else (request.remote_addr or "unknown")


@credentials_bp.route("/credentials/<int:id>/secret", methods=["POST"])
@limiter.limit("60 per minute", key_func=_per_user_key)
@login_required
@readonly_required
def reveal_secret(id):
    """The password, a hidden extra field or an old password, one at a time, for the show and
    copy buttons. The page itself holds no secret, so nobody gets one without this being
    written to the activity log first."""
    cred = Credential.query.get_or_404(id)
    kind, _, item_id = request.form.get("what", "").partition(":")
    how = request.form.get("how")
    if how not in ("shown", "copied"):
        abort(400)
    if kind == "password" and not item_id:
        value = cred.read_password()
    elif item_id.isdecimal() and len(item_id) < 19:
        value = next(iter(features.collect("credential_secret", cred, kind, int(item_id))), None)
    else:
        abort(400)
    if value is None:
        return jsonify(error="This value cannot be read. It was removed, or saved with another encryption key."), 404
    audit.record(f"credential.{kind}_{how}", "credential", cred.id, cred.title)
    db.session.commit()
    return jsonify(value=value)


def _posted_devices():
    """The devices ticked on the form. Ids that are not numbers or do not exist are left out."""
    ids = device_ids(request.form.getlist("devices"))
    return Device.query.filter(Device.id.in_(ids)).all() if ids else []


def _state(cred):
    return edit_state.of_row(cred, sorted(d.id for d in cred.devices))


def _form_again(problems, cred, status=400):
    """A save was refused: show the form again with what was typed, so nobody has to start
    over. The password is the exception, it is never sent back to the browser."""
    for problem in problems:
        flash(problem, "danger")
    flash("Nothing was saved. Enter the password again if you had typed one.", "warning")
    title = request.form.get("title", "").strip()
    username = request.form.get("username", "").strip()
    notes = request.form.get("notes", "").strip()
    linked = device_ids(request.form.getlist("devices"))
    all_devices = device_choices(linked)
    state = request.form.get(edit_state.FIELD) if status == 400 or cred is None else _state(cred)
    if cred is None:
        page = render_template("credentials/form.html", create_mode=True, credential=None,
                               prefilled_title=title, typed={"username": username, "notes": notes},
                               linked_device_ids=linked, all_devices=all_devices)
    else:
        cred.title, cred.username, cred.notes = title, username, notes
        page = render_template("credentials/form.html", create_mode=False, credential=cred, edit_state=state,
                               linked_device_ids=linked, all_devices=all_devices, default_title="")
        db.session.rollback()  # the typed values were only for showing, nothing is stored
    return page, status


@credentials_bp.route("/credentials/add", methods=["GET", "POST"])
@login_required
@editor_required
def add_credential():
    if request.method == "POST":
        title = request.form.get("title", "").strip()
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        notes = request.form.get("notes", "").strip()

        if not title:
            flash("Title is required.", "danger")
            return redirect(request.url)
        problems = features.problems("credential_validate", request.form, None)
        if problems:
            return _form_again(problems, None)

        cred = Credential(title=title, username=username, password=password, notes=notes)
        cred.devices = _posted_devices()

        db.session.add(cred)
        db.session.flush()  # gives the credential its id, so features can store what belongs to it
        features.emit("credential_saved", cred, request.form, created=True,
                      password_changed=True, old_password=None)
        db.session.commit()
        audit.record("credential.created", "credential", cred.id, cred.title)
        flash(f"Credential '{cred.title}' saved.", "success")
        return redirect(url_for("credentials.view_credential", id=cred.id))

    # Handle GET (prefill logic)
    device_id = request.args.get("device_id", type=int)
    default_title = ""
    linked_device_ids = []

    if device_id:
        device = db.session.get(Device, device_id)
        if device:
            default_title = f"{device.hostname} login"
            linked_device_ids = [device.id]
    all_devices = device_choices(linked_device_ids)

    return render_template(
        "credentials/form.html",
        create_mode=True,
        credential=None,
        prefilled_title=default_title,  # <- THIS LINE is the fix
        username="",
        password="",
        notes="",
        linked_device_ids=linked_device_ids,
        all_devices=all_devices
    )



@credentials_bp.route("/credentials/edit/<int:id>", methods=["GET", "POST"])
@login_required
@editor_required
def edit_credential(id):
    cred = Credential.query.get_or_404(id)

    if request.method == "POST":
        if edit_state.changed(request.form, _state(cred)):
            return _form_again([edit_state.message("credential")], cred, status=409)
        new_title = request.form.get("title", "").strip()
        if not new_title:
            flash("Title is required.", "danger")
            return redirect(request.url)
        problems = features.problems("credential_validate", request.form, cred)
        if problems:
            return _form_again(problems, cred)
        cred.title = new_title
        cred.username = request.form.get("username", "").strip()
        # The form says "leave blank to keep the current password", so only overwrite when filled in.
        new_password = request.form.get("password", "")
        old_password = None
        password_changed = False
        if new_password:
            old_password = cred.get_decrypted_password()
            password_changed = new_password != old_password
            cred.password = new_password
        cred.notes = request.form.get("notes", "").strip()

        cred.devices = _posted_devices()

        cred.revision = (cred.revision or 0) + 1
        features.emit("credential_saved", cred, request.form, created=False,
                      password_changed=password_changed,
                      old_password=old_password if password_changed else None)
        db.session.commit()
        audit.record("credential.updated", "credential", cred.id, cred.title,
                     detail="The password was changed." if password_changed else None)
        flash(f"Credential '{cred.title}' updated.", "success")
        return redirect(url_for("credentials.view_credential", id=cred.id))

    linked_device_ids = [d.id for d in cred.devices]
    all_devices = device_choices(linked_device_ids)

    return render_template(
        "credentials/form.html",
        credential=cred,
        edit_state=_state(cred),
        create_mode=False,
        all_devices=all_devices,
        linked_device_ids=linked_device_ids,
        default_title=""
    )


@credentials_bp.route("/credentials/delete/<int:id>", methods=["POST"])
@login_required
@admin_required
def delete_credential(id):
    cred = Credential.query.get_or_404(id)
    title = cred.title
    features.emit("credential_deleted", cred)
    db.session.delete(cred)
    db.session.commit()
    audit.record("credential.deleted", "credential", id, title)
    flash(f"Credential '{title}' deleted.", "success")
    return redirect(url_for("credentials.list_credentials"))