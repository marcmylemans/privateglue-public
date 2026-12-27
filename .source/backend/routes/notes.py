import html
import os
from collections import Counter
import json
import markdown
import re
import bleach
from bleach.html5lib_shim import Filter
from flask import abort, has_request_context
from backend.utils import audit
from backend.extensions import db
from backend import features
from flask import Blueprint, render_template, request, redirect, url_for, session, flash, jsonify
from flask_login import login_required
from backend.models.devices import Device
from backend.utils.rbac import admin_required, editor_required, readonly_required
from werkzeug.utils import secure_filename
from backend.utils import edit_state, note_index, paging, paths
from backend.app_security import remote_note_images
from backend.utils.device_picker import device_choices
from backend.utils.sqltext import fold

notes_bp = Blueprint("notes", __name__, template_folder="../templates")
NOTES_DIR = paths.NOTES_DIR
META_SUFFIX = note_index.META_SUFFIX
NOTE_FILENAME_PATTERN = re.compile(r"^[\w\-. ]+\.md$")
ALLOWED_TAGS = [
    "p", "br", "pre", "code", "blockquote", "ul", "ol", "li",
    "strong", "em", "a", "h1", "h2", "h3", "h4", "h5", "h6",
    "table", "thead", "tbody", "tr", "th", "td", "hr", "del", "img"
]
ALLOWED_ATTRIBUTES = {
    "a": ["href", "title", "target", "rel"],
    "th": ["colspan", "rowspan"],
    "td": ["colspan", "rowspan"],
    "code": ["class"],
    "img": ["src", "alt", "title"],
}
ALLOWED_PROTOCOLS = ["http", "https", "mailto"]


class ImagesAsLinks(Filter):
    """An image on another site becomes a link to it, so opening a note contacts nobody."""

    def __iter__(self):
        in_link = 0
        for token in super().__iter__():
            kind, name = token.get("type"), token.get("name")
            if name == "a" and kind in ("StartTag", "EndTag"):
                in_link += 1 if kind == "StartTag" else -1
            attrs = token.get("data") if name == "img" else None
            src = (attrs.get((None, "src")) or "").strip() if attrs else ""
            if not re.match(r"(https?:)?//", src, re.I):
                yield token
                continue
            alt = html.unescape(attrs.get((None, "alt")) or "").strip()   # escaped again on the way out
            text = {"type": "Characters", "data": alt or "Image"}
            if in_link:
                yield text
                continue
            yield {"type": "StartTag", "name": "a", "namespace": token.get("namespace"),
                   "data": {(None, "href"): src, (None, "target"): "_blank", (None, "rel"): "noopener noreferrer",
                            (None, "title"): "Open the image"}}
            yield text
            yield {"type": "EndTag", "name": "a", "namespace": token.get("namespace"), "data": {}}


def render_markdown(content):
    """Single rendering pipeline for the viewer and the editor preview."""
    raw_html = markdown.markdown(content or "", extensions=["extra", "sane_lists"])
    return bleach.Cleaner(tags=ALLOWED_TAGS, attributes=ALLOWED_ATTRIBUTES,
                          protocols=ALLOWED_PROTOCOLS, strip=True,
                          filters=[] if remote_note_images() else [ImagesAsLinks]).clean(raw_html)


def note_excerpt(content, width=160):
    text = re.sub(r"```.*?```", " ", content or "", flags=re.S)
    text = re.sub(r"^#.*$", " ", text, flags=re.M)
    text = re.sub(r"^\s*([-+*]|\d+\.)\s+", " ", text, flags=re.M)
    text = re.sub(r"-{3,}|[#>*`_|\[\]()]+", " ", text)
    text = re.sub(r"\s+", " ", text).strip()
    return text[:width] + ("…" if len(text) > width else "")

# === Helpers ===
def normalize_note_filename(raw_filename):
    filename = (raw_filename or "").strip()
    if not filename:
        raise ValueError("Filename is required.")
    filename = filename.removesuffix(".md") + ".md"
    filename = secure_filename(filename)
    if not NOTE_FILENAME_PATTERN.match(filename):
        raise ValueError("Invalid filename. Use letters, numbers, spaces, dashes, underscores and .md.")
    return filename

def get_note_path(rel_path):
    """Absolute path of a note file from its path inside the notes folder ("Clients/x.md").
    Raises ValueError for anything that resolves outside the notes folder."""
    resolved = os.path.realpath(os.path.join(NOTES_DIR, rel_path))
    notes_root = os.path.realpath(NOTES_DIR)
    if os.path.commonpath([notes_root, resolved]) != notes_root:
        raise ValueError("Invalid note path.")
    return resolved

def get_meta_path(rel_path):
    return get_note_path(rel_path + META_SUFFIX)

def join_path(folder, filename):
    return f"{folder}/{filename}" if folder else filename

def load_metadata(rel_path):
    meta = note_index.read_meta(get_meta_path(rel_path))
    meta.setdefault("id", None)
    return meta

def save_metadata(rel_path, tags, device_ids, note_id=None):
    """Write tags and device links. The note keeps its id; a note without one gets one."""
    meta_path = get_meta_path(rel_path)
    if not note_id and os.path.exists(meta_path):
        note_id = note_index.read_meta(meta_path).get("id")
    note_index.write_meta(meta_path, {
        "id": note_id or note_index.new_id(),
        "tags": [t.strip() for t in tags if t.strip()],
        "device_ids": [int(d) for d in device_ids if str(d).isdigit()],
    })

_SNAPSHOT_KEY = "privateglue.notes_snapshot"

def _snapshot():
    """The notes and folders, from one walk of the notes folder per page view.

    Walking the folder tree costs about 20 ms at 2,000 notes, and one page can ask for the
    notes, the folders and a single note several times (the note editor did it four times).
    A GET request changes no notes, so it walks once and reuses the result until the page is
    sent. Any other request walks every time, so it always sees what it just wrote."""
    if has_request_context() and request.method in ("GET", "HEAD"):
        snap = request.environ.get(_SNAPSHOT_KEY)
        if snap is None:
            snap = request.environ[_SNAPSHOT_KEY] = note_index.snapshot(NOTES_DIR)
        return snap
    return note_index.snapshot(NOTES_DIR)

def note_entries():
    """Every note as a note_index.NoteEntry (path, id, date, tags, device links), from the cache."""
    return list(_snapshot()[0])

def all_folders():
    return list(_snapshot()[1])

def find_note(ref, entries=None):
    """The note for a reference: its fixed id, or (links from before folders existed) its
    file name at the top of the notes folder. None when there is no such note."""
    ref = str(ref or "")
    entries = note_entries() if entries is None else entries
    if note_index.valid_id(ref):
        return next((e for e in entries if e.id == ref), None)
    if ref.endswith(".md") and "/" not in ref:
        top = next((e for e in entries if e.path == ref), None)
        if top:
            return top
        same_name = [e for e in entries if e.filename == ref]
        return same_name[0] if len(same_name) == 1 else None
    return None

def read_excerpt(rel_path):
    return note_excerpt(_note_text(rel_path))

def _note_text(rel_path):
    try:
        with open(os.path.join(NOTES_DIR, rel_path), "r", encoding="utf-8") as f:
            return f.read()
    except (OSError, UnicodeDecodeError):
        return ""

def get_notes_linked_to_device(device_id):
    """The notes linked to a device, sorted by title, as NoteEntry objects."""
    device_id = int(device_id)
    return sorted((e for e in note_entries() if device_id in e.device_ids),
                  key=lambda e: (e.title.lower(), e.folder.lower()))

def _all_tags():
    tags = set()
    for entry in note_entries():
        tags.update(entry.tags)
    return sorted(tags)

def _suggested_tags(folder, limit=12):
    """The tags offered under the Tags field: first those used in the same folder, then the
    most used ones. Never every tag: an MSP has one per client."""
    entries = note_entries()
    near = Counter(t for e in entries if e.folder == folder for t in e.tags)
    overall = Counter(t for e in entries for t in e.tags)
    ranked = [t for t, _ in sorted(near.items(), key=lambda kv: (-kv[1], kv[0].lower()))]
    ranked += [t for t, _ in sorted(overall.items(), key=lambda kv: (-kv[1], kv[0].lower())) if t not in near]
    return ranked[:limit]

def in_folder(entry, folder):
    """True when the note is in ``folder`` or one of its subfolders ("" is every note)."""
    return not folder or entry.folder == folder or entry.folder.startswith(folder + "/")

def _prune_empty(folder):
    """Remove ``folder`` and its parents when a move or delete left them empty."""
    while folder:
        try:
            os.rmdir(get_note_path(folder))
        except (OSError, ValueError):
            return
        folder = folder.rpartition("/")[0]

def folder_tree(entries, folders, current):
    """Rows for the folder list: every top-level folder, and below it only the folders on
    the way to the current one and the current one's own subfolders, like a file browser.
    Each row: name, path, depth, count (notes in it and below), active, open."""
    counts = {}
    for e in entries:
        parts = e.folder_parts
        for i in range(1, len(parts) + 1):
            key = "/".join(parts[:i])
            counts[key] = counts.get(key, 0) + 1
    known = set(folders) | set(counts)
    children = {}
    for path in known:
        children.setdefault(path.rpartition("/")[0], []).append(path)
    shown = {""} | {"/".join(current.split("/")[:i]) for i in range(1, current.count("/") + 2)} if current else {""}
    rows = []

    def add(parent, depth):
        kids = sorted(children.get(parent, []), key=str.lower)
        # A folder with hundreds of subfolders (one per client) lists the first few here;
        # the folder's own page lists them all, 50 at a time.
        visible = kids if len(kids) <= TREE_CHILDREN else \
            [k for i, k in enumerate(kids) if i < TREE_CHILDREN or k in shown]
        for path in visible:
            rows.append({"name": path.rpartition("/")[2], "path": path, "depth": depth,
                         "count": counts.get(path, 0), "active": path == current,
                         "open": path in shown and bool(children.get(path))})
            if path in shown:
                add(path, depth + 1)
        if len(visible) < len(kids):
            rows.append({"more": len(kids) - len(visible), "path": parent, "depth": depth})

    add("", 0)
    return rows

def migrate_note_refs():
    """One-time step for the update that brought note folders: attachments and activity log
    entries used to point at a note by its file name; they now use the note's fixed id. A
    backup is written first. Runs at start-up, after every note has an id. Returns the
    number of rows changed."""
    from sqlalchemy import inspect, text
    entries = note_entries()
    by_name = {e.path: e.id for e in entries if "/" not in e.path}
    tables = {"attachment": ("owner_type", "owner_key"), "audit_event": ("target_type", "target_id")}
    existing = set(inspect(db.engine).get_table_names())
    todo = []
    for table, (type_col, key_col) in tables.items():
        if table not in existing:
            continue
        rows = db.session.execute(text(
            f"SELECT id, {key_col} FROM {table} WHERE {type_col} = 'note'")).fetchall()
        for row_id, key in rows:
            if not note_index.valid_id(key or "") and key in by_name:
                todo.append((table, key_col, row_id, by_name[key]))
    if not todo:
        return 0
    from datetime import datetime
    from backend.utils.backup import write_backup_zip
    os.makedirs(paths.BACKUP_DIR, exist_ok=True)
    stamp = datetime.now().strftime("%Y-%m-%d_%H-%M")
    write_backup_zip(os.path.join(paths.BACKUP_DIR, f"backup-{stamp}-before-note-folders.zip"))
    for table, key_col, row_id, note_id in todo:
        db.session.execute(text(f"UPDATE {table} SET {key_col} = :key WHERE id = :id"),
                           {"key": note_id, "id": row_id})
    db.session.commit()
    print(f"[notes] linked {len(todo)} attachment and activity rows to note ids (backup made first)")
    return len(todo)

SORTS = ("changed", "name")
TREE_CHILDREN = 12        # subfolders shown under an open folder in the folder list
TAG_CHIPS = 12            # tag chips above the list; more go in the "More tags" box
DEVICE_FILTER_MAX = 50    # past this many linked devices, search finds them by name instead

def _matches(entry, text, hostnames=None):
    """Search box on the notes list: title, tags and linked device names first, the note's
    text only when needed."""
    if text in fold(entry.title) or any(text in fold(t) for t in entry.tags):
        return True
    if hostnames and any(text in fold(hostnames.get(i) or "") for i in entry.device_ids):
        return True
    return text in fold(_note_text(entry.path))

def _note_or_404(ref):
    entry = find_note(ref)
    if entry is None:
        abort(404)
    return entry

def _form_place(default_folder=""):
    """(folder, file name) from the note form. Raises ValueError with a message for people."""
    filename = normalize_note_filename(request.form.get("filename", ""))
    folder = note_index.normalize_folder(request.form.get("folder", default_folder), root=NOTES_DIR)
    return folder, filename

def _note_state(entry):
    """See backend/utils/edit_state.py. The tags and links come from the note's meta file."""
    meta = load_metadata(entry.path)
    return edit_state.code(entry.path, _note_text(entry.path), meta.get("tags"), meta.get("device_ids"))

def _edit_page(create_mode, entry=None, **values):
    device_ids = values.get("linked_device_ids", [])
    return render_template("notes/edit.html", create_mode=create_mode, note=entry,
                           edit_state=values.get("edit_state"),
                           filename=values.get("filename", ""), folder=values.get("folder", ""),
                           content=values.get("content", ""), tags=values.get("tags", ""),
                           linked_device_ids=device_ids, all_devices=device_choices(device_ids),
                           all_tags=_all_tags(), suggested_tags=_suggested_tags(values.get("folder", "")),
                           all_folders=all_folders())

# === Routes ===
@notes_bp.route("/notes")
@login_required
def list_notes():
    """One page of notes in a folder (and its subfolders). Names, tags and links come from
    the in-memory index; only the notes on the page are opened to build their excerpt."""
    filter_tag = request.args.get("tag")
    filter_device = request.args.get("device_id", type=int)
    clear = request.args.get("clear")

    if clear:
        session.pop("filter_tag", None)
        session.pop("filter_device", None)
        return redirect(url_for("notes.list_notes", folder=request.args.get("folder") or None))

    if filter_tag is not None:
        session["filter_tag"] = filter_tag
    else:
        filter_tag = session.get("filter_tag")

    if filter_device is not None:
        session["filter_device"] = filter_device
    else:
        filter_device = session.get("filter_device")

    try:
        folder = note_index.normalize_folder(request.args.get("folder", ""), root=NOTES_DIR)
    except ValueError:
        folder = ""
    search = paging.search_text(request.args)
    sort = request.args.get("sort")
    sort = sort if sort in SORTS else "changed"

    every = note_entries()
    folders = all_folders()
    tree = folder_tree(every, folders, folder)
    subtree = [e for e in every if in_folder(e, folder)]
    # Like a file browser: this folder's own notes, with its subfolders listed above them.
    # Searching or filtering looks in the subfolders too, and so does "show all".
    deep = request.args.get("deep") == "1" or bool(search or filter_tag or filter_device)
    entries = subtree if deep else [e for e in subtree if e.folder == folder]
    prefix = folder + "/" if folder else ""

    tag_counts = Counter(t for e in subtree for t in e.tags)
    # Device names for the search box, and the device filter while it stays a short list.
    linked_ids = {i for e in subtree for i in e.device_ids}
    hostnames = dict(db.session.query(Device.id, Device.hostname).filter(Device.id.in_(linked_ids)).all()) \
        if linked_ids else {}

    if filter_tag:
        entries = [e for e in entries if filter_tag in e.tags]
    if filter_device:
        entries = [e for e in entries if filter_device in e.device_ids]
    if search:
        needle = fold(search)
        entries = [e for e in entries if _matches(e, needle, hostnames)]

    if sort == "name":
        entries.sort(key=lambda e: (e.title.lower(), e.path.lower()))
    else:
        entries.sort(key=lambda e: (-e.mtime, e.path.lower()))

    # Folder rows come first and are paged together with the notes, so a folder with
    # hundreds of client folders still shows 50 rows at a time.
    if search:
        needle = fold(search)
        sub_rows = sorted((p for p in folders if p.startswith(prefix) and p != folder
                           and needle in fold(p.rpartition("/")[2])), key=str.lower)
    elif deep or filter_tag or filter_device:
        sub_rows = []
    else:
        sub_rows = sorted((p for p in folders if p.startswith(prefix) and p != folder
                           and "/" not in p[len(prefix):]), key=str.lower)
    folder_counts = Counter()
    for e in subtree:
        parts = e.folder_parts
        for i in range(1, len(parts) + 1):
            folder_counts["/".join(parts[:i])] += 1
    rows = [("folder", p) for p in sub_rows] + [("note", e) for e in entries]
    pager = paging.paginate_list(rows, request.args)

    notes = []
    subfolders = []
    for kind, item in pager.items:
        if kind == "folder":
            subfolders.append({"name": item.rpartition("/")[2], "path": item, "count": folder_counts[item],
                               "where": item[len(prefix):].rpartition("/")[0].replace("/", " / ")})
        else:
            notes.append({"id": item.id, "filename": item.filename, "folder": item.folder, "tags": item.tags,
                          "device_ids": item.device_ids, "mtime": item.mtime, "excerpt": read_excerpt(item.path)})

    chip_ids = {i for n in notes for i in n["device_ids"][:1]}
    wanted = chip_ids | ({filter_device} if filter_device else set())
    if len(linked_ids) <= DEVICE_FILTER_MAX:
        wanted |= linked_ids
    devices = Device.query.filter(Device.id.in_(wanted)).all() if wanted else []
    devices_by_id = {d.id: d for d in devices}
    all_devices = sorted((d for d in devices if d.id in linked_ids), key=lambda d: ((d.hostname or "").lower(), d.id)) \
        if len(linked_ids) <= DEVICE_FILTER_MAX else []
    if filter_device and filter_device in devices_by_id and devices_by_id[filter_device] not in all_devices:
        all_devices.insert(0, devices_by_id[filter_device])

    # Tag chips: with many tags (one per client) only the most used ones, the rest through
    # the "More tags" box. The active tag is always shown.
    top_tags = sorted(t for t, _ in sorted(tag_counts.items(), key=lambda kv: (-kv[1], kv[0].lower()))[:TAG_CHIPS])
    if filter_tag and filter_tag not in top_tags:
        top_tags.insert(0, filter_tag)

    return render_template(
        "notes/index.html",
        notes=notes,
        pager=pager,
        search=search,
        sort=sort,
        folder=folder,
        folder_parts=folder.split("/") if folder else [],
        tree=tree,
        subfolders=subfolders,
        folder_total=len(sub_rows),
        note_count=len(entries),
        deep=deep,
        subtree_total=len(subtree),
        has_subfolders=any(p.startswith(prefix) and p != folder for p in folders),
        all_folders=folders,
        note_total=len(every),
        devices_by_id={i: devices_by_id[i] for i in chip_ids if i in devices_by_id},
        all_devices=all_devices,
        many_devices=len(linked_ids) > DEVICE_FILTER_MAX,
        top_tags=top_tags,
        all_tags=sorted(tag_counts, key=str.lower) if len(tag_counts) > len(top_tags) else [],
        filter_tag=filter_tag,
        filter_device=filter_device
    )

@notes_bp.route("/notes/<ref>")
@login_required
@readonly_required
def view_note(ref):
    entry = _note_or_404(ref)
    if ref != entry.id:     # an old link by file name: send it to the note's lasting address
        return redirect(url_for("notes.view_note", ref=entry.id))
    content = _note_text(entry.path)
    html = render_markdown(content)
    devices = (Device.query.filter(Device.id.in_(entry.device_ids)).order_by(Device.hostname).all()
               if entry.device_ids else [])
    return render_template("notes/view.html", note=entry, note_id=entry.id, filename=entry.filename,
                           folder_parts=entry.folder_parts, content=html, tags=entry.tags,
                           devices=devices, mtime=entry.mtime, word_count=len(content.split()))


@notes_bp.route("/notes/preview", methods=["POST"])
@login_required
@editor_required
def preview_note():
    """Renders the editor preview with exactly the same sanitiser as the note viewer."""
    return jsonify({"html": render_markdown(request.form.get("content", ""))})

@notes_bp.route("/notes/create", methods=["GET", "POST"])
@login_required
@editor_required
def create_note():
    if request.method == "POST":
        content = request.form.get("content", "")
        tags = request.form.get("tags", "").split(",")
        device_ids = request.form.getlist("devices")
        again = dict(filename=request.form.get("filename", ""), folder=request.form.get("folder", ""),
                     content=content, tags=request.form.get("tags", ""),
                     linked_device_ids=[int(d) for d in device_ids if d.isdigit()])

        try:
            folder, filename = _form_place()
            rel_path = join_path(folder, filename)
            note_path = get_note_path(rel_path)
        except ValueError as e:
            flash(str(e), "danger")
            return _edit_page(True, **again)

        note_id = None
        with note_index.notes_lock(NOTES_DIR):
            if not os.path.exists(note_path):
                os.makedirs(os.path.dirname(note_path), exist_ok=True)
                with open(note_path, "w", encoding="utf-8") as f:
                    f.write(content)
                note_id = note_index.new_id()
                save_metadata(rel_path, tags, device_ids, note_id=note_id)
        if note_id is None:
            where = f" in {folder}" if folder else ""
            flash(f"A note called '{filename[:-3]}' already exists{where}. Pick another title.", "danger")
            return _edit_page(True, **again)

        features.emit("note_saved", note_id, request.form, created=True)
        db.session.commit()
        audit.record("note.created", "note", note_id, filename[:-3], detail=f"In {folder}" if folder else None)
        flash(f"Note '{filename[:-3]}' created.", "success")
        return redirect(url_for("notes.view_note", ref=note_id))

    preselect = request.args.get("device_id", type=int)
    try:
        folder = note_index.normalize_folder(request.args.get("folder", ""), root=NOTES_DIR)
    except ValueError:
        folder = ""
    return _edit_page(True, folder=folder, linked_device_ids=[preselect] if preselect else [])

@notes_bp.route("/notes/edit/<ref>", methods=["GET", "POST"])
@login_required
@editor_required
def edit_note(ref):
    entry = _note_or_404(ref)
    if ref != entry.id and request.method == "GET":
        return redirect(url_for("notes.edit_note", ref=entry.id))

    if request.method == "POST":
        content = request.form.get("content", "")
        tags = request.form.get("tags", "").split(",")
        device_ids = request.form.getlist("devices")
        again = dict(filename=request.form.get("filename", entry.title), folder=request.form.get("folder", entry.folder),
                     content=content, tags=request.form.get("tags", ""),
                     linked_device_ids=[int(d) for d in device_ids if d.isdigit()],
                     edit_state=request.form.get(edit_state.FIELD))
        try:
            folder, filename = _form_place(entry.folder) if "filename" in request.form else (entry.folder, entry.filename)
            new_path = join_path(folder, filename)
            target = get_note_path(new_path)
        except ValueError as e:
            flash(str(e), "danger")
            return _edit_page(False, entry, **again)

        moved = new_path != entry.path
        taken = False
        with note_index.notes_lock(NOTES_DIR):
            entry = _note_or_404(ref)   # as it is now: someone may have moved or saved it
            state = _note_state(entry)
            moved = new_path != entry.path
            conflict = edit_state.changed(request.form, state)
            # Another note's file must never be overwritten (the same file under another case,
            # on a case-insensitive disk, is fine).
            taken = moved and os.path.exists(target) and not os.path.samefile(target, get_note_path(entry.path))
            if moved and not taken and not conflict:
                os.makedirs(os.path.dirname(target), exist_ok=True)
                os.replace(get_note_path(entry.path), target)
                old_meta = get_meta_path(entry.path)
                if os.path.exists(old_meta):
                    os.replace(old_meta, get_meta_path(new_path))
                _prune_empty(entry.folder)
            if not taken and not conflict:
                with open(target, "w", encoding="utf-8") as f:
                    f.write(content)
                save_metadata(new_path, tags, device_ids, note_id=entry.id)
        if conflict:
            flash(edit_state.message("note"), "danger")
            return _edit_page(False, entry, **{**again, "edit_state": state}), 409
        if taken:
            where = f" in {folder}" if folder else ""
            flash(f"A note called '{filename[:-3]}' already exists{where}. Pick another title or folder.", "danger")
            return _edit_page(False, entry, **again)

        features.emit("note_saved", entry.id, request.form, created=False)
        db.session.commit()
        audit.record("note.updated", "note", entry.id, filename[:-3])
        if moved:
            audit.record("note.moved", "note", entry.id, filename[:-3],
                         detail=f"From {entry.path[:-3]} to {new_path[:-3]}")
        flash("Note saved.", "success")
        return redirect(url_for("notes.view_note", ref=entry.id))

    return _edit_page(False, entry, filename=entry.title, folder=entry.folder,
                      content=_note_text(entry.path), tags=", ".join(entry.tags),
                      linked_device_ids=entry.device_ids, edit_state=_note_state(entry))

def _rename_problem(old, new, folders):
    """None when folder ``old`` can be renamed to ``new``, otherwise a message for people."""
    if new == old:
        return "That is already the folder's name."
    if not new:
        return "Give the folder a name."
    if new.lower().startswith(old.lower() + "/"):
        return "A folder cannot be moved into itself."
    deepest = max([p.count("/") - old.count("/") for p in folders if in_folder_path(p, old)] + [0])
    if new.count("/") + 1 + deepest > note_index.MAX_DEPTH:
        return f"Folders can go {note_index.MAX_DEPTH} levels deep at most, and this folder has subfolders."
    target = get_note_path(new)
    if os.path.exists(target) and not os.path.samefile(target, get_note_path(old)):
        return f"There is already a folder {new}. Pick another name."
    return None

def in_folder_path(path, folder):
    return path == folder or path.startswith(folder + "/")

@notes_bp.route("/notes/folder/rename", methods=["GET", "POST"])
@login_required
@editor_required
def rename_folder():
    """Rename or move a folder with everything in it. The notes keep their ids, so links,
    attachments and history stay with them, and the GitHub sync moves them too."""
    try:
        old = note_index.normalize_folder(request.values.get("folder", ""), root=NOTES_DIR)
    except ValueError:
        abort(404)
    folders = all_folders()
    if not old or old not in folders:
        abort(404)
    entries = note_entries()
    inside = [e for e in entries if in_folder(e, old)]
    new_value = request.form.get("new_folder", old) if request.method == "POST" else old

    if request.method == "POST":
        problem = None
        try:
            new = note_index.normalize_folder(new_value)
        except ValueError as e:
            new, problem = "", str(e)
        with note_index.notes_lock(NOTES_DIR):
            problem = problem or _rename_problem(old, new, folders)
            if not problem:
                target = get_note_path(new)
                os.makedirs(os.path.dirname(target), exist_ok=True)
                os.rename(get_note_path(old), target)
                _prune_empty(old.rpartition("/")[0])
        if problem:
            flash(problem, "danger")
        else:
            for e in inside:
                new_path = new + e.path[len(old):]
                audit.record("note.moved", "note", e.id, e.title,
                             detail=f"From {e.path[:-3]} to {new_path[:-3]} (folder renamed)")
            audit.record("note.folder_renamed", None, None, new,
                         detail=f"From {old} to {new}, {len(inside)} note{'s' if len(inside) != 1 else ''}")
            flash(f"Folder renamed to {new}.", "success")
            return redirect(url_for("notes.list_notes", folder=new))

    return render_template("notes/rename_folder.html", folder=old, new_folder=new_value,
                           folder_parts=old.split("/"), note_count=len(inside), all_folders=folders)

@notes_bp.route("/notes/delete/<ref>", methods=["POST"])
@login_required
@admin_required
def delete_note(ref):
    entry = find_note(ref)
    if entry is None:
        flash("That note does not exist.", "danger")
        return redirect(url_for("notes.list_notes"))
    with note_index.notes_lock(NOTES_DIR):
        for path in (get_note_path(entry.path), get_meta_path(entry.path)):
            if os.path.exists(path):
                os.remove(path)
        _prune_empty(entry.folder)
    features.emit("note_deleted", entry.id)
    db.session.commit()
    audit.record("note.deleted", "note", entry.id, entry.title)
    flash(f"Note '{entry.title}' deleted.", "success")
    return redirect(url_for("notes.list_notes", folder=entry.folder or None))
