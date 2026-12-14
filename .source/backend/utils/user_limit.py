"""An optional cap on the number of accounts, from PG_MAX_USERS.

Not set (the default): no limit, as before. Set to a whole number: an admin can't add a
user once that many accounts exist. Every account counts, read-only ones too.

Nothing is ever removed or locked because of the limit: when there are already more
accounts (a lower limit, or a restored backup), everyone keeps working and only adding
users is blocked until the count is under the limit again.
"""
import os

from backend.models.users import User


def max_users():
    """The limit as a number, or None for no limit. A value that isn't a whole number of
    at least 1 counts as no limit, so a typo never locks an install."""
    raw = (os.environ.get("PG_MAX_USERS") or "").strip()
    if not raw:
        return None
    try:
        value = int(raw)
    except ValueError:
        return None
    return value if value >= 1 else None


def status():
    """(accounts now, limit or None, whether another one may be added)."""
    limit = max_users()
    count = User.query.count()
    return count, limit, limit is None or count < limit


def full_message(count, limit):
    over = count - limit + 1
    msg = f"This PrivateGlue allows {limit} users and has {count}."
    if over > 1:
        msg += f" Remove {over} users before you add a new one."
    else:
        msg += " Remove a user before you add a new one."
    if _plan_page_on():
        msg += " Or choose a bigger plan under Administration > Plan."
    return msg


def _plan_page_on():
    """Whether this install has the Plan page (only when PG_ACCOUNT_API and
    PG_ACCOUNT_TOKEN are set; never on a normal self-hosted install)."""
    try:
        from backend.features.plan import client
    except ImportError:
        return False
    return client.enabled()
