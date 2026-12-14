"""Gunicorn access log that leaves one-time tokens out.

A hosted instance's first admin sets a password with a link like /setup/<token>. The default
access log writes the full request line and the Referer, so that token would sit in the
container log until the link is used or expires. This logger writes /setup/[hidden] instead.

Used with: gunicorn --logger-class backend.utils.access_log.RedactingLogger ...
"""
import re

from gunicorn.glogging import Logger

_SETUP = re.compile(r"(/setup/)[^\s?/\"]+")


def redact(text):
    """Hide the token in any /setup/<token> path."""
    if not isinstance(text, str):
        return text
    return _SETUP.sub(r"\1[hidden]", text)


class RedactingLogger(Logger):
    def atoms(self, resp, req, environ, request_time):
        # Every atom, not only the request line: a custom format can also print the
        # Referer header or environ values like RAW_URI, which hold the same token.
        atoms = super().atoms(resp, req, environ, request_time)
        return {key: redact(value) for key, value in atoms.items()}
