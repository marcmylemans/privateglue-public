"""Tags on credentials, the same way notes have them.

A credential gets a few short labels ("proxmox", "homelab"). They show as chips on the
credential page and in the list, and the list can be narrowed to one tag with ?tag=<name>.
Tags are not secret: they are plain text in their own table, linked by credential id.
"""
from flask import has_request_context, request, url_for

from backend.extensions import db
from backend.features import Feature
from backend.models.credentials import Credential

MAX_LENGTH = 40
MAX_PER_CREDENTIAL = 10
FIELD = "tags_names"


class CredentialTag(db.Model):
    __tablename__ = "credential_tag"
    __table_args__ = (db.UniqueConstraint("credential_id", "name", name="uq_credential_tag"),)

    id = db.Column(db.Integer, primary_key=True)
    credential_id = db.Column(db.Integer, db.ForeignKey("credential.id"), index=True, nullable=False)
    name = db.Column(db.String(MAX_LENGTH), nullable=False, index=True)


def clean_name(raw):
    """One tag as it is stored: printable, single spaces, trimmed, lower case, at most 40
    characters. Returns "" when nothing is left."""
    text = "".join(ch for ch in str(raw or "") if ch.isprintable() or ch.isspace())
    text = " ".join(text.split()).lower()
    return text[:MAX_LENGTH].strip()


def clean_tags(raw):
    """The comma separated text from the form, as a list of clean tags in the order typed.
    Empty ones and repeats are dropped and only the first ten are kept, silently, like the
    note form does."""
    out = []
    for part in str(raw or "").split(","):
        name = clean_name(part)
        if name and name not in out:
            out.append(name)
        if len(out) >= MAX_PER_CREDENTIAL:
            break
    return out


#: More tags than this and the list toolbar shows only the most used ones, with a box to
#: find the rest (an MSP with one tag per client can have hundreds).
TOOLBAR_TAGS = 10
#: Suggestions shown under the Tags field on the form. The rest appear as you type.
FORM_SUGGESTIONS = 12
#: At most this many tag names are sent to the browser for the type-to-find lists.
KNOWN_LIMIT = 5000


def _per_request():
    """A dict that lives as long as the current request (or a throw-away one outside a
    request). Not ``g``: that lives as long as the app context, which can be longer."""
    if not has_request_context():
        return {}
    return request.environ.setdefault("privateglue.tags", {})


class Tags(Feature):
    key = "tags"
    name = "Tags"
    order = 50

    # --- helpers for the templates ---------------------------------------------------------
    def _by_credential(self, credential_id):
        """{credential id: [tag, ...]} for the credentials this request shows. The first
        question loads the tags of every credential already loaded for the page in one
        query (see paging.ids_on_page); the whole table is never read."""
        from backend.utils import paging
        cache = _per_request().setdefault("by_credential", {})
        if credential_id not in cache:
            wanted = {i for i in paging.ids_on_page(Credential, credential_id) if i not in cache}
            for i in wanted:
                cache[i] = []
            for chunk in paging.in_chunks(wanted):
                rows = (db.session.query(CredentialTag.credential_id, CredentialTag.name)
                        .filter(CredentialTag.credential_id.in_(chunk)).order_by(CredentialTag.id))
                for cid, name in rows:
                    cache[cid].append(name)
        return cache

    def for_credential(self, credential):
        if credential is None or not getattr(credential, "id", None):
            return []
        return list(self._by_credential(credential.id).get(credential.id, []))

    def all_tags(self):
        """Every tag in use on a credential, sorted, each once."""
        store = _per_request()
        if "all" not in store:
            store["all"] = sorted(name for (name,) in db.session.query(CredentialTag.name).distinct())
        return list(store["all"])

    def by_use(self, limit=KNOWN_LIMIT):
        """Tag names, most used first (then by name). Feeds the suggestions on the form and
        the "find a tag" box above the list."""
        store = _per_request()
        if "by_use" not in store:
            count = db.func.count(CredentialTag.id)
            store["by_use"] = [name for (name,) in db.session.query(CredentialTag.name)
                               .group_by(CredentialTag.name).order_by(count.desc(), CredentialTag.name)
                               .limit(KNOWN_LIMIT)]
        return list(store["by_use"][:limit])

    def form_suggestions(self, current=()):
        """(the chips under the Tags field, every other known tag for type-to-find). The
        chips are the most used tags the credential does not have yet; the browser swaps
        them for matching tags while you type (the "Tags fields" part of static/js/privateglue.js)."""
        have = set(current)
        known = [t for t in self.by_use() if t not in have]
        return known[:FORM_SUGGESTIONS], known

    def toolbar_tags(self, limit=TOOLBAR_TAGS):
        """The tag chips above the credential list: every tag, or with many tags (an MSP
        with one per client) the most used ones, in name order. Returns (names, how many
        were left out). The tag the list is filtered on is always among them."""
        known = self.all_tags()
        if len(known) <= limit:
            return known, 0
        top = self.by_use(limit)
        active = self.active_filter()
        if active and active.get("applied") and active["name"] not in top:
            top.append(active["name"])
        return sorted(top), len(known) - len(top)

    def active_filter(self):
        """The tag the list is narrowed to: {"name": ..., "applied": bool}, or None.
        "applied" is False when no credential has that tag; the list then shows everything
        (see credential_query)."""
        return _per_request().get("filter")

    def list_url(self, tag=None):
        """The credential list filtered on ``tag`` (None for all tags), keeping a device
        filter that is already active."""
        device_id = request.args.get("device_id", type=int) if has_request_context() else None
        return url_for("credentials.list_credentials", tag=tag or None, device_id=device_id or None)

    # --- hooks -----------------------------------------------------------------------------
    def credential_saved(self, credential, form, created, password_changed, old_password):
        if FIELD not in form:
            return  # not saved from the form that has the tags field: leave them alone
        CredentialTag.query.filter_by(credential_id=credential.id).delete(synchronize_session=False)
        for name in clean_tags(form.get(FIELD)):
            db.session.add(CredentialTag(credential_id=credential.id, name=name))
        _per_request().pop("by_credential", None)
        _per_request().pop("all", None)
        _per_request().pop("by_use", None)

    def credential_deleted(self, credential):
        CredentialTag.query.filter_by(credential_id=credential.id).delete(synchronize_session=False)
        _per_request().pop("by_credential", None)
        _per_request().pop("all", None)
        _per_request().pop("by_use", None)

    def credential_query(self, query, args):
        name = clean_name(args.get("tag"))
        if not name:
            return query
        tagged = db.session.query(CredentialTag.credential_id).filter(CredentialTag.name == name)
        narrowed = query.filter(Credential.id.in_(tagged))
        # The list page shows "No credentials yet" when the list comes back empty, with no
        # way back. So a tag nothing has (an old link, or a tag on credentials of another
        # device) leaves the list as it is, and the toolbar says so.
        applied = narrowed.first() is not None
        _per_request()["filter"] = {"name": name, "applied": applied}
        return narrowed if applied else query

    def credential_search(self, text):
        """"#proxmox" or "proxmox" finds credentials with a tag that contains the text."""
        from backend.utils.paging import like
        name = text.lstrip("#").strip()
        if not name:
            return None
        tagged = db.session.query(CredentialTag.credential_id).filter(like(CredentialTag.name, name))
        return Credential.id.in_(tagged)


FEATURE = Tags()
