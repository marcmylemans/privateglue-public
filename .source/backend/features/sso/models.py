"""Tables of single sign-on. Created by themselves at start-up."""
from backend.extensions import db


class SsoSetting(db.Model):
    """One row: the sign-in provider an administrator set up. No row means off."""
    __tablename__ = "sso_setting"

    id = db.Column(db.Integer, primary_key=True)
    enabled = db.Column(db.Boolean, nullable=False, default=False)
    name = db.Column(db.String(60), nullable=False, default="")          # on the button
    issuer = db.Column(db.String(300), nullable=False, default="")
    client_id = db.Column(db.String(300), nullable=False, default="")
    client_secret = db.Column(db.LargeBinary)                            # Fernet token
    allow_new_users = db.Column(db.Boolean, nullable=False, default=False)
    new_user_role = db.Column(db.String(20), nullable=False, default="readonly")
    trust_second_factor = db.Column(db.Boolean, nullable=False, default=False)


class SsoIdentity(db.Model):
    """Which account of the provider belongs to which PrivateGlue user. The pair
    (issuer, subject) is what the provider guarantees to be one person; an email address
    or user name is never used to match."""
    __tablename__ = "sso_identity"
    __table_args__ = (db.UniqueConstraint("issuer", "subject", name="uq_sso_identity"),)

    user_id = db.Column(db.Integer, db.ForeignKey("user.id"), primary_key=True)
    issuer = db.Column(db.String(300), nullable=False)
    subject = db.Column(db.String(255), nullable=False)
    linked_at = db.Column(db.DateTime, nullable=False)
    # For an account that signing in created: the hash of the random password it got. As long
    # as the user still has that hash, nobody knows a password for this account.
    unknown_password_hash = db.Column(db.String(256))
