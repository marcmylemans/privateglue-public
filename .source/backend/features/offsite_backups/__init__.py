"""Off-site copies of backups, in the user's own S3-compatible storage.

Only protected backups (.pgbackup, see backend/utils/backup_crypto.py) are ever sent: a plain
backup holds the key to every stored password. ``periodic()`` sends the newest one that has
not been copied yet, so a scheduled backup and one made by hand follow within a minute or so.
Old copies are removed only for scheduled backups, the same rule as on the server.
"""
import os
import re
import shutil
import tempfile
from datetime import datetime, timedelta
from urllib.parse import urlsplit

from cryptography.fernet import InvalidToken
from sqlalchemy import or_, update

from backend import features
from backend.extensions import db
from backend.features import Feature
from backend.utils import audit, backup, backup_crypto, paths
from backend.utils.encryption import fernet

from .routes import bp
from .s3 import Bucket, S3Error

DEFAULT_KEEP, MAX_KEEP = 7, 90
RETRY = timedelta(hours=1)
# The backups PrivateGlue makes itself, protected ones only. The name carries the moment.
_OURS = re.compile(r"(automatic|backup)-(\d{4}-\d\d-\d\d_\d\d-\d\d-\d\d)\.pgbackup")
NEEDS_PASSWORD = "Set a backup password first. Copies are only sent with one."
_BUCKET = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{1,61}[A-Za-z0-9]")


class OffsiteSetting(db.Model):
    """One row (id 1). The two keys are encrypted like every other stored secret."""
    __tablename__ = "offsite_backup_setting"
    id = db.Column(db.Integer, primary_key=True)
    enabled = db.Column(db.Boolean, nullable=False, default=False)
    endpoint = db.Column(db.String(300), nullable=False, default="")
    region = db.Column(db.String(60), nullable=False, default="")
    bucket = db.Column(db.String(63), nullable=False, default="")
    folder = db.Column(db.String(200), nullable=False, default="privateglue")
    keep = db.Column(db.Integer, nullable=False, default=DEFAULT_KEEP)
    access_key = db.Column(db.LargeBinary, nullable=True)
    secret_key = db.Column(db.LargeBinary, nullable=True)
    sent = db.Column(db.String(80), nullable=True)        # the newest file copied
    sent_at = db.Column(db.DateTime, nullable=True)
    tried = db.Column(db.String(80), nullable=True)       # with tried_at: the claim between workers
    tried_at = db.Column(db.DateTime, nullable=True)
    problem = db.Column(db.String(300), nullable=True)    # why the last copy failed, else empty


def _decrypted(token):
    try:
        return fernet.decrypt(token).decode("utf-8") if token else ""
    except InvalidToken:
        return ""


def clean(values):
    """Check what was typed. Returns (settings, None) or (None, what is wrong)."""
    endpoint = (values.get("endpoint") or "").strip().rstrip("/")
    if endpoint and "://" not in endpoint:
        endpoint = "https://" + endpoint
    bucket = (values.get("bucket") or "").strip()
    parts = urlsplit(endpoint)
    if parts.path == "/" + bucket:  # some providers show the address with the bucket on it
        endpoint, parts = endpoint[:-len(parts.path)], parts._replace(path="")
    if (parts.scheme not in ("http", "https") or not parts.hostname or parts.username
            or parts.path or parts.query or parts.fragment or len(endpoint) > 300):
        return None, "Enter the storage address, such as https://s3.eu-central-003.backblazeb2.com."
    if not _BUCKET.fullmatch(bucket):
        return None, "Enter the name of the bucket."
    region = (values.get("region") or "").strip()
    if region and not re.fullmatch(r"[A-Za-z0-9-]{1,60}", region):
        return None, "A region is letters, digits and dashes, or empty."
    folder = (values.get("folder") or "").strip().strip("/")
    if len(folder) > 200 or (folder and not re.fullmatch(r"[A-Za-z0-9._ /-]+", folder)) \
            or any(p in (".", "..", "") for p in folder.split("/") if folder):
        return None, "A folder name is letters, digits, spaces, dots, dashes and slashes."
    try:
        keep = int(values.get("keep") or "")
    except ValueError:
        keep = 0
    if not 1 <= keep <= MAX_KEEP:
        return None, f"Keep between 1 and {MAX_KEEP} copies."
    return {"endpoint": endpoint, "region": region, "bucket": bucket, "folder": folder, "keep": keep}, None


def _key(folder, name):
    return f"{folder}/{name}" if folder else name


class _Shown:
    """What the settings panel shows. The secret key never goes to a page."""

    def __init__(self, row):
        self.enabled, self.endpoint, self.region = row.enabled, row.endpoint, row.region
        self.bucket, self.folder, self.keep = row.bucket, row.folder, row.keep
        self.sent, self.sent_at, self.problem = row.sent, row.sent_at, row.problem
        self.access_key = _decrypted(row.access_key)
        self.has_secret = bool(row.secret_key)
        self.ready = bool(row.endpoint and row.bucket and row.access_key and row.secret_key)


class OffsiteBackups(Feature):
    key = "offsite_backups"
    name = "Off-site backup copies"
    order = 91  # after the scheduled backup, so a new one is copied in the same minute
    blueprint = bp
    max_keep = MAX_KEEP

    def settings(self):
        return db.session.get(OffsiteSetting, 1) or OffsiteSetting(
            id=1, enabled=False, endpoint="", region="", bucket="", folder="privateglue",
            keep=DEFAULT_KEEP)

    def shown(self):
        return _Shown(self.settings())

    def has_password(self):
        return features.get("backups").shown().has_password

    def keys(self):
        row = self.settings()
        return _decrypted(row.access_key), _decrypted(row.secret_key)

    def bucket(self, settings=None, access_key=None, secret_key=None):
        row = self.settings()
        settings = settings or {"endpoint": row.endpoint, "region": row.region, "bucket": row.bucket}
        if access_key is None:
            access_key, secret_key = self.keys()
        if not (settings["endpoint"] and settings["bucket"] and access_key and secret_key):
            raise S3Error("The storage settings are not complete. Enter them again.")
        return Bucket(settings["endpoint"], settings["region"], settings["bucket"], access_key, secret_key)

    def test(self, settings, access_key, secret_key):
        """Write a small file, find it, read it back and remove it. Raises S3Error. Returns
        False when everything but removing works."""
        bucket = self.bucket(settings, access_key, secret_key)
        key = _key(settings["folder"], "privateglue-connection-test")
        with tempfile.TemporaryDirectory() as work:
            sample, back = os.path.join(work, "out"), os.path.join(work, "back")
            with open(sample, "wb") as fh:
                fh.write(b"PrivateGlue can write here.\n")
            bucket.put(key, sample)
            if key not in [found for found, _size in bucket.list(key)]:
                raise S3Error("The test file was written but does not show in the list.")
            bucket.get(key, back)
        try:
            bucket.delete(key)
        except S3Error:
            return False
        return True

    def save(self, enabled, settings, access_key, secret_key):
        row = db.session.get(OffsiteSetting, 1)
        if row is None:
            row = OffsiteSetting(id=1)
            db.session.add(row)
        moved = any(getattr(row, name) != settings[name] for name in ("endpoint", "bucket", "folder"))
        if moved or (enabled and not row.enabled):
            row.sent = row.sent_at = row.tried = row.tried_at = None  # copy the newest one now
        row.problem = None
        row.enabled = enabled
        for name, value in settings.items():
            setattr(row, name, value)
        row.access_key = fernet.encrypt(access_key.encode("utf-8")) if access_key else None
        row.secret_key = fernet.encrypt(secret_key.encode("utf-8")) if secret_key else None
        db.session.commit()

    def turn_off(self):
        row = db.session.get(OffsiteSetting, 1)
        if row is not None:
            row.enabled, row.problem = False, None
            db.session.commit()

    def forget(self):
        row = db.session.get(OffsiteSetting, 1)
        if row is not None:
            db.session.delete(row)
            db.session.commit()

    # --- copying ---------------------------------------------------------------------------
    @staticmethod
    def newest_local():
        """The newest protected backup on this server that PrivateGlue made, by the moment in
        its name (so a copy fetched back from the storage is not seen as new)."""
        try:
            names = os.listdir(paths.BACKUP_DIR)
        except OSError:
            return None
        ours = sorted((m.group(2), name) for name in names if (m := _OURS.fullmatch(name)))
        return ours[-1][1] if ours else None

    def periodic(self, app, now=None):
        row = db.session.get(OffsiteSetting, 1)
        if row is None or not row.enabled or app.config.get("DEMO_MODE"):
            return
        now = now or datetime.now()
        if not self.has_password():
            self._failed(NEEDS_PASSWORD)
            return
        name = self.newest_local()
        if name is None or name == row.sent:
            if row.problem == NEEDS_PASSWORD:  # there is one again, and nothing left to send
                row.problem = None
                db.session.commit()
            return
        claimed = db.session.execute(
            update(OffsiteSetting).where(OffsiteSetting.id == 1, OffsiteSetting.enabled.is_(True))
            .where(or_(OffsiteSetting.tried.is_(None), OffsiteSetting.tried != name,
                       OffsiteSetting.tried_at <= now - RETRY))
            .values(tried=name, tried_at=now)).rowcount == 1
        db.session.commit()
        if claimed:
            self.copy(name, now)

    def _failed(self, problem):
        row = db.session.get(OffsiteSetting, 1)
        was_failing = bool(row.problem)
        row.problem = problem[:300]
        db.session.commit()
        if not was_failing:  # say it once, not every hour
            audit.record("backup.offsite_failed", detail=row.problem, username="PrivateGlue")
            db.session.commit()

    def copy(self, name, now):
        path = os.path.join(paths.BACKUP_DIR, name)
        try:
            if not backup_crypto.is_encrypted(path):  # never trust the name alone
                raise S3Error(f"{name} is not protected with a password, so it was not sent.")
            bucket = self.bucket()
            row = db.session.get(OffsiteSetting, 1)
            folder, keep = row.folder, row.keep
            db.session.commit()  # hold no database lock while the upload runs
            bucket.put(_key(folder, name), path)
        except Exception as exc:
            print(f"[offsite backups] copy failed: {type(exc).__name__}: {exc}")
            self._failed(str(exc) if isinstance(exc, S3Error)
                         else f"{type(exc).__name__}, see the server log")
            return
        row = db.session.get(OffsiteSetting, 1)
        row.sent, row.sent_at, row.problem = name, now, None
        db.session.commit()
        audit.record("backup.offsite_copied", detail=name, username="PrivateGlue")
        db.session.commit()
        self.clean_up(bucket, folder, keep)

    def copies(self):
        """The backups in the storage folder, newest first. Raises S3Error."""
        folder = self.settings().folder
        start = _key(folder, "")
        found = []
        for key, size in self.bucket().list(start):
            match = _OURS.fullmatch(key[len(start):])
            if match:
                found.append({"name": match.group(0), "size": size, "when": match.group(2),
                              "scheduled": match.group(1) == "automatic"})
        return sorted(found, key=lambda c: c["when"], reverse=True)

    def clean_up(self, bucket, folder, keep):
        """Remove the oldest scheduled copies. Never fails the copy that was just made."""
        start = _key(folder, "automatic-")
        try:
            keys = sorted((key for key, _size in bucket.list(start)
                           if _OURS.fullmatch(key[len(_key(folder, "")):])), reverse=True)
            for key in keys[max(1, keep):]:
                bucket.delete(key)
        except S3Error as exc:
            print(f"[offsite backups] could not remove old copies: {exc}")

    def fetch(self, name):
        """Bring one copy back into the backups folder. ``name`` must be one of copies()."""
        found = next((c for c in self.copies() if c["name"] == name), None)
        if found is None:
            raise S3Error("That copy is not in the storage any more.")
        os.makedirs(paths.BACKUP_DIR, exist_ok=True)
        if shutil.disk_usage(paths.BACKUP_DIR).free < found["size"] + 20 * 1024 * 1024:
            raise S3Error("There is not enough free disk space to fetch this backup.")
        bucket, folder = self.bucket(), self.settings().folder
        work = tempfile.mkdtemp(prefix=".making-", dir=paths.BACKUP_DIR)  # cleared later if left
        try:
            part = os.path.join(work, "fetched")
            bucket.get(_key(folder, found["name"]), part, limit=found["size"])
            if not backup_crypto.is_encrypted(part):
                raise S3Error("That file is not a protected PrivateGlue backup.")
            os.replace(part, os.path.join(paths.BACKUP_DIR, found["name"]))
        finally:
            shutil.rmtree(work, ignore_errors=True)
        return found["name"]


FEATURE = OffsiteBackups()
