"""The browser extension: fill a saved login on the page it belongs to.

The extension itself runs in the browser. Its files are in ``client/`` here, people download
them as a zip from their profile (``download.py``), and it talks to ``/api/extension`` on the
user's own PrivateGlue server:

* it signs in with the user's own username and password, plus the two-factor code when the
  user has that on, and gets a token that ends after 30 minutes without use or 12 hours at
  most. A password, role or two-factor change signs it out, like a browser session;
* it asks which saved logins belong to the open page (``matching.py``) and searches logins;
* it reads a password only to fill it on a page that is that login's saved address (checked
  here, not only in the extension) or when the user presses Copy. Both are in the activity
  log.

Off unless the server sets ``BROWSER_EXTENSION=on``. Never in demo mode. The same rights as
the credential pages: every role that may open a credential may use it.

* ``models.py``: the sign-ins (only a hash of each token).
* ``service.py``: the switch, sign-ins and tokens.
* ``matching.py``: page address against saved addresses, look-alike detection.
* ``routes.py``: the /api/extension routes.
"""
from backend.extensions import csrf
from backend.features import Feature

from . import download, service
from .models import ExtensionSession  # noqa: F401  (registers the table)
from .routes import api_bp, strip_cookies


class BrowserExtension(Feature):
    key = "extension"
    name = "Browser extension"
    order = 96
    blueprint = download.bp

    def on(self):
        """For templates: is the extension switched on for this server?"""
        return service.is_enabled()

    def init_app(self, app):
        if api_bp.name not in app.blueprints:
            app.register_blueprint(api_bp)
        # Only the bearer token counts here, never the session cookie: no CSRF token needed.
        csrf.exempt(api_bp)
        if not getattr(app.wsgi_app, "pg_extension_wrapped", False):
            app.wsgi_app = strip_cookies(app.wsgi_app)

    def user_deleted(self, user):
        if user is not None and user.id is not None:
            service.remove_for_user(user.id)


FEATURE = BrowserExtension()
