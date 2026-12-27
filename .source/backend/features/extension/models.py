"""Tables of the browser extension feature."""
from backend.extensions import db


class ExtensionSession(db.Model):
    """One signed-in browser extension. Only a hash of its token is kept, never the token."""
    __tablename__ = "extension_session"
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("user.id"), index=True, nullable=False)
    token_hash = db.Column(db.String(64), unique=True, index=True, nullable=False)
    # The user's session version at sign-in. A password, role or two-factor change raises
    # it, and the extension is signed out, like the user's browser sessions.
    session_version = db.Column(db.Integer, nullable=False, default=0)
    created_at = db.Column(db.DateTime, nullable=False)     # UTC, without time zone
    expires_at = db.Column(db.DateTime, nullable=False)
    last_used_at = db.Column(db.DateTime, nullable=False)
    last_used_ip = db.Column(db.String(45), nullable=True)


class ExtensionPin(db.Model):
    """A PIN set up in one browser, so the extension unlocks without the password.

    The browser keeps a random device secret (256 bits). The server keeps a SHA-256 hash of
    that secret and an HMAC of the PIN keyed with the secret. So the PIN is only ever checked
    here, with a limit on wrong tries, and even a copy of the database cannot be used to guess
    it without the secret that only the browser has."""
    __tablename__ = "extension_pin"
    id = db.Column(db.Integer, primary_key=True)
    public_id = db.Column(db.String(32), unique=True, index=True, nullable=False)
    user_id = db.Column(db.Integer, db.ForeignKey("user.id"), index=True, nullable=False)
    secret_hash = db.Column(db.String(64), nullable=False)
    pin_check = db.Column(db.String(64), nullable=False)
    failures = db.Column(db.Integer, nullable=False, default=0)
    session_version = db.Column(db.Integer, nullable=False, default=0)
    created_at = db.Column(db.DateTime, nullable=False)     # UTC, without time zone
    expires_at = db.Column(db.DateTime, nullable=False)
    last_used_at = db.Column(db.DateTime, nullable=True)
