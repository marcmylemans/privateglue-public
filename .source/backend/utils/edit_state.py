"""Notice that two people edit the same thing at the same time.

An edit form carries ``edit_state``: a short code for the item as it was when the form was
opened. When the code no longer matches at the moment of saving, someone else saved in
between. The save is then refused and the form comes back with what was typed, so nobody's
work disappears without a word. Saving that form again is a choice to replace the other
version.

A post without the field (a script, a form opened before an update) is not checked.
"""
import hashlib

FIELD = "edit_state"


def code(*values):
    digest = hashlib.sha256()
    for value in values:
        if not isinstance(value, bytes):
            value = repr(value).encode("utf-8")
        digest.update(len(value).to_bytes(8, "big") + value)
    return digest.hexdigest()[:32]


def of_row(row, *extra):
    """For a device or credential: every column as stored, plus ``extra``. ``revision``
    goes up with every save, so a change in a tag or an extra field counts too."""
    return code(*(getattr(row, attribute.key) for attribute in type(row).__mapper__.column_attrs), *extra)


def changed(form, current):
    """True when the form was opened on another version than ``current``."""
    opened = form.get(FIELD)
    return bool(opened) and opened != current


def message(kind):
    return (f"Someone else changed this {kind} while you were editing it. Nothing was saved yet. "
            f"What you typed is still below. Open the {kind} in another tab to see their version. "
            "Saving now replaces it with yours.")
