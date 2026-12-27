"""Scheduled backups: one a day, the newest few kept, and an optional password on the file.

The settings are one row. ``periodic()`` runs about once a minute in every worker; the worker
that wins an atomic UPDATE makes the backup. Only files this feature made itself
(``automatic-<date>``) are ever cleaned up, and only after a new one is safely written.

A new install starts with the schedule on. An install that already has accounts keeps it off
until an administrator turns it on, so an update never starts filling a disk by itself.
"""
import os
import re
from datetime import datetime, timedelta

from cryptography.fernet import InvalidToken
from sqlalchemy import or_, update

from backend.extensions import db
from backend.features import Feature
from backend.utils import audit, backup, paths
from backend.utils.encryption import fernet

DEFAULT_KEEP, MAX_KEEP, DEFAULT_HOUR = 7, 90, 3
MIN_PASSWORD = 12
RETRY = timedelta(hours=1)
_AUTOMATIC = re.compile(r"automatic-\d{4}-\d\d-\d\d_\d\d-\d\d-\d\d\.(zip|pgbackup)")


class BackupSetting(db.Model):
    """One row (id 1). Times are server time, like the names of the backups."""
    __tablename__ = "backup_setting"
    id = db.Column(db.Integer, primary_key=True)
    enabled = db.Column(db.Boolean, nullable=False, default=False)
    hour = db.Column(db.Integer, nullable=False, default=DEFAULT_HOUR)
    keep = db.Column(db.Integer, nullable=False, default=DEFAULT_KEEP)
    _password = db.Column("password", db.LargeBinary, nullable=True)
    tried_at = db.Column(db.DateTime, nullable=True)   # also the claim between workers
    done_at = db.Column(db.DateTime, nullable=True)
    problem = db.Column(db.String(300), nullable=True)  # why the last one failed, else empty


def last_moment(now, hour):
    """The latest time a backup was due: today at that hour, or yesterday."""
    due = now.replace(hour=hour, minute=0, second=0, microsecond=0)
    return due if due <= now else due - timedelta(days=1)


class _Shown:
    """What the settings panel shows. The password itself never goes to a page."""

    def __init__(self, row):
        self.enabled, self.hour, self.keep = row.enabled, row.hour, row.keep
        self.done_at, self.problem, self.has_password = row.done_at, row.problem, bool(row._password)


class Backups(Feature):
    key = "backups"
    name = "Scheduled backups"
    order = 90
    max_keep = MAX_KEEP
    min_password = MIN_PASSWORD

    def settings(self):
        """The settings row, or one with the defaults that is not stored yet."""
        return db.session.get(BackupSetting, 1) or BackupSetting(
            id=1, enabled=False, hour=DEFAULT_HOUR, keep=DEFAULT_KEEP)

    def shown(self):
        return _Shown(self.settings())

    def ensure_settings(self):
        """At start-up, inside the init lock: decide once whether this install is a new one."""
        from backend.models.users import User
        if db.session.get(BackupSetting, 1) is None:
            db.session.add(BackupSetting(id=1, enabled=User.query.first() is None))
            db.session.commit()

    def password(self):
        """The password for backup files, or None. Raises when it is set but cannot be read:
        an unprotected file must never be made by accident."""
        stored = self.settings()._password
        try:
            return fernet.decrypt(stored).decode("utf-8") if stored else None
        except InvalidToken:
            raise backup.BackupError("The saved backup password can no longer be read. Set it again.") from None

    def save(self, enabled, hour, keep, password=None, remove_password=False):
        row = db.session.get(BackupSetting, 1)
        if row is None:
            row = BackupSetting(id=1)
            db.session.add(row)
        if enabled and not row.enabled:
            row.tried_at = row.done_at = None  # the first one comes within a minute or two
        row.enabled, row.hour, row.keep = enabled, hour, keep
        if remove_password:
            row._password = None
        elif password:
            row._password = fernet.encrypt(password.encode("utf-8"))
        db.session.commit()

    def periodic(self, app, now=None):
        row = db.session.get(BackupSetting, 1)
        if row is None or not row.enabled or app.config.get("DEMO_MODE"):
            return
        from backend.models.users import User
        if User.query.first() is None:
            return  # nothing to keep yet, and the setup screen would offer an empty backup
        now = now or datetime.now()
        due = last_moment(now, row.hour)
        if row.done_at and row.done_at >= due:
            return
        claimed = db.session.execute(
            update(BackupSetting).where(BackupSetting.id == 1, BackupSetting.enabled.is_(True))
            .where(or_(BackupSetting.tried_at.is_(None), BackupSetting.tried_at <= now - RETRY))
            .values(tried_at=now)).rowcount == 1
        db.session.commit()
        if claimed:
            self.run(now)

    def run(self, now):
        row = db.session.get(BackupSetting, 1)
        was_failing = bool(row.problem)
        name = None
        try:
            name = backup.create(f"automatic-{now:%Y-%m-%d_%H-%M-%S}", self.password())
            row.done_at, row.problem = now, None
        except Exception as exc:
            row.problem = str(exc) if isinstance(exc, backup.BackupError) else f"{type(exc).__name__}, see the server log"
            print(f"[backups] scheduled backup failed: {type(exc).__name__}: {exc}")
        problem, keep = row.problem, row.keep
        db.session.commit()
        if name:
            self.clean_up(keep)
            audit.record("backup.created", detail=f"{name} (scheduled)", username="PrivateGlue")
        elif not was_failing:  # say it once, not every hour
            audit.record("backup.failed", detail=problem, username="PrivateGlue")
        db.session.commit()

    @staticmethod
    def clean_up(keep):
        """Remove the oldest scheduled backups. Names sort by date. Never touches a backup
        someone made by hand, uploaded, or that a restore or an update left."""
        names = sorted((n for n in os.listdir(paths.BACKUP_DIR) if _AUTOMATIC.fullmatch(n)), reverse=True)
        for name in names[max(1, keep):]:
            try:
                os.remove(os.path.join(paths.BACKUP_DIR, name))
            except OSError as exc:
                print(f"[backups] could not remove {name}: {type(exc).__name__}")


FEATURE = Backups()
