"""Search and sort text the way people read it, inside SQLite.

SQLite only ignores case for the letters a to z and sorts text character by character. So a
search for "école" missed "ÉCOLE-NAS", and dev-10 came before dev-2. Two small functions
are added to every SQLite connection, next to the ones SQLite has itself:

    pg_fold(text)      lower case and without accents, for searching
    pg_sort_key(text)  the same, with every number padded, for sorting names and IP addresses

Use them through ``backend.utils.paging.like()`` and ``sort_key()`` below.
"""
import re
import sqlite3
import unicodedata

from sqlalchemy import event, func
from sqlalchemy.engine import Engine

_NUMBER = re.compile(r"\d+")
_PAD = 12


def fold(text):
    """"ÉCOLE" and "école" both become "ecole". None stays None."""
    if text is None:
        return None
    text = str(text)
    if text.isascii():
        return text.lower()
    apart = unicodedata.normalize("NFKD", text)
    return "".join(c for c in apart if not unicodedata.combining(c)).casefold()


def natural_key(text):
    """A text whose plain order is the natural one: dev-2 before dev-10, .9 before .100."""
    if text is None:
        return None
    return _NUMBER.sub(lambda m: m.group().zfill(_PAD), fold(text))


def sort_key(column):
    """``column`` as something to sort on: ``query.order_by(sort_key(Device.hostname))``."""
    return func.pg_sort_key(column)


@event.listens_for(Engine, "connect")
def _add_functions(connection, _record):
    if isinstance(connection, sqlite3.Connection):
        connection.create_function("pg_fold", 1, fold, deterministic=True)
        connection.create_function("pg_sort_key", 1, natural_key, deterministic=True)
