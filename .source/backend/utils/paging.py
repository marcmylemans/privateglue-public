"""Paging and search for the long lists (credentials, devices, notes).

The lists used to send every row to the browser and filter there. With thousands of rows
that took seconds (tens of seconds for credentials), so the server now sends one page at a
time and does the search itself.

    page = paging.paginate(query, request.args)
    page.items, page.total, page.page, page.pages, page.first, page.last

Templates build links with ``page_url(page=3)``: the current address with those arguments
changed, every other filter kept. ``None`` drops an argument.
"""
from flask import request, url_for
from sqlalchemy import func, or_

from backend.utils.sqltext import fold

PAGE_SIZES = (25, 50, 100, 200)
DEFAULT_PAGE_SIZE = 50
MAX_SEARCH = 200


class Page:
    def __init__(self, items, page, per_page, total):
        self.items = items
        self.page = page
        self.per_page = per_page
        self.total = total
        self.pages = max(1, -(-total // per_page))
        self.first = (page - 1) * per_page + 1 if total else 0
        self.last = min(page * per_page, total)

    @property
    def has_prev(self):
        return self.page > 1

    @property
    def has_next(self):
        return self.page < self.pages

    def numbers(self, around=2):
        """Page numbers to show as links, with None where a gap goes: 1 … 4 5 6 … 20."""
        keep = {1, self.pages} | set(range(self.page - around, self.page + around + 1))
        out, previous = [], 0
        for number in sorted(n for n in keep if 1 <= n <= self.pages):
            if number - previous > 1:
                out.append(None)
            out.append(number)
            previous = number
        return out


def page_size(args):
    size = args.get("per_page", type=int)
    return size if size in PAGE_SIZES else DEFAULT_PAGE_SIZE


def search_text(args):
    """The search box value, trimmed. Empty string when there is none."""
    return (args.get("q") or "").strip()[:MAX_SEARCH]


def like(column, text):
    """A "contains" match that ignores case and accents, and treats % and _ in the text literally."""
    escaped = fold(text).replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return func.pg_fold(column).like(f"%{escaped}%", escape="\\")


def matches_any(columns, text):
    return or_(*(like(column, text) for column in columns))


def paginate(query, args):
    """One page of an ordered query. A page past the end shows the last page."""
    per_page = page_size(args)
    total = query.order_by(None).count()
    pages = max(1, -(-total // per_page))
    page = min(max(args.get("page", 1, type=int) or 1, 1), pages)
    items = query.limit(per_page).offset((page - 1) * per_page).all() if total else []
    return Page(items, page, per_page, total)


def paginate_list(items, args):
    """One page of an already sorted Python list (for lists that don't come from the database,
    such as notes). A page past the end shows the last page."""
    per_page = page_size(args)
    total = len(items)
    pages = max(1, -(-total // per_page))
    page = min(max(args.get("page", 1, type=int) or 1, 1), pages)
    return Page(items[(page - 1) * per_page:page * per_page], page, per_page, total)


def ids_on_page(model, wanted_id):
    """Ids of the ``model`` rows this request has loaded so far, plus ``wanted_id``.

    A feature that labels rows in a list (tags, password age) is asked one row at a time by
    the template. Loading its whole table for that read 15,000 rows to label 50, and a
    query per row is slow too. The rows on the page are already in the database session,
    so one ``WHERE id IN (...)`` for those covers the page in a single query."""
    from backend.extensions import db

    ids = {wanted_id}
    for obj in list(db.session.identity_map.values()):
        if isinstance(obj, model):
            obj_id = obj.__dict__.get("id")  # never trigger a load from here
            if obj_id is not None:
                ids.add(obj_id)
    return ids


def in_chunks(ids, size=500):
    """``ids`` in sorted slices, to keep each ``IN (...)`` well under SQLite's limit."""
    ordered = sorted(ids)
    for start in range(0, len(ordered), size):
        yield ordered[start:start + size]


def page_url(**changes):
    """The current page's address with some arguments changed. Changing anything but the
    page itself starts again at page 1."""
    args = request.args.to_dict(flat=True)
    if "page" not in changes:
        args.pop("page", None)
    for key, value in changes.items():
        if value is None or value == "":
            args.pop(key, None)
        else:
            args[key] = value
    if str(args.get("page")) == "1":
        args.pop("page")
    if str(args.get("per_page")) == str(DEFAULT_PAGE_SIZE):
        args.pop("per_page")
    return url_for(request.endpoint, **(request.view_args or {}), **args)


def init_app(app):
    app.jinja_env.globals["page_url"] = page_url
    app.jinja_env.globals["PAGE_SIZES"] = PAGE_SIZES
