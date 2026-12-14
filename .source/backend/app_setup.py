"""What the real app and the tests both need to show pages: the blueprints, the template
filters, the values every template gets, the error pages and the dashboard and search.

``backend/app.py`` builds the real app on top of this. Tests build a throw-away app with
the same function, so a test can open any page the way a browser would.
"""
import os
import re
from datetime import datetime

from flask import render_template, request
from flask_login import login_required
from markupsafe import Markup, escape

from backend import features
from backend.extensions import csrf, db
from backend.models.credentials import Credential
from backend.models.devices import Device
from backend.utils import paging, paths


DEVICE_TYPE_ICONS = {
    "desktop": "pc-display", "laptop": "laptop", "server": "hdd-rack", "switch": "diagram-3",
    "router": "router", "accesspoint": "wifi", "printer": "printer", "firewall": "shield-lock",
    "nas": "device-hdd", "iot": "cpu", "vm": "boxes", "phone": "phone", "tablet": "tablet",
    "camera": "camera-video",
}


def register_blueprints(app):
    from backend.routes.admin import admin_bp
    from backend.routes.auth import auth_bp
    from backend.routes.credentials import credentials_bp
    from backend.routes.devices import api_discovered_devices, devices_bp
    from backend.routes.integrations import integrations_bp
    from backend.routes.network import network_bp
    from backend.routes.notes import notes_bp

    app.register_blueprint(devices_bp)
    app.register_blueprint(notes_bp)
    app.register_blueprint(auth_bp)
    app.register_blueprint(credentials_bp)
    app.register_blueprint(admin_bp)
    app.register_blueprint(network_bp, url_prefix="/network")
    app.register_blueprint(integrations_bp)
    csrf.exempt(api_discovered_devices)
    features.init_app(app)


def device_icon_name(device_type):
    """The Bootstrap icon name for a device type ("hdd-rack"), "box" when unknown."""
    return DEVICE_TYPE_ICONS.get((device_type or "").lower().replace(" ", ""), "box")


def register_template_helpers(app):
    @app.context_processor
    def inject_globals():
        from flask import current_app
        from flask_login import current_user
        role = getattr(current_user, "role", None)
        return {
            "DEMO_MODE": current_app.config.get("DEMO_MODE", False),
            "APP_NAME": current_app.config.get("APP_NAME", "PrivateGlue"),
            "APP_VERSION": paths.read_version(),
            "user_role": role,
            "can_edit": role in ("admin", "editor"),
            "is_admin": role == "admin",
        }

    @app.template_filter("device_icon")
    def device_icon_filter(device_type):
        return device_icon_name(device_type)


    @app.template_filter("type_label")
    def type_label_filter(device_type):
        labels = {"accesspoint": "Access point", "iot": "IoT", "vm": "VM", "nas": "NAS"}
        if not device_type:
            return ""
        return labels.get(device_type.lower().replace(" ", ""), device_type)


    @app.template_filter("note_title")
    def note_title_filter(filename):
        return (filename or "").removesuffix(".md")


    @app.template_filter("timeago")
    def timeago_filter(ts):
        if not ts:
            return ""
        delta = datetime.now() - datetime.fromtimestamp(ts)
        secs = int(delta.total_seconds())
        if secs < 60:
            return "just now"
        for unit, size in (("year", 31536000), ("month", 2592000), ("week", 604800), ("day", 86400), ("hour", 3600), ("minute", 60)):
            if secs >= size:
                n = secs // size
                return f"{n} {unit}{'s' if n != 1 else ''} ago"
        return "just now"


    @app.template_filter("thousands")
    def thousands_filter(value):
        """15162 -> "15,162", so counts on big installs read at a glance. Anything that is
        not a whole number is shown as it is."""
        try:
            return f"{int(value):,}"
        except (TypeError, ValueError):
            return value

    @app.template_filter("highlight")
    def highlight_filter(text, query):
        """Escape text and wrap case-insensitive matches of query in <mark>."""
        text = "" if text is None else str(text)
        if not query:
            return escape(text)
        parts = re.split(f"({re.escape(query)})", text, flags=re.IGNORECASE)
        out = []
        for i, part in enumerate(parts):
            out.append(Markup("<mark>") + escape(part) + Markup("</mark>") if i % 2 else escape(part))
        return Markup("").join(out)

    @app.errorhandler(404)
    def not_found_error(error):
        return render_template("errors/404.html"), 404

    @app.errorhandler(403)
    def forbidden_error(error):
        return render_template("errors/403.html"), 403

    @app.errorhandler(500)
    def server_error(error):
        return render_template("errors/500.html"), 500


def _note_snippet(text, query=None, width=140):
    """Plain-text snippet of a markdown note, centred on the first match when a query is given."""
    flat = re.sub(r"^\s*([-+*]|\d+\.)\s+", " ", text, flags=re.M)
    flat = re.sub(r"-{3,}|[#>*`_|]+", " ", flat)
    flat = re.sub(r"\s+", " ", flat).strip()
    if query:
        idx = flat.lower().find(query.lower())
        if idx > width // 2:
            start = idx - width // 2
            snippet = flat[start:start + width]
            return "…" + snippet + ("…" if start + width < len(flat) else "")
    return flat[:width] + ("…" if len(flat) > width else "")


def _load_notes_with_meta():
    """Every note with its text, in every folder, for the search page."""
    from backend.routes import notes as notes_routes
    notes = []
    for e in notes_routes.note_entries():
        notes.append({
            "id": e.id,
            "filename": e.filename,
            "folder": e.folder,
            "content": notes_routes._note_text(e.path),
            "tags": e.tags,
            "device_ids": e.device_ids,
            "mtime": e.mtime,
        })
    return notes


#: How many results of each kind the search page shows. The rest is one click away in the
#: paged device and credential lists; a broad term no longer builds a page of thousands.
SEARCH_LIMIT = 25
#: How many recent devices, credentials and notes the dashboard lists.
DASHBOARD_RECENT = 5


def register_core_routes(app):
    @app.route("/")
    @login_required
    def index():
        # Counts come from the database and the notes index: at MSP size (15,000 devices,
        # 2,000 notes) loading every device and reading every note took most of a second.
        from backend.routes import notes as notes_routes
        device_count = Device.query.count()
        credential_count = Credential.query.count()
        location_count = (db.session.query(db.func.count(db.distinct(Device.location)))
                          .filter(Device.location.isnot(None), Device.location != "").scalar() or 0)
        by_type = {}
        for device_type, count in (db.session.query(Device.device_type, db.func.count(Device.id))
                                   .group_by(Device.device_type)):
            key = device_type or "Other"
            by_type[key] = by_type.get(key, 0) + count
        type_breakdown = sorted(by_type.items(), key=lambda kv: (-kv[1], kv[0]))

        notes = notes_routes.note_entries()   # names, dates and links, from the index
        newest = sorted(notes, key=lambda n: n.mtime, reverse=True)[:DASHBOARD_RECENT]
        linked_ids = {i for n in newest for i in n.device_ids}
        devices_by_id = ({d.id: d for d in Device.query.filter(Device.id.in_(linked_ids))}
                         if linked_ids else {})
        recent_notes = [{
            "id": n.id,
            "filename": n.filename,
            "folder": n.folder,
            "mtime": n.mtime,
            "devices": [devices_by_id[i] for i in n.device_ids if i in devices_by_id],
        } for n in newest]

        recent_devices = Device.query.order_by(Device.id.desc()).limit(DASHBOARD_RECENT).all()
        recent_credentials = Credential.query.order_by(Credential.id.desc()).limit(DASHBOARD_RECENT).all()

        return render_template(
            "dashboard.html",
            device_count=device_count,
            note_count=len(notes),
            credential_count=credential_count,
            location_count=location_count,
            type_breakdown=type_breakdown,
            recent_devices=recent_devices,
            recent_credentials=recent_credentials,
            recent_notes=recent_notes,
        )

    @app.route("/search")
    @login_required
    def search():
        query = request.args.get("q", "").strip()
        device_results, note_results, credential_results = [], [], []
        device_total = note_total = credential_total = 0

        if query:
            like = f"%{query}%"
            device_query = Device.query.filter(
                db.or_(
                    Device.hostname.ilike(like),
                    Device.ip_address.ilike(like),
                    Device.mac_address.ilike(like),
                    Device.device_type.ilike(like),
                    Device.operating_system.ilike(like),
                    Device.location.ilike(like),
                    Device.serial_number.ilike(like),
                )
            )
            device_total = device_query.count()
            device_results = device_query.order_by(Device.hostname).limit(SEARCH_LIMIT).all()

            credential_query = Credential.query.filter(
                db.or_(Credential.title.ilike(like), Credential.username.ilike(like), Credential.address.ilike(like))
            )
            credential_total = credential_query.count()
            credential_results = credential_query.order_by(Credential.title).limit(SEARCH_LIMIT).all()

            # Notes are files: each one is still read to match its text, but only the ones
            # shown get a snippet, and the page holds at most SEARCH_LIMIT of them.
            q = query.lower()
            hits = []
            for n in _load_notes_with_meta():
                title_hit = q in n["filename"].lower()
                tag_hit = any(q in t.lower() for t in n["tags"])
                body_hit = q in n["content"].lower()
                if title_hit or tag_hit or body_hit:
                    rank = 0 if title_hit else (1 if tag_hit else 2)
                    hits.append((rank, n["filename"].lower(), n["folder"].lower(), n, body_hit))
            hits.sort(key=lambda h: h[:3])
            note_total = len(hits)
            note_results = [{
                "id": n["id"],
                "folder": n["folder"],
                "filename": n["filename"],
                "tags": n["tags"],
                "snippet": _note_snippet(n["content"], query if body_hit else None),
                "rank": rank,
            } for rank, _name, _folder, n, body_hit in hits[:SEARCH_LIMIT]]

        return render_template(
            "search.html",
            query=query,
            devices=device_results,
            notes=note_results,
            credentials=credential_results,
            device_total=device_total,
            note_total=note_total,
            credential_total=credential_total,
            total=device_total + note_total + credential_total,
        )


def setup(app):
    """Everything above, in the order it has to happen."""
    register_blueprints(app)
    register_template_helpers(app)
    paging.init_app(app)
    register_core_routes(app)
