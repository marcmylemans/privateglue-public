"""Tables of the MCP feature. All of them are this feature's own."""
from backend.extensions import db


class McpSetting(db.Model):
    """The two switches on the admin page. One row, id 1. No row means both off."""
    __tablename__ = "mcp_setting"
    id = db.Column(db.Integer, primary_key=True)
    enabled = db.Column(db.Boolean, nullable=False, default=False)
    secrets = db.Column(db.Boolean, nullable=False, default=False)
    changed_by = db.Column(db.String(80))
    changed_at = db.Column(db.DateTime)  # UTC, without time zone


class McpToken(db.Model):
    """A personal access token. Only a hash of the token is kept, never the token."""
    __tablename__ = "mcp_token"
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("user.id"), index=True, nullable=False)
    name = db.Column(db.String(80), nullable=False)
    # "pg_" and the first characters of the random part, so people can tell tokens apart.
    prefix = db.Column(db.String(16), nullable=False)
    token_hash = db.Column(db.String(64), unique=True, index=True, nullable=False)
    may_read_secrets = db.Column(db.Boolean, nullable=False, default=False)
    # The user's session version when the token was made. A password, role or two-factor
    # change raises it, and the token stops working, like the user's browser sessions.
    session_version = db.Column(db.Integer, nullable=False, default=0)
    created_at = db.Column(db.DateTime, nullable=False)      # UTC, without time zone
    expires_at = db.Column(db.DateTime, nullable=True)       # None: no end date
    last_used_at = db.Column(db.DateTime, nullable=True)
    last_used_ip = db.Column(db.String(45), nullable=True)


class McpSharedCredential(db.Model):
    """A credential someone marked "AI agents may read this"."""
    __tablename__ = "mcp_shared_credential"
    id = db.Column(db.Integer, primary_key=True)
    credential_id = db.Column(db.Integer, db.ForeignKey("credential.id"), unique=True, index=True,
                              nullable=False)
    shared_by = db.Column(db.String(80))
    shared_at = db.Column(db.DateTime)


class McpCall(db.Model):
    """The last calls, for the admin page. Never arguments, never results."""
    __tablename__ = "mcp_call"
    id = db.Column(db.Integer, primary_key=True)
    at = db.Column(db.DateTime, nullable=False, index=True)   # UTC, without time zone
    token_id = db.Column(db.Integer, nullable=True)
    token_name = db.Column(db.String(80))
    username = db.Column(db.String(80))
    tool = db.Column(db.String(64), nullable=False)
    target = db.Column(db.String(255))
    outcome = db.Column(db.String(16), nullable=False, default="ok")  # ok, error, refused
    ip = db.Column(db.String(45))
