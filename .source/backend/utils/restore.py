"""Restore a backup zip into a running install, safely.

Used by the "Restore" button under System & backups and by the setup screen of a fresh
install. The steps, in order:

1. inspect()  unpacks the zip into a staging folder next to the database and checks it:
              only expected files, a sound SQLite database with at least one admin, and an
              encryption key that really opens the passwords stored in that database. A zip
              that fails any check changes nothing.
2. restore()  writes a "before-restore" backup of the current state (unless asked not to,
              for an empty install), then puts the database, key, notes and files in place.
              If that fails halfway, it puts the before-restore backup back.

Afterwards the caller restarts the app (backend/utils/reboot.py): every worker still has the
old database open and the old key in memory.

Everyone is signed out by a restore: the session version of every account in the restored
database is moved on, so a session cookie from before the restore never matches an account
from the backup (account ids are just numbers and would otherwise line up by chance).

Hosted instances (PG_ADMIN_SETUP=link with PG_ADMIN_USERNAME) keep their owner account: if
the backup has no account with that name, it is added back as an admin with a random
password, so the control panel's one-time setup link keeps working. Self-hosted installs
never do this.
"""
import json
import os
import secrets
import shutil
import sqlite3
import tempfile
import time
import zipfile
from datetime import datetime

from cryptography.fernet import Fernet, InvalidToken
from werkzeug.security import generate_password_hash

from backend.utils import backup, backup_crypto, paths
from backend.utils.backup import _is_allowed_member, _is_safe_member, write_backup_zip

DEFAULT_MAX_MB = 2048
PENDING_AUDIT = "restore_audit.json"

# Columns that hold Fernet tokens: one of them is enough to prove the key fits.
ENCRYPTED_COLUMNS = (
    ("credential", "password"),
    ("password_history", "password"),
    ("credential_field", "value"),
    ("credential_totp", "secret"),
    ("integration_config", "secrets"),
    ("notification_channel", "secrets"),
    ("two_factor_account", "secret"),
)


class RestoreError(Exception):
    """A backup that cannot be restored. The message is plain and safe to show."""


class PasswordNeeded(RestoreError):
    """The backup has a password, and none that opens it was given."""


def max_upload_bytes():
    """The largest backup zip an upload may be, from PG_RESTORE_MAX_MB (default 2048)."""
    try:
        mb = int(os.environ.get("PG_RESTORE_MAX_MB") or DEFAULT_MAX_MB)
    except ValueError:
        mb = DEFAULT_MAX_MB
    return max(1, mb) * 1024 * 1024


def hosted_owner():
    """The owner account name on a hosted instance, or None on a self-hosted install."""
    if os.environ.get("PG_ADMIN_SETUP") == "link":
        return (os.environ.get("PG_ADMIN_USERNAME") or "").strip() or None
    return None


def backup_path(filename):
    """The full path of a backup in the backups folder, or None when the name is not one
    of the backups there. Never builds a path from user input."""
    try:
        names = os.listdir(paths.BACKUP_DIR)
    except OSError:
        return None
    if filename in names and backup.is_backup_name(filename):
        path = os.path.join(paths.BACKUP_DIR, filename)
        if os.path.isfile(path):
            return path
    return None


def holds_no_accounts(path):
    """Whether this backup is from an install that had no accounts yet, so there is nothing
    in it to restore. False when that cannot be told (a password, a damaged or foreign file):
    the restore itself then says what is wrong."""
    if backup_crypto.is_encrypted(path):
        return False
    try:
        with zipfile.ZipFile(path) as archive, tempfile.TemporaryDirectory(dir=paths.DATA_DIR) as folder:
            conn = sqlite3.connect(archive.extract("app.db", folder))
            try:
                return conn.execute("SELECT COUNT(*) FROM user").fetchone()[0] == 0
            finally:
                conn.close()
    except Exception:
        return False


# --- staging and checks -------------------------------------------------------------

def _new_staging_dir():
    os.makedirs(paths.DATA_DIR, exist_ok=True)
    return tempfile.mkdtemp(prefix=".restore-", dir=paths.DATA_DIR)


def _unpack(zip_path, staging):
    try:
        archive = zipfile.ZipFile(zip_path, "r")
    except (zipfile.BadZipFile, OSError):
        raise RestoreError("This file is not a zip archive.")
    with archive:
        infos = [i for i in archive.infolist() if not i.filename.endswith("/")]
        for info in infos:
            if not _is_safe_member(staging, info.filename):
                raise RestoreError(f"The backup contains an unsafe path: {info.filename}")
            if not _is_allowed_member(info.filename):
                raise RestoreError(f"The backup contains a file PrivateGlue does not make: {info.filename}")
        names = {i.filename for i in infos}
        if "app.db" not in names:
            raise RestoreError("This zip has no database (app.db), so it is not a PrivateGlue backup.")
        if "secret.key" not in names:
            raise RestoreError("This backup has no encryption key (secret.key). Without it the stored "
                               "passwords cannot be read, so it is not restored.")
        unpacked = sum(i.file_size for i in infos)
        free = shutil.disk_usage(paths.DATA_DIR).free
        if unpacked * 2 > free:  # the staged copy plus the before-restore backup
            raise RestoreError("There is not enough free disk space to restore this backup.")
        archive.extractall(staging)
        created = archive.getinfo("app.db").date_time
    return datetime(*created)


def _check_database(db_path):
    try:
        conn = sqlite3.connect(db_path)
        try:
            if conn.execute("PRAGMA quick_check").fetchone()[0] != "ok":
                raise RestoreError("The database in this backup is damaged.")
            tables = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            if "user" not in tables:
                raise RestoreError("The database in this backup has no accounts table.")
            admins = conn.execute("SELECT COUNT(*) FROM user WHERE role = 'admin'").fetchone()[0]
            if not admins:
                raise RestoreError("The backup has no administrator account, so nobody could sign in "
                                   "to manage it.")

            def count(table):
                return conn.execute(f'SELECT COUNT(*) FROM "{table}"').fetchone()[0] if table in tables else 0

            counts = {"Users": count("user"), "Devices": count("device"), "Credentials": count("credential")}
            sample = None
            for table, column in ENCRYPTED_COLUMNS:
                if table not in tables:
                    continue
                row = conn.execute(f'SELECT "{column}" FROM "{table}" WHERE "{column}" IS NOT NULL '
                                   f'AND length("{column}") > 0 LIMIT 1').fetchone()
                if row:
                    sample = row[0]
                    break
        finally:
            conn.close()
    except sqlite3.DatabaseError:
        raise RestoreError("The database in this backup cannot be opened.")
    return counts, sample


def _check_key(key_path, sample):
    with open(key_path, "rb") as fh:
        key = fh.read().strip()
    try:
        fernet = Fernet(key)
    except (ValueError, TypeError):
        raise RestoreError("The encryption key in this backup is not a valid key.")
    if sample is None:
        return
    if isinstance(sample, str):
        sample = sample.encode()
    try:
        fernet.decrypt(bytes(sample))
    except InvalidToken:
        raise RestoreError("The encryption key in this backup does not open the passwords in its "
                           "database. Nothing was changed.")


def own_password():
    """The password this install puts on its own backups, or None."""
    from backend import features
    feature = features.get("backups")
    try:
        return feature.password() if feature else None
    except Exception:  # no table yet, or saved with another key
        return None


def _open_protected(path, staging, password):
    """Decrypt a protected backup into the staging folder and return the zip. Without a
    password, this install's own one is tried."""
    if shutil.disk_usage(paths.DATA_DIR).free < os.path.getsize(path) * 4:
        raise RestoreError("There is not enough free disk space to restore this backup.")
    given = password or own_password()
    if not given:
        raise PasswordNeeded("This backup has a password. Enter it to restore the backup.")
    plain = os.path.join(staging, ".opened.zip")
    try:
        backup_crypto.decrypt(path, plain, given)
    except backup_crypto.WrongPassword:
        if not password:
            raise PasswordNeeded("This backup was made with another password. Enter that one.")
        raise PasswordNeeded("That password does not open this backup, or the file is damaged.")
    return plain


def _stage(zip_path, password=None):
    staging = _new_staging_dir()
    try:
        if backup_crypto.is_encrypted(zip_path):
            zip_path = _open_protected(zip_path, staging, password)
        created = _unpack(zip_path, staging)
        if os.path.dirname(zip_path) == staging:
            os.remove(zip_path)
        counts, sample = _check_database(os.path.join(staging, "app.db"))
        _check_key(os.path.join(staging, "secret.key"), sample)
    except Exception:
        shutil.rmtree(staging, ignore_errors=True)
        raise
    notes_dir = os.path.join(staging, "notes")
    files_dir = os.path.join(staging, "files")
    counts["Notes"] = sum(len([n for n in f if n.endswith(".md")]) for _, _, f in os.walk(notes_dir))
    counts["Files"] = sum(len(f) for _, _, f in os.walk(files_dir)) if os.path.isdir(files_dir) else 0
    return staging, {"created": created, "counts": counts}


def inspect(zip_path, password=None):
    """Check a backup and say what it holds, without changing anything.
    Returns {"created": datetime, "counts": {...}}. Raises RestoreError."""
    staging, summary = _stage(zip_path, password)
    shutil.rmtree(staging, ignore_errors=True)
    return summary


# --- preparing the staged database --------------------------------------------------

def _prepare_database(db_path):
    """Sign everyone out and, on hosted instances, keep the owner account."""
    conn = sqlite3.connect(db_path)
    try:
        columns = [row[1] for row in conn.execute("PRAGMA table_info(user)")]
        if "session_version" not in columns:
            conn.execute("ALTER TABLE user ADD COLUMN session_version INTEGER NOT NULL DEFAULT 0")
        if "force_password_reset" not in columns:
            conn.execute("ALTER TABLE user ADD COLUMN force_password_reset BOOLEAN DEFAULT 0")
        # A big random step, so no old session id "<id>.<version>" can match by chance.
        conn.execute("UPDATE user SET session_version = COALESCE(session_version, 0) + ?",
                     (secrets.randbelow(10**9) + 1000,))
        owner = hosted_owner()
        if owner and not conn.execute("SELECT 1 FROM user WHERE username = ?", (owner,)).fetchone():
            conn.execute(
                "INSERT INTO user (username, password_hash, role, force_password_reset, session_version) "
                "VALUES (?, ?, 'admin', 0, ?)",
                (owner, generate_password_hash(secrets.token_urlsafe(48)), secrets.randbelow(10**9) + 1000))
        conn.commit()
    finally:
        conn.close()


# --- putting files in place ---------------------------------------------------------

def _replace_file(source, target, mode=None):
    os.makedirs(os.path.dirname(target), exist_ok=True)
    tmp = target + ".restore-tmp"
    shutil.copyfile(source, tmp)
    if mode is not None:
        os.chmod(tmp, mode)
    os.replace(tmp, target)


def _is_note(name):
    return name.endswith(".md") or name.endswith(".meta.json")


def _apply(staging):
    """Put a staged backup in place of the current data."""
    # This worker's open connections point at the old file; let them go before the swap.
    try:
        from backend.extensions import db
        db.session.remove()
        db.engine.dispose()
    except Exception:
        pass

    for suffix in ("-journal", "-wal", "-shm"):
        try:
            os.remove(paths.DB_PATH + suffix)
        except FileNotFoundError:
            pass
    _replace_file(os.path.join(staging, "app.db"), paths.DB_PATH)
    _replace_file(os.path.join(staging, "secret.key"), paths.secret_key_path(), mode=0o600)

    # Notes, in folders since v0.10.0. The notes folder itself may be a mount point (its own
    # Docker volume), so empty it rather than replace it, and copy across disks.
    os.makedirs(paths.NOTES_DIR, exist_ok=True)
    for folder, dirs, files in os.walk(paths.NOTES_DIR, topdown=False):
        for name in files:
            path = os.path.join(folder, name)
            if _is_note(name) and not os.path.islink(path):
                os.remove(path)
        if folder != paths.NOTES_DIR:
            try:
                os.rmdir(folder)  # only empty folders: anything else someone put there stays
            except OSError:
                pass
    staged_notes = os.path.join(staging, "notes")
    if os.path.isdir(staged_notes):
        for folder, _dirs, files in os.walk(staged_notes):
            rel = os.path.relpath(folder, staged_notes)
            target = paths.NOTES_DIR if rel == "." else os.path.join(paths.NOTES_DIR, rel)
            os.makedirs(target, exist_ok=True)
            for name in files:
                shutil.move(os.path.join(folder, name), os.path.join(target, name))

    # Feature files (attachments): swap the whole folder.
    old = None
    if os.path.isdir(paths.FILES_DIR):
        old = tempfile.mkdtemp(prefix=".files-old-", dir=paths.DATA_DIR)
        os.rmdir(old)
        os.rename(paths.FILES_DIR, old)
    staged_files = os.path.join(staging, "files")
    if os.path.isdir(staged_files):
        shutil.move(staged_files, paths.FILES_DIR)
    else:
        os.makedirs(paths.FILES_DIR, exist_ok=True)
    if old:
        shutil.rmtree(old, ignore_errors=True)


def _write_pending_audit(username, filename):
    """The activity log lives in the database that is being replaced. Leave a note that the
    restarted app writes into the restored database (see record_pending_audit)."""
    path = os.path.join(paths.DATA_DIR, PENDING_AUDIT)
    with open(path, "w", encoding="utf-8") as fh:
        json.dump({"username": username, "file": filename, "at": time.time()}, fh)


def record_pending_audit():
    """Called once at start-up: record the restore in the restored activity log."""
    from backend.utils import audit

    path = os.path.join(paths.DATA_DIR, PENDING_AUDIT)
    claimed = path + f".{os.getpid()}"
    try:
        os.rename(path, claimed)  # only one worker wins
    except OSError:
        return
    try:
        with open(claimed, encoding="utf-8") as fh:
            note = json.load(fh)
        audit.record("backup.restored", detail=str(note.get("file") or "")[:200] or None,
                     username=str(note.get("username") or "")[:64] or None)
    except Exception as exc:
        print(f"[WARN] Could not record the restore in the activity log: {exc}")
    finally:
        try:
            os.remove(claimed)
        except OSError:
            pass


def restore(zip_path, username=None, safety_backup=True, password=None):
    """Restore a backup over the current data. Returns the safety backup's file name (or
    None) and the summary. Raises RestoreError when the backup is refused or the restore
    failed; in that case the current data is unchanged or has been put back."""
    staging, summary = _stage(zip_path, password)
    safety_name, safety_password = None, own_password()
    try:
        _prepare_database(os.path.join(staging, "app.db"))
        if safety_backup:
            os.makedirs(paths.BACKUP_DIR, exist_ok=True)
            safety_name = datetime.now().strftime("before-restore-%Y-%m-%d_%H-%M-%S.zip")
            try:
                write_backup_zip(os.path.join(paths.BACKUP_DIR, safety_name))
            except Exception as exc:
                print(f"[ERROR] Before-restore backup failed: {exc}")
                raise RestoreError("Could not make a backup of the current data first, so nothing "
                                   "was restored.")
        try:
            _apply(staging)
        except Exception as exc:
            print(f"[ERROR] Restore failed while putting files in place: {exc}")
            if safety_name:
                _roll_back(os.path.join(paths.BACKUP_DIR, safety_name))
                raise RestoreError("The restore failed halfway. The data from before the restore "
                                   "was put back.")
            raise RestoreError("The restore failed while putting files in place.")
        if safety_name and safety_password:
            safety_name = _protect(safety_name, safety_password)
    finally:
        shutil.rmtree(staging, ignore_errors=True)
    _write_pending_audit(username, os.path.basename(zip_path))
    return safety_name, summary


def _protect(name, password):
    """Give the before-restore backup the password the replaced install used. Only now: until
    the restore is done it has to be there to go back to."""
    plain = os.path.join(paths.BACKUP_DIR, name)
    protected = plain[:-len(".zip")] + backup_crypto.SUFFIX
    try:
        backup_crypto.encrypt(plain, protected, password)
        os.remove(plain)
        return os.path.basename(protected)
    except Exception as exc:
        print(f"[WARN] The before-restore backup has no password on it: {type(exc).__name__}")
        try:
            os.remove(protected)
        except OSError:
            pass
        return name


def _roll_back(safety_zip):
    staging = _new_staging_dir()
    try:
        with zipfile.ZipFile(safety_zip) as archive:
            archive.extractall(staging)
        _apply(staging)
    except Exception as exc:
        print(f"[ERROR] Putting the before-restore backup back failed: {exc}")
    finally:
        shutil.rmtree(staging, ignore_errors=True)


# --- receiving an upload ------------------------------------------------------------

def save_upload():
    """Save the uploaded backup zip ("backup_file") into the backups folder and return its
    file name. The app refuses requests over 5 MB; a backup may be much larger, so this
    raises the limit for this one request (PG_RESTORE_MAX_MB). The routes that call this are
    exempt from the automatic CSRF check, which would read the form under the 5 MB limit
    first, so the token is checked here instead. Raises RestoreError."""
    from flask import current_app, request
    from flask_wtf.csrf import ValidationError, validate_csrf
    from werkzeug.exceptions import RequestEntityTooLarge
    from werkzeug.utils import secure_filename

    limit = max_upload_bytes()
    request.max_content_length = limit
    try:
        form, files = request.form, request.files
    except RequestEntityTooLarge:
        raise RestoreError(f"This file is larger than {limit // (1024 * 1024)} MB, the most a restore "
                           "accepts. An administrator can raise PG_RESTORE_MAX_MB.")
    if current_app.config.get("WTF_CSRF_ENABLED", True):
        try:
            validate_csrf(form.get("csrf_token"))
        except ValidationError:
            raise RestoreError("The form expired. Open the page again and retry.")
    upload = files.get("backup_file")
    if not upload or not upload.filename or not backup.is_backup_name(upload.filename):
        raise RestoreError("Choose a backup file (.zip or .pgbackup) to upload.")
    base, suffix = os.path.splitext(secure_filename(upload.filename))
    if suffix.lower() not in (".zip", backup_crypto.SUFFIX):  # a name with no plain letters
        base, suffix = "backup", os.path.splitext(upload.filename)[1]
    name = f"uploaded-{datetime.now():%Y-%m-%d_%H-%M-%S}-{base or 'backup'}{suffix.lower()}"
    os.makedirs(paths.BACKUP_DIR, exist_ok=True)
    upload.save(os.path.join(paths.BACKUP_DIR, name))
    return name
