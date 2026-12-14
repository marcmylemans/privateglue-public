"""A small in-memory index of the notes folder, so pages that list notes don't read every file.

Notes are plain files: ``<folder>/<name>.md`` with ``<name>.md.meta.json`` next to it. Folders
are real folders on disk, up to MAX_DEPTH deep. This index is only a cache of what the meta
files say, kept per app worker. Each call walks the folder tree and rereads a meta file only
when the note or its meta file changed size or modified time, so notes written outside the
app (by hand, or by a GitHub pull) show up on the next page load.

    entries = note_index.entries(NOTES_DIR)       # [NoteEntry], unsorted
    folders = note_index.folders(NOTES_DIR)       # every folder, also empty ones
    note_index.ensure_ids(NOTES_DIR)              # give every note a fixed id

Every note has a fixed ``id`` in its meta file. The id is the note's identity: links,
attachments and the activity log use it, so a note can be renamed or moved to another
folder, and two notes in different folders can have the same name.
"""
import fcntl
import hashlib
import json
import os
import re
import secrets
import tempfile
import threading

from werkzeug.utils import secure_filename

META_SUFFIX = ".meta.json"
NOTE_ID_RE = re.compile(r"^[0-9a-f]{16}$")
PART_RE = re.compile(r"^[\w\-. ]+$")
MAX_DEPTH = 4                 # folders inside folders, at most
MAX_FOLDER_LEN = 120

_lock = threading.Lock()
_cache = {}   # realpath of notes folder -> {relative path: (stamp, NoteEntry)}


class NoteEntry:
    __slots__ = ("path", "folder", "filename", "mtime", "size", "id", "tags", "device_ids")

    def __init__(self, path, mtime, size, note_id, tags, device_ids):
        self.path = path                                    # "Clients/Acme/firewall.md"
        self.folder, _, self.filename = path.rpartition("/")  # "Clients/Acme", "firewall.md"
        self.mtime = mtime
        self.size = size
        self.id = note_id
        self.tags = tags
        self.device_ids = device_ids

    @property
    def title(self):
        return self.filename[:-3]

    @property
    def folder_parts(self):
        return self.folder.split("/") if self.folder else []


# --- ids and meta files ----------------------------------------------------------------------

def new_id():
    return secrets.token_hex(8)


def valid_id(value):
    return isinstance(value, str) and bool(NOTE_ID_RE.match(value))


def clean_meta(data):
    """The meta fields PrivateGlue uses, from a parsed meta file, with bad values dropped."""
    data = data if isinstance(data, dict) else {}
    tags = data.get("tags", [])
    device_ids = data.get("device_ids", [])
    clean = {
        "tags": [t.strip() for t in tags if isinstance(t, str) and t.strip()] if isinstance(tags, list) else [],
        "device_ids": [int(d) for d in device_ids if not isinstance(d, bool) and str(d).isdigit()]
        if isinstance(device_ids, list) else [],
    }
    if valid_id(data.get("id")):
        clean["id"] = data["id"]
    return clean


def read_meta(path):
    """Cleaned meta of one meta file; empty meta when it is missing or unreadable."""
    try:
        with open(path, "r", encoding="utf-8") as handle:
            return clean_meta(json.load(handle))
    except (OSError, ValueError, UnicodeDecodeError):
        return clean_meta({})


def write_meta(path, meta):
    """Write a meta file the way PrivateGlue always has (indent 2), via a temp file."""
    data = {"tags": meta.get("tags", []), "device_ids": meta.get("device_ids", [])}
    if valid_id(meta.get("id")):
        data["id"] = meta["id"]
    folder = os.path.dirname(path)
    fd, tmp = tempfile.mkstemp(dir=folder, prefix=".pg-meta-", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(data, handle, indent=2)
        os.replace(tmp, path)
    except BaseException:
        if os.path.exists(tmp):
            os.remove(tmp)
        raise


# --- folders ---------------------------------------------------------------------------------

def normalize_folder(raw, root=None):
    """"Clients / Acme Corp" -> "Clients/Acme_Corp". Empty means the top of the notes.
    Same character rules as note names. Raises ValueError with a message for people.

    With ``root`` (the notes folder), a folder that already exists under that exact name is
    kept as it is. Folders made in the app never have spaces, but one copied in by hand or
    from an older backup can ("Clients/Client 042"); without this, opening it from the
    folder list would show the empty "Clients/Client_042" instead."""
    if root:
        existing = _existing_folder(raw, root)
        if existing:
            return existing
    parts = []
    for part in (raw or "").replace("\\", "/").split("/"):
        part = part.strip()
        if not part:
            continue
        if part.startswith("."):
            raise ValueError("Folder names cannot start with a dot.")
        clean = secure_filename(part)
        if not clean or clean.startswith(".") or not PART_RE.match(clean):
            raise ValueError("Folder names may use letters, numbers, spaces, dashes and underscores.")
        parts.append(clean)
    if len(parts) > MAX_DEPTH:
        raise ValueError(f"Folders can go {MAX_DEPTH} levels deep at most.")
    folder = "/".join(parts)
    if len(folder) > MAX_FOLDER_LEN:
        raise ValueError(f"The folder path can be {MAX_FOLDER_LEN} characters at most.")
    return folder


def _existing_folder(raw, root):
    """``raw`` as a folder path when every part is a usable folder name and that folder is
    already there under ``root`` (no symlinks), else None."""
    parts = [p.strip() for p in (raw or "").replace("\\", "/").split("/") if p.strip()]
    if not parts or len(parts) > MAX_DEPTH or not all(_usable_dir(p) for p in parts):
        return None
    folder = "/".join(parts)
    if len(folder) > MAX_FOLDER_LEN:
        return None
    path = root
    for part in parts:
        path = os.path.join(path, part)
        if os.path.islink(path) or not os.path.isdir(path):
            return None
    return folder


def _usable_dir(name):
    return not name.startswith(".") and bool(PART_RE.match(name))


def _walk(root):
    """Yield (relative folder, os.DirEntry) for every regular file and folder PrivateGlue
    uses: no hidden or oddly named folders, no symlinks, at most MAX_DEPTH deep."""
    stack = [("", root, 0)]
    while stack:
        rel, path, depth = stack.pop()
        try:
            with os.scandir(path) as found:
                items = list(found)
        except (FileNotFoundError, NotADirectoryError, PermissionError):
            continue
        for entry in items:
            if entry.is_dir(follow_symlinks=False):
                if depth < MAX_DEPTH and _usable_dir(entry.name):
                    sub = f"{rel}/{entry.name}" if rel else entry.name
                    yield rel, entry
                    stack.append((sub, entry.path, depth + 1))
            elif entry.is_file(follow_symlinks=False):
                yield rel, entry


def _stat(entry):
    try:
        st = entry.stat(follow_symlinks=False)
    except OSError:
        return None
    return st.st_mtime_ns, st.st_size, st.st_mtime


def _listing(root):
    """({relative note path: (note stat, meta stat or None)}, [relative folder])."""
    notes, metas, folders = {}, {}, []
    for rel, entry in _walk(root):
        name = entry.name
        path = f"{rel}/{name}" if rel else name
        if entry.is_dir(follow_symlinks=False):
            folders.append(path)
        elif name.endswith(META_SUFFIX):
            metas[path[:-len(META_SUFFIX)]] = _stat(entry)
        elif name.endswith(".md") and not name.startswith("."):
            notes[path] = _stat(entry)
    return {p: (st, metas.get(p)) for p, st in notes.items() if st}, folders


def _refresh(root):
    key = os.path.realpath(root)
    listing, folders = _listing(root)
    with _lock:
        cached = _cache.get(key, {})
        fresh = {}
        for path, (note_st, meta_st) in listing.items():
            stamp = (note_st[:2], meta_st[:2] if meta_st else None)
            hit = cached.get(path)
            if hit and hit[0] == stamp:
                fresh[path] = hit
                continue
            meta = read_meta(os.path.join(root, path + META_SUFFIX)) if meta_st else clean_meta({})
            fresh[path] = (stamp, NoteEntry(path, note_st[2], note_st[1], meta.get("id"),
                                            meta["tags"], meta["device_ids"]))
        _cache[key] = fresh
    return [entry for _, entry in fresh.values()], folders


def snapshot(root):
    """(every note as a NoteEntry, every folder sorted) from one walk of the folder tree.
    Notes without an id (added by hand, or pulled without a meta file) get one first."""
    notes, found = _refresh(root)
    if any(not e.id for e in notes):
        try:
            ensure_ids(root)
        except OSError as exc:    # read-only notes folder: list the notes anyway
            print(f"[notes] could not give every note an id: {type(exc).__name__}")
        notes, found = _refresh(root)
    return notes, sorted(found, key=str.lower)


def entries(root):
    """Every note under ``root`` as a NoteEntry. Notes without an id get one first."""
    return snapshot(root)[0]


def folders(root):
    """Every folder under ``root`` as a relative path, also folders without notes."""
    return sorted(_refresh(root)[1], key=str.lower)


def forget(root=None):
    """Drop the cache (tests, or after a restore)."""
    with _lock:
        if root is None:
            _cache.clear()
        else:
            _cache.pop(os.path.realpath(root), None)


class notes_lock:
    """An exclusive lock across app workers for changes to note ids and folders. The lock
    file lives in the temp folder, so the notes folder (and what is synced and backed up
    from it) only ever holds notes."""

    def __init__(self, root):
        digest = hashlib.sha1(os.path.realpath(root).encode("utf-8")).hexdigest()[:16]
        self.path = os.path.join(tempfile.gettempdir(), f"privateglue-notes-{digest}.lock")

    def __enter__(self):
        self.handle = open(self.path, "a")
        fcntl.flock(self.handle, fcntl.LOCK_EX)
        return self

    def __exit__(self, *exc):
        fcntl.flock(self.handle, fcntl.LOCK_UN)
        self.handle.close()


def ensure_ids(root):
    """Give every note without a valid id, or with an id another note already has, a new one.
    Notes are handled in path order, so of two notes sharing an id the first keeps it.
    Returns the number of meta files written."""
    if not os.path.isdir(root):
        return 0
    written = 0
    with notes_lock(root):
        seen = set()
        for path in sorted(_listing(root)[0]):
            meta_path = os.path.join(root, path + META_SUFFIX)
            meta = read_meta(meta_path) if os.path.isfile(meta_path) else clean_meta({})
            if valid_id(meta.get("id")) and meta["id"] not in seen:
                seen.add(meta["id"])
                continue
            meta["id"] = new_id()
            while meta["id"] in seen:
                meta["id"] = new_id()
            seen.add(meta["id"])
            write_meta(meta_path, meta)
            written += 1
    return written
