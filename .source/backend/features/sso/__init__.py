"""Sign in with an OpenID Connect provider (Pocket ID, Authentik, Keycloak, Microsoft Entra
ID and others). Off until an administrator sets a provider up. Passwords keep working.

* ``models.py``: the tables (the provider, and who is linked to which user).
* ``oidc.py``: the protocol.
* ``service.py``: the logic, without pages.
* ``routes.py``: the pages.

Signing in ends in the same ``finish_sign_in`` as a password, so the two-factor step and the
forced password change work the same way.
"""
from backend.features import Feature

from . import service
from .models import SsoIdentity, SsoSetting  # noqa: F401  (registers the tables)
from .routes import bp


class Sso(Feature):
    key = "sso"
    name = "Single sign-on"
    order = 85
    blueprint = bp

    def user_deleted(self, user):
        if user is not None and user.id is not None:
            service.unlink(user.id)

    # --- for templates (feat.sso....) ------------------------------------------------------
    def button(self):
        """The provider's name when signing in through it is on, else None."""
        row = service.active()
        return row.name if row is not None else None

    def second_factor_done(self, user):
        return service.second_factor_done(user)

    def status(self, user):
        """What the profile and the user page show."""
        return {"name": self.button(), "linked": service.identity_of(user),
                "no_password": service.has_no_password(user)}


FEATURE = Sso()
