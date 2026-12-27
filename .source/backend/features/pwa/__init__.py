"""Install PrivateGlue as an app (a progressive web app).

The browser gets a manifest (name, icons, how to open) and a very small service worker.
Both are public: a browser asks for them before anyone signs in, and they say nothing the
sign-in page does not already say.

The service worker stores nothing. Its one job is to show a plain "cannot reach the
server" page when a page cannot be loaded. Never add caching here: these pages hold
passwords and inventory, and a copy on a phone is one more place to leak from.
"""
from flask import Blueprint, current_app, jsonify, make_response, render_template, request, url_for

from backend.features import Feature

bp = Blueprint("pwa", __name__)

# The page background of the light and dark theme (css/custom.css).
LIGHT, DARK = "#f6f7fb", "#0f1116"


def _app_name():
    return current_app.config.get("APP_NAME") or "PrivateGlue"


def _icon(filename, size, purpose="any"):
    return {"src": url_for("static", filename=f"img/pwa/{filename}"),
            "sizes": f"{size}x{size}", "type": "image/png", "purpose": purpose}


@bp.route("/manifest.webmanifest")
def manifest():
    start = url_for("index")
    response = jsonify({
        "id": start,
        "name": _app_name(),
        "short_name": _app_name(),
        "description": "Devices, notes and credentials for your network.",
        "start_url": start,
        "scope": request.script_root + "/",
        "display": "standalone",
        "background_color": LIGHT,
        "theme_color": LIGHT,
        "icons": [
            _icon("icon-192.png", 192),
            _icon("icon-512.png", 512),
            _icon("icon-maskable-512.png", 512, "maskable"),
        ],
    })
    response.mimetype = "application/manifest+json"
    response.headers["Cache-Control"] = "no-cache"
    return response


@bp.route("/sw.js")
def service_worker():
    # Served from the top of the site, so that it covers every page.
    offline = render_template("features/pwa/offline.html", app_name=_app_name(),
                              light=LIGHT, dark=DARK)
    response = make_response(render_template("features/pwa/sw.js", offline_page=offline))
    response.mimetype = "text/javascript"
    response.headers["Cache-Control"] = "no-cache"
    return response


class InstallableApp(Feature):
    key = "pwa"
    name = "Installable app"
    order = 90
    blueprint = bp


FEATURE = InstallableApp()
