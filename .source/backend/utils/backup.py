import os
import zipfile
import shutil
import tempfile
import time
from backend.utils import backup_crypto, paths

ALLOWED_BACKUP_MEMBERS = ("app.db", "secret.key")
_NOTE_DEPTH = 4    # same as note_index.MAX_DEPTH

def _is_safe_member(target_dir, member_name):
    member_path = os.path.realpath(os.path.join(target_dir, member_name))
    target_root = os.path.realpath(target_dir)
    return os.path.commonpath([target_root, member_path]) == target_root

def _is_allowed_member(member_name):
    if member_name in ALLOWED_BACKUP_MEMBERS:
        return True
    if member_name.startswith("files/"):
        # Files that features keep next to the database (attachments, for example).
        return True
    if member_name.startswith("notes/"):
        # Notes may sit in folders (notes/Clients/Acme/x.md), up to the same depth the app uses.
        parts = member_name.split("/")[1:]
        if len(parts) - 1 > _NOTE_DEPTH or any(not p or p.startswith(".") for p in parts):
            return False
    return member_name.startswith("notes/") and (
        member_name.endswith(".md") or member_name.endswith(".meta.json")
    )


def _write_db_snapshot(zipf, db_path):
    """Add a consistent copy of the database. Copying the file while the app writes to it
    could catch half a transaction; SQLite's own backup copies a clean state."""
    import sqlite3
    import tempfile

    fd, tmp = tempfile.mkstemp(suffix=".db", dir=os.path.dirname(db_path))
    os.close(fd)
    try:
        try:
            source = sqlite3.connect(db_path)
            target = sqlite3.connect(tmp)
            try:
                source.backup(target)
            finally:
                target.close()
                source.close()
        except sqlite3.DatabaseError:
            # A damaged database is exactly what someone may want to restore over: keep the
            # file as it is rather than refusing the backup.
            zipf.write(db_path, arcname="app.db")
            return
        zipf.write(tmp, arcname="app.db")
    finally:
        os.remove(tmp)


def write_backup_zip(zip_path):
    """Write a complete backup: the database, the encryption key, the notes and whatever
    files the features keep."""
    from backend import features

    db_path = paths.DB_PATH
    secret_path = paths.secret_key_path()
    notes_dir = paths.NOTES_DIR

    with zipfile.ZipFile(zip_path, "w") as zipf:
        if os.path.exists(db_path):
            _write_db_snapshot(zipf, db_path)
        if os.path.exists(secret_path):
            zipf.write(secret_path, arcname="secret.key")
        if os.path.isdir(notes_dir):
            # Notes in every folder, as notes/<folder>/<name>.md. Same walk as the notes
            # pages: no hidden folders, no symlinks.
            from backend.utils.note_index import _walk
            for rel, entry in _walk(notes_dir):
                name = entry.name
                if entry.is_file(follow_symlinks=False) and (name.endswith(".md") or name.endswith(".meta.json")):
                    zipf.write(entry.path, arcname="/".join(["notes"] + ([rel] if rel else []) + [name]))
        for feature in features.all_features():
            prefix = f"files/{feature.key}/"
            for filepath, arcname in feature.backup_files() or []:
                arcname = arcname.replace(os.sep, "/")
                if arcname.startswith(prefix) and ".." not in arcname.split("/") and os.path.isfile(filepath):
                    zipf.write(filepath, arcname=arcname)
    return zip_path

class BackupError(Exception):
    """A backup that could not be made. The message is plain and safe to show."""


def _data_size():
    total = 0
    for top in (paths.DB_PATH, paths.NOTES_DIR, paths.FILES_DIR):
        if os.path.isfile(top):
            total += os.path.getsize(top)
        for folder, _dirs, files in os.walk(top):
            for name in files:
                try:
                    total += os.lstat(os.path.join(folder, name)).st_size
                except OSError:
                    pass
    return total


def create(name, password=None):
    """Make a backup in the backups folder and return its file name: <name>.zip, or
    <name>.pgbackup when it gets a password. It is built aside and moved in when complete, so
    the list never holds half a backup."""
    os.makedirs(paths.BACKUP_DIR, exist_ok=True)
    for entry in os.scandir(paths.BACKUP_DIR):  # what a stopped container left half done
        if entry.name.startswith(".making-") and entry.stat().st_mtime < time.time() - 86400:
            shutil.rmtree(entry.path, ignore_errors=True)
    # The copy of the database, the zip and, with a password, the encrypted file.
    if shutil.disk_usage(paths.BACKUP_DIR).free < _data_size() * (3 if password else 2) + 20 * 1024 * 1024:
        raise BackupError("There is not enough free disk space for a backup.")
    work = tempfile.mkdtemp(prefix=".making-", dir=paths.BACKUP_DIR)
    try:
        made = write_backup_zip(os.path.join(work, "backup.zip"))
        filename = f"{name}.zip"
        if password:
            protected = os.path.join(work, "backup" + backup_crypto.SUFFIX)
            backup_crypto.encrypt(made, protected, password)
            made, filename = protected, name + backup_crypto.SUFFIX
        os.replace(made, os.path.join(paths.BACKUP_DIR, filename))
        return filename
    finally:
        shutil.rmtree(work, ignore_errors=True)


def is_backup_name(name):
    return name.lower().endswith((".zip", backup_crypto.SUFFIX)) and not name.startswith(".")


def list_backups():
    """The backups in the backups folder, newest first."""
    found = []
    try:
        entries = list(os.scandir(paths.BACKUP_DIR))
    except OSError:
        return found
    for entry in entries:
        if is_backup_name(entry.name) and entry.is_file():
            stat = entry.stat()
            found.append({"name": entry.name, "size": stat.st_size, "mtime": stat.st_mtime,
                          "protected": entry.name.lower().endswith(backup_crypto.SUFFIX)})
    return sorted(found, key=lambda b: b["mtime"], reverse=True)


def extract_backup_zip(zip_path, extract_to=None):
    extract_to = extract_to or paths.HOME
    temp_dir = os.path.join(extract_to, "temp_restore")
    if os.path.exists(temp_dir):
        shutil.rmtree(temp_dir)
    os.makedirs(temp_dir, exist_ok=True)

    try:
        with zipfile.ZipFile(zip_path, "r") as zip_ref:
            for member in zip_ref.namelist():
                if member.endswith("/"):
                    continue
                if not _is_safe_member(temp_dir, member):
                    raise ValueError(f"Unsafe archive path: {member}")
                if not _is_allowed_member(member):
                    raise ValueError(f"Unexpected backup member: {member}")
            zip_ref.extractall(temp_dir)

        # Move files into place
        if os.path.exists(os.path.join(temp_dir, "app.db")):
            os.makedirs(os.path.join(extract_to, "data"), exist_ok=True)
            shutil.move(os.path.join(temp_dir, "app.db"), os.path.join(extract_to, "data", "app.db"))

        if os.path.exists(os.path.join(temp_dir, "secret.key")):
            os.makedirs(os.path.join(extract_to, "secret"), exist_ok=True)
            shutil.move(os.path.join(temp_dir, "secret.key"), os.path.join(extract_to, "secret", "secret.key"))

        notes_dir = os.path.join(temp_dir, "notes")
        if os.path.isdir(notes_dir):
            # File by file, so notes in folders land in the same folder (a folder that
            # already exists is merged, never nested inside itself).
            target_root = os.path.join(extract_to, "notes")
            os.makedirs(target_root, exist_ok=True)
            for folder, _dirs, files in os.walk(notes_dir):
                rel = os.path.relpath(folder, notes_dir)
                target = target_root if rel == "." else os.path.join(target_root, rel)
                os.makedirs(target, exist_ok=True)
                for filename in files:
                    shutil.move(os.path.join(folder, filename), os.path.join(target, filename))

        # Files that features keep: put the restored set in place of the current one.
        files_dir = os.path.join(temp_dir, "files")
        if os.path.isdir(files_dir):
            os.makedirs(os.path.join(extract_to, "data"), exist_ok=True)
            target = os.path.join(extract_to, "data", "files")
            if os.path.isdir(target):
                shutil.rmtree(target)
            shutil.move(files_dir, target)

        # Clean up
        shutil.rmtree(temp_dir)

        return True, "Backup restored successfully."

    except Exception as e:
        print(f"[ERROR] Backup restore failed: {e}")
        if os.path.exists(temp_dir):
            shutil.rmtree(temp_dir, ignore_errors=True)
        return False, str(e)
