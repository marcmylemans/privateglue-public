"""Access for AI agents: an MCP server (Model Context Protocol) at /mcp.

An AI tool that speaks MCP connects with a personal access token and can look things up:
devices, notes, dates to watch and which credentials exist. Everything is off until an
administrator turns it on, and it only reads.

Secrets are a second, separate step. An agent can read the password, the current one-time
code or an extra field of a credential only when all of these hold:

* an administrator turned on "Let AI agents connect" and "Allow agents to read secrets";
* the server is not set to ``MCP_SECRETS=never`` (nor ``MCP=never``, nor demo mode);
* the token was made with "may read secrets";
* someone ticked "AI agents may read this" on that credential.

The stored one-time code secret and previous passwords are never returned.

* ``models.py``: the tables (switches, tokens, sharing marks, the call log).
* ``service.py``: switches, tokens, marks, without pages.
* ``protocol.py``: JSON-RPC and the MCP rules for both protocol eras.
* ``tools.py``: the tools and what they return.
* ``routes.py``: /mcp, the profile and admin pages.
"""
from flask import has_request_context, request

from backend.extensions import csrf
from backend.features import Feature
from backend.utils import audit

from . import service
from .models import McpCall, McpSetting, McpSharedCredential, McpToken  # noqa: F401  (registers the tables)
from .routes import api_bp, bp, strip_cookies

FORM_PRESENT = "mcp_present"
FORM_SHARE = "mcp_share"


class AgentAccess(Feature):
    key = "mcp"
    name = "Access for AI agents"
    order = 95
    # The list icon belongs next to the one-time code icon, before the row of tags.
    slot_order = {"credential_list_title_extra": 21}
    blueprint = bp

    def init_app(self, app):
        if api_bp.name not in app.blueprints:
            app.register_blueprint(api_bp)
        # /mcp never uses the session cookie (only the bearer token counts), so a forged
        # cross-site form cannot act with someone's session there: no CSRF token needed.
        csrf.exempt(api_bp)
        if not getattr(app.wsgi_app, "pg_mcp_wrapped", False):
            app.wsgi_app = strip_cookies(app.wsgi_app)

    # --- for templates (feat.mcp....) -------------------------------------------------------
    def state(self):
        return service.state()

    def tokens_for(self, user):
        return service.tokens_of(user.id) if user is not None and getattr(user, "id", None) else []

    def token_status(self, row, user):
        return service.token_status(row, user)

    def max_tokens(self):
        return service.MAX_TOKENS_PER_USER

    def is_marked(self, credential):
        return credential is not None and service.is_marked(getattr(credential, "id", None))

    def shared(self, credential):
        """Marked and actually readable by agents: only then does a page say "shared"."""
        return self.is_marked(credential) and service.secrets_allowed()

    def form_checked(self, credential):
        if has_request_context() and request.method == "POST" and FORM_PRESENT in request.form:
            return request.form.get(FORM_SHARE) == "1"
        return self.is_marked(credential)

    # --- hooks -------------------------------------------------------------------------------
    def credential_saved(self, credential, form, created, password_changed, old_password):
        if FORM_PRESENT not in form or not service.secrets_allowed():
            return  # no tick box on that form, or it was shown disabled: leave the mark alone
        by = _current_username()
        change = service.set_mark(credential.id, form.get(FORM_SHARE) == "1", by=by)
        if change and has_request_context():
            request.environ.setdefault("privateglue.mcp.changes", {})[str(credential.id)] = change

    def credential_deleted(self, credential):
        service.remove_mark(credential.id)

    def user_deleted(self, user):
        if user is not None and user.id is not None:
            service.remove_tokens_of(user.id)

    def audit_record(self, event):
        # The mark is saved inside the credential's transaction; it is reported once the
        # route has said "credential.created" or "credential.updated", after the commit.
        if event.get("action") not in ("credential.created", "credential.updated") or not has_request_context():
            return
        change = request.environ.get("privateglue.mcp.changes", {}).pop(event.get("target_id"), None)
        if change == "shared":
            audit.record("credential.shared_with_agents", "credential", event["target_id"], event.get("label"),
                         detail="AI agents may now read its secrets.")
        elif change == "unshared":
            audit.record("credential.unshared_with_agents", "credential", event["target_id"], event.get("label"),
                         detail="AI agents may no longer read its secrets.")


def _current_username():
    try:
        from flask_login import current_user
        return current_user.username if current_user.is_authenticated else ""
    except Exception:
        return ""


FEATURE = AgentAccess()
