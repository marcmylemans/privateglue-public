"""Notifications: tell people when a date to watch runs out or a password is due, by email,
ntfy or a webhook, and optionally about security events.

* ``models.py``: the tables (channels, settings, followed dates, the message queue).
* ``engine.py``: what is due, the queue, the digest, the retries; ``periodic()`` runs it.
* ``messages.py``: what a message says. Never a password, code, key or token.
* ``channels.py``: SMTP, ntfy and webhook sending, with plain error messages.
* ``targets.py``: ``NOTIFICATION_TARGETS=public`` refuses internal addresses.
* ``routes.py``: the admin page under Administration, Notifications.

Data comes from the dates and password_age features, through ``features.get``. When one of
them is not installed, the other still works.
"""
from flask import current_app

from backend.extensions import db
from backend.features import Feature

from . import engine
from .models import (NotificationChannel, NotificationItem, NotificationLimit,  # noqa: F401  (registers the tables)
                     NotificationMessage, NotificationSetting, NotificationSignal)
from .routes import bp


class Notifications(Feature):
    key = "notifications"
    name = "Notifications"
    order = 85
    blueprint = bp

    def periodic(self, app):
        engine.periodic(app)

    def audit_record(self, event):
        app = current_app._get_current_object()
        if app.config.get("DEMO_MODE"):
            return
        try:
            if engine.security_event(event):
                engine.send_soon(app)
        except Exception as exc:
            db.session.rollback()
            if app.testing:
                raise
            print(f"[notifications] could not handle an event: {type(exc).__name__}")


FEATURE = Notifications()
