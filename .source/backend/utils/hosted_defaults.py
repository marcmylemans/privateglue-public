"""Defaults that a managed install can get from its environment, so the first admin starts
with a safe and working setup instead of an empty one.

Every setting here is off unless its variable is set, so a normal install behaves exactly as
before.

* ``PG_BASE_URL``: the address of this PrivateGlue (for example
  ``https://acme.eu.privateglue.app``). Filled in under Notifications when it is still empty,
  so links in messages work from the first day.
* ``PG_TWO_FACTOR_MIN``: ``admins`` or ``everyone``. The two-factor policy never goes below
  this. An admin can still make it stricter.
* ``PG_MAIL_RELAY`` (``host:port``), ``PG_MAIL_RELAY_USER``, ``PG_MAIL_RELAY_PASSWORD``,
  ``PG_MAIL_FROM`` and ``PG_ADMIN_EMAIL``: the email channel is set up through a local mail
  relay and sends to the admin, with the security alerts on. Only while the channel has no
  server yet: after that it is never touched again, so the admin can change or turn it off.
  The relay may be internal even when ``NOTIFICATION_TARGETS=public``: it is the one
  address the operator chose, not one an admin typed in.
"""
import os

TWO_FACTOR_LEVELS = ("nobody", "admins", "everyone")


def _env(name):
    return (os.environ.get(name) or "").strip()


def base_url():
    return _env("PG_BASE_URL").rstrip("/") or None


def two_factor_floor():
    """The lowest two-factor policy allowed here: "admins", "everyone" or None (no floor)."""
    value = _env("PG_TWO_FACTOR_MIN").lower()
    return value if value in ("admins", "everyone") else None


def stricter(a, b):
    """The stricter of two two-factor policies."""
    rank = {v: i for i, v in enumerate(TWO_FACTOR_LEVELS)}
    return max((a or "nobody", b or "nobody"), key=lambda v: rank.get(v, 0))


def mail_relay():
    """(host, port) of the local mail relay, or None."""
    raw = _env("PG_MAIL_RELAY")
    if not raw:
        return None
    host, _, port = raw.rpartition(":")
    try:
        port = int(port)
    except ValueError:
        return None
    if not host or not 1 <= port <= 65535:
        return None
    return host, port


def is_mail_relay(host, port):
    relay = mail_relay()
    if relay is None:
        return False
    try:
        return (str(host or "").strip().lower(), int(port)) == (relay[0].lower(), relay[1])
    except (TypeError, ValueError):
        return False


def apply():
    """Fill in the defaults that are still empty. Called once at start, inside the init lock.
    Commits when it changed something."""
    from backend.extensions import db
    from backend import features

    changed = False
    url = base_url()
    floor = two_factor_floor()
    relay = mail_relay()
    if not (url or floor or relay):
        return False

    if features.get("notifications") is not None:
        from backend.features.notifications import engine
        s = engine.settings_row()
        if url and not (s.base_url or "").strip():
            s.base_url = url
            changed = True
        if relay and _seed_email_channel(engine, s):
            changed = True

    if floor and features.get("two_factor") is not None:
        from backend.features.two_factor import service
        stored = service.stored_policy()
        if stricter(stored, floor) != stored:
            service.set_policy(floor)
            changed = True

    if changed:
        db.session.commit()
    return changed


def _seed_email_channel(engine, settings_row):
    relay = mail_relay()
    sender = _env("PG_MAIL_FROM")
    admin_email = _env("PG_ADMIN_EMAIL")
    if relay is None or not sender or not admin_email:
        return False
    ch = engine.channel_row("email")
    if (ch.settings or {}).get("host"):
        return False  # set up before: leave it alone
    ch.settings = {
        "host": relay[0],
        "port": str(relay[1]),
        # The relay listens only on this install's own private network; the relay encrypts
        # the hop to the mail provider.
        "security": "none",
        "username": _env("PG_MAIL_RELAY_USER"),
        "from_address": sender,
        "recipients": admin_email,
    }
    password = _env("PG_MAIL_RELAY_PASSWORD")
    ch.secrets = {"password": password} if password else {}
    ch.enabled = True
    # The security alerts are what a hosted admin most needs to hear about.
    for column, _label, _desc in engine.SECURITY_KINDS.values():
        setattr(settings_row, column, True)
    return True
