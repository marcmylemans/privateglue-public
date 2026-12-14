"""Tables of the notifications feature. All new tables, created by themselves at start-up.

Times are naive UTC, like the rest of the app.
"""
import json

from backend.extensions import db
from backend.utils.encryption import fernet


class NotificationChannel(db.Model):
    """One row per channel ("email", "ntfy", "webhook")."""
    __tablename__ = "notification_channel"

    kind = db.Column(db.String(20), primary_key=True)
    enabled = db.Column(db.Boolean, nullable=False, default=False)
    mode = db.Column(db.String(10), nullable=False, default="digest")  # "digest" or "item"
    settings_json = db.Column(db.Text, nullable=False, default="{}")
    _secrets = db.Column("secrets", db.LargeBinary, nullable=True)  # Fernet-encrypted JSON
    # The server-local day whose digest was handled (sent, or nothing to send).
    digest_done_on = db.Column(db.Date, nullable=True)
    last_error = db.Column(db.String(300), nullable=True)
    last_error_at = db.Column(db.DateTime, nullable=True)

    @property
    def settings(self):
        try:
            return json.loads(self.settings_json or "{}")
        except ValueError:
            return {}

    @settings.setter
    def settings(self, value):
        self.settings_json = json.dumps(value or {})

    @property
    def secrets(self):
        if not self._secrets:
            return {}
        try:
            return json.loads(fernet.decrypt(self._secrets).decode())
        except Exception:
            return {}  # lost key: behave as "nothing saved" so the admin can enter it again

    @secrets.setter
    def secrets(self, value):
        value = {k: v for k, v in (value or {}).items() if v}
        self._secrets = fernet.encrypt(json.dumps(value).encode()) if value else None


class NotificationSetting(db.Model):
    """One row (id 1): what to send, the digest time, the app's address, and the claim that
    lets only one worker look for new work at a time."""
    __tablename__ = "notification_setting"

    id = db.Column(db.Integer, primary_key=True)
    base_url = db.Column(db.String(300), nullable=True)
    digest_time = db.Column(db.String(5), nullable=False, default="08:00")  # server time, HH:MM
    send_dates = db.Column(db.Boolean, nullable=False, default=True)
    send_passwords = db.Column(db.Boolean, nullable=False, default=True)
    sec_failed_sign_ins = db.Column(db.Boolean, nullable=False, default=False)
    sec_new_admin = db.Column(db.Boolean, nullable=False, default=False)
    sec_two_factor_off = db.Column(db.Boolean, nullable=False, default=False)
    run_until = db.Column(db.DateTime, nullable=True)


class NotificationItem(db.Model):
    """A date to watch, as this feature knows it.

    The dates feature replaces a device's rows every time the device form is saved, so its
    row ids change. This table keeps one stable id per date (``date:<id>`` in messages) and
    follows the date across those saves by device, kind and label.
    """
    __tablename__ = "notification_item"

    id = db.Column(db.Integer, primary_key=True)
    source = db.Column(db.String(10), nullable=False, default="date")
    ref_id = db.Column(db.Integer, nullable=True, index=True)  # the dates feature's current row id
    device_id = db.Column(db.Integer, nullable=True, index=True)
    kind = db.Column(db.String(20), nullable=True)
    label = db.Column(db.String(120), nullable=True)
    due_on = db.Column(db.Date, nullable=True)
    active = db.Column(db.Boolean, nullable=False, default=True)


class NotificationMessage(db.Model):
    """Everything this feature sent or will send: the queue, the "sent once" record and the
    "Recently sent" list in one table.

    ``slot`` makes "once" hold, also with two workers: (channel, item, level, slot) is unique,
    so the second insert of the same reminder fails and nothing is sent twice. For a reminder
    the slot is its due date, so a date that moves gets its reminders again.
    """
    __tablename__ = "notification_message"
    __table_args__ = (
        db.UniqueConstraint("channel", "item_key", "level", "slot", name="uq_notification_once"),
        db.Index("ix_notification_message_status", "status", "next_attempt_at"),
    )

    id = db.Column(db.Integer, primary_key=True)
    channel = db.Column(db.String(20), nullable=False)
    item_key = db.Column(db.String(80), nullable=False, index=True)  # "date:3", "password:4", "security:...", "digest", "test"
    event = db.Column(db.String(20), nullable=False)  # due, expired, resolved, security, test, digest
    level = db.Column(db.String(20), nullable=False)  # "30", "7", "1", "0", "resolved", ...
    slot = db.Column(db.String(40), nullable=False)
    payload_json = db.Column(db.Text, nullable=False, default="{}")  # what the message says; never a secret
    # held: waits for the digest; pending: to send; sending: claimed by a worker;
    # sent; failed: gave up; included: went out inside digest ``digest_id``; skipped.
    status = db.Column(db.String(10), nullable=False, default="pending")
    digest_id = db.Column(db.Integer, nullable=True, index=True)
    attempts = db.Column(db.Integer, nullable=False, default=0)
    next_attempt_at = db.Column(db.DateTime, nullable=True)
    claimed_at = db.Column(db.DateTime, nullable=True)
    created_at = db.Column(db.DateTime, nullable=False)
    sent_at = db.Column(db.DateTime, nullable=True)
    last_error = db.Column(db.String(300), nullable=True)

    @property
    def payload(self):
        try:
            return json.loads(self.payload_json or "{}")
        except ValueError:
            return {}


class NotificationLimit(db.Model):
    """When a security message of one kind last went out, for the rate limit."""
    __tablename__ = "notification_limit"

    kind = db.Column(db.String(40), primary_key=True)
    last_at = db.Column(db.DateTime, nullable=True)


class NotificationSignal(db.Model):
    """Failed sign-ins of the last hour, to count them per username and per address."""
    __tablename__ = "notification_signal"

    id = db.Column(db.Integer, primary_key=True)
    at = db.Column(db.DateTime, nullable=False, index=True)
    username = db.Column(db.String(80), nullable=True, index=True)
    ip = db.Column(db.String(45), nullable=True, index=True)
