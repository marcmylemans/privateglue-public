"""The download of the extension itself: a zip of ``client/``, for "Load unpacked" in Chrome
or Edge. It comes from your own server, so it always matches the server's version."""
import io
import os
import zipfile

from flask import Blueprint, abort, send_file
from flask_login import login_required

from backend.utils.rbac import readonly_required

from . import service

CLIENT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "client")
FOLDER = "privateglue-extension"

bp = Blueprint("extension", __name__)


def build_zip():
    data = io.BytesIO()
    with zipfile.ZipFile(data, "w", zipfile.ZIP_DEFLATED) as archive:
        for base, _dirs, files in sorted(os.walk(CLIENT)):
            for name in sorted(files):
                path = os.path.join(base, name)
                archive.write(path, f"{FOLDER}/{os.path.relpath(path, CLIENT)}".replace(os.sep, "/"))
    data.seek(0)
    return data


@bp.route("/profile/browser-extension.zip")
@login_required
@readonly_required
def download():
    if not service.is_enabled():
        abort(404)
    return send_file(build_zip(), mimetype="application/zip", as_attachment=True,
                     download_name=f"{FOLDER}.zip")
