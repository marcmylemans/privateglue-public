"""The logic of single sign-on, without pages. Nothing here commits unless it says so."""
import secrets
from datetime import datetime, timezone

from flask import current_app, session
from sqlalchemy import func

from backend.extensions import db
from backend.models.users import User
from backend.utils import audit, hosted_defaults, user_limit
from backend.utils.encryption import fernet

from .models import SsoIdentity, SsoSetting
from .oidc import SsoError

ROLES_FOR_NEW_USERS = ("readonly", "editor")  # never admin
DEMO_USERNAME = "demo"
# Set in the session after a sign-in whose second step was left to the provider.
SECOND_FACTOR_KEY = "sso_second_factor"


def setting():
    return db.session.get(SsoSetting, 1)


def active():
    """The setting when signing in through the provider is on, else None. Never in demo mode."""
    if current_app.config.get("DEMO_MODE"):
        return None
    row = setting()
    if row is None or not (row.enabled and row.issuer and row.client_id and row.client_secret):
        return None
    return row


def client_secret(row):
    return fernet.decrypt(row.client_secret).decode("utf-8")


def encrypt(secret):
    return fernet.encrypt(secret.encode("utf-8"))


def identity_of(user):
    return db.session.get(SsoIdentity, user.id)


def has_no_password(user):
    row = identity_of(user)
    return row is not None and row.unknown_password_hash == user.password_hash


def is_last_local_admin(user):
    """Is this the only administrator who can sign in with a password? Without one, a
    provider that is down or gone locks everyone out of the administration."""
    if user.role != "admin" or has_no_password(user):
        return False
    return not any(not has_no_password(other) for other in
                   User.query.filter(User.role == "admin", User.id != user.id))


def trusts_second_factor():
    """Is the provider's sign-in enough for people who have two-factor sign-in? Never on a
    server that requires two-factor sign-in (hosted: PG_TWO_FACTOR_MIN)."""
    row = active()
    return bool(row and row.trust_second_factor and hosted_defaults.two_factor_floor() is None)


def second_factor_done(user):
    """Did this session sign ``user`` in through a provider that is trusted for it?"""
    return session.get(SECOND_FACTOR_KEY) == user.get_id() and trusts_second_factor()


def link(user, issuer, subject, unknown_password_hash=None):
    """Tie the provider's account to ``user``, in place of an earlier one."""
    taken = SsoIdentity.query.filter_by(issuer=issuer, subject=subject).first()
    if taken is not None and taken.user_id != user.id:
        raise SsoError("That account is already linked to another PrivateGlue user.")
    row = identity_of(user)
    if row is None:
        row = SsoIdentity(user_id=user.id)
        db.session.add(row)
    row.issuer, row.subject = issuer, subject
    row.linked_at = datetime.now(timezone.utc).replace(tzinfo=None)
    row.unknown_password_hash = unknown_password_hash
    return row


def unlink(user_id):
    SsoIdentity.query.filter_by(user_id=user_id).delete()


def linked_user(issuer, subject):
    row = SsoIdentity.query.filter_by(issuer=issuer, subject=subject).first()
    return db.session.get(User, row.user_id) if row is not None else None


def create_user(row, username, issuer, subject):
    """A new account for someone the provider vouches for, when the administrator allows
    that. Commits."""
    if not username or username.lower() == DEMO_USERNAME:
        raise SsoError("The provider gave no usable user name. Ask an administrator to make "
                       "your account, then link it on your profile.")
    if User.query.filter(func.lower(User.username) == username.lower()).first() is not None:
        # Never taken over by name: its owner signs in with the password and links it.
        raise SsoError(f"There is already a PrivateGlue user '{username}'. If that is you, sign "
                       "in with your password and link the account on your profile.")
    if not user_limit.status()[2]:
        raise SsoError("This PrivateGlue has no room for another user. Ask an administrator.")
    role = row.new_user_role if row.new_user_role in ROLES_FOR_NEW_USERS else "readonly"
    user = User(username=username, role=role)
    user.set_password(secrets.token_urlsafe(48))
    db.session.add(user)
    db.session.flush()
    link(user, issuer, subject, unknown_password_hash=user.password_hash)
    db.session.commit()
    audit.record("user.created", "user", user.id, user.username, username=user.username,
                 detail=f"Made by signing in with {row.name}. Role {role}.")
    return user
