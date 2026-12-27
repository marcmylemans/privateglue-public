import secrets

from backend.extensions import db
from werkzeug.security import generate_password_hash, check_password_hash
from flask_login import UserMixin

_no_account_hash = None


def new_session_version():
    """A random version. SQLite gives a new account the id of a deleted newest one, so a
    version that counts 1, 2, 3 would let the old "keep me signed in" cookie of the deleted
    person open the new account."""
    return secrets.randbelow(2**31 - 1) + 1


class User(UserMixin, db.Model):
    id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(64), unique=True, nullable=False)
    password_hash = db.Column(db.String(128), nullable=False)
    role = db.Column(db.String(20), default="readonly")
    force_password_reset = db.Column(db.Boolean, default=False)
    # Replaced whenever the password or role changes. It is part of the login session id, so
    # every session opened before the change stops working (a stolen session cookie dies
    # when the password is changed).
    session_version = db.Column(db.Integer, default=new_session_version, nullable=False,
                                server_default="0")

    def get_id(self):
        return f"{self.id}.{self.session_version or 0}"

    def invalidate_sessions(self):
        previous = self.session_version or 0
        while (self.session_version or 0) == previous:
            self.session_version = new_session_version()

    def set_password(self, password):
        self.password_hash = generate_password_hash(password)
        self.invalidate_sessions()

    def check_password(self, password):
        return check_password_hash(self.password_hash, password)

    @staticmethod
    def check_no_password(password):
        """Do the work of a password check for a username that does not exist, so the answer
        takes as long as for one that does and the time gives no username away."""
        global _no_account_hash
        if _no_account_hash is None:
            _no_account_hash = generate_password_hash(secrets.token_hex(16))
        check_password_hash(_no_account_hash, password or "")
        return False

    def is_admin(self):
        return self.role == "admin"

    def is_editor(self):
        return self.role in ["admin", "editor"]
