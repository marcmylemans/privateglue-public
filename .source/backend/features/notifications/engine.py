"""Deciding what to send, and sending it.

``periodic()`` runs about once a minute in every worker:

1. One worker claims the run (an atomic UPDATE on the settings row, like an integration sync
   is claimed), follows the dates to watch and the password reminders, and queues what
   crossed a threshold. The queue table has a unique key per channel, item, threshold and
   due date, so a reminder is queued once, even if two workers did get here together.
2. Digests that are due (the admin's time of day has passed and today's is not done yet)
   are put together, claimed with another atomic UPDATE.
3. Every worker may send: each message is claimed (pending to sending) before it goes out,
   so it goes out once. A failed send is tried again later, with growing waits, and given
   up after ``MAX_ATTEMPTS``.
"""
import importlib
import json
import threading
import time
from datetime import datetime, timedelta, timezone

from sqlalchemy import or_, update
from sqlalchemy.exc import IntegrityError

from backend import features
from backend.extensions import db

from . import channels as channel_mod
from . import messages
from .models import (NotificationChannel, NotificationItem, NotificationLimit, NotificationMessage,
                     NotificationSetting, NotificationSignal)

LEVELS = (30, 7, 1, 0)
#: An "expired" message is still sent when PrivateGlue comes back within this many days
#: after the date (it was off on the day). Older ones are not news: nothing is sent, so
#: turning the feature on does not announce every date that ran out years ago.
CATCH_UP_DAYS = 7
RUN_CLAIM = timedelta(minutes=5)
SENDING_STALE = timedelta(minutes=10)
MAX_SENDS_PER_TICK = 20
SEND_BUDGET_SECONDS = 30
BACKOFF_MINUTES = (1, 5, 15, 60, 180)
MAX_ATTEMPTS = len(BACKOFF_MINUTES) + 1
RECENT = 20

FAILED_SIGN_INS = 5
FAILED_WINDOW = timedelta(minutes=10)
FAILED_GAP = timedelta(minutes=30)      # at most one "failed sign-ins" message per 30 minutes
OTHER_SECURITY_PER_HOUR = 10           # new admin, two-factor off: at most 10 per hour each

SECURITY_KINDS = {
    "failed_sign_ins": ("sec_failed_sign_ins", "Repeated failed sign-ins",
                        f"{FAILED_SIGN_INS} failed sign-ins for one user name or from one address within 10 minutes."),
    "new_admin": ("sec_new_admin", "A new administrator", "An account is created as administrator, or made one."),
    "two_factor_off": ("sec_two_factor_off", "Two-factor sign-in turned off",
                       "Someone turns off their two-factor sign-in, or an admin resets it."),
}


# --- time (one place, so tests can move it) -----------------------------------------------------

def utcnow():
    return datetime.now(timezone.utc)


def _naive(value):
    return value.astimezone(timezone.utc).replace(tzinfo=None)


def local_today(now):
    return now.astimezone().date()


# --- settings ---------------------------------------------------------------------------------

def settings_row():
    row = db.session.get(NotificationSetting, 1)
    if row is None:
        row = NotificationSetting(id=1, digest_time="08:00")
        db.session.add(row)
        db.session.flush()
    return row


def channel_row(kind):
    row = db.session.get(NotificationChannel, kind)
    if row is None:
        row = NotificationChannel(kind=kind, enabled=False,
                                  mode=channel_mod.CHANNELS[kind]["default_mode"], settings_json="{}")
        db.session.add(row)
        db.session.flush()
    return row


def enabled_channels():
    return {row.kind: row for row in NotificationChannel.query.filter_by(enabled=True).all()
            if row.kind in channel_mod.CHANNELS}


def digest_time(row):
    try:
        hours, minutes = (int(x) for x in (row.digest_time or "08:00").split(":"))
        return hours, minutes
    except ValueError:
        return 8, 0


# --- claims -----------------------------------------------------------------------------------

def claim_run(now):
    """Only one worker looks for new work at a time. False when another one is busy."""
    settings_row()
    db.session.commit()
    stamp = _naive(now)
    result = db.session.execute(
        update(NotificationSetting).where(NotificationSetting.id == 1)
        .where(or_(NotificationSetting.run_until.is_(None), NotificationSetting.run_until < stamp))
        .values(run_until=stamp + RUN_CLAIM))
    db.session.commit()
    return result.rowcount == 1


def release_run():
    db.session.execute(update(NotificationSetting).where(NotificationSetting.id == 1).values(run_until=None))
    db.session.commit()


def queue(channel, item_key, event, level, slot, payload, status, now):
    """Insert one message unless the same one exists. True when this call added it."""
    exists = NotificationMessage.query.filter_by(channel=channel, item_key=item_key,
                                                 level=str(level), slot=str(slot)).first()
    if exists is not None:
        return False
    db.session.add(NotificationMessage(
        channel=channel, item_key=item_key, event=event, level=str(level), slot=str(slot),
        payload_json=messages.to_json(payload), status=status, created_at=_naive(now),
        next_attempt_at=_naive(now)))
    try:
        db.session.commit()
        return True
    except IntegrityError:  # another worker was first: fine, it is queued once
        db.session.rollback()
        return False


# --- what is due --------------------------------------------------------------------------------

def level_for_days(days):
    """The threshold a date has reached: 30, 7, 1 or 0 (the day itself), else None."""
    if days is None or days > LEVELS[0]:
        return None
    for level in reversed(LEVELS):  # 0, 1, 7, 30
        if days <= level:
            return level
    return None


def _norm(label):
    return " ".join((label or "").split()).lower()


def follow_dates():
    """Match the dates feature's rows to our stable items. Returns [(item, row, device)], or
    None when the dates feature is not installed."""
    feature = features.get("dates")
    if feature is None:
        return None
    module = importlib.import_module(type(feature).__module__)
    from backend.models.devices import Device

    rows = (db.session.query(module.DeviceDate, Device)
            .join(Device, Device.id == module.DeviceDate.device_id)
            .order_by(module.DeviceDate.id).all())
    items = NotificationItem.query.filter_by(source="date", active=True).order_by(NotificationItem.id).all()
    free = {item.id: item for item in items}
    matched = []

    def ident(obj):
        return (obj.device_id, obj.kind, _norm(obj.label))

    def take(test):
        nonlocal rows
        rest = []
        for row, device in rows:
            found = next((i for i in free.values() if test(i, row)), None)
            if found is None:
                rest.append((row, device))
                continue
            free.pop(found.id)
            matched.append((found, row, device))
        rows = rest

    take(lambda i, r: i.ref_id == r.id and ident(i) == ident(r))
    take(lambda i, r: ident(i) == ident(r) and i.due_on == r.due_on)
    take(lambda i, r: ident(i) == ident(r))
    for row, device in rows:
        item = NotificationItem(source="date", active=True)
        db.session.add(item)
        matched.append((item, row, device))
    for item in free.values():
        item.active = False
    for item, row, _ in matched:
        item.ref_id, item.device_id, item.kind = row.id, row.device_id, row.kind
        item.label, item.due_on = row.label, row.due_on
    db.session.commit()
    return [(item, row, device, module) for item, row, device in matched]


def due_dates(today):
    """[(key, level or None, payload, due_on, still_due)] for every date to watch."""
    found = follow_dates()
    if found is None:
        return None
    out = []
    for item, row, device, module in found:
        days = (row.due_on - today).days
        level = level_for_days(days)
        if level == 0 and days < -CATCH_UP_DAYS:
            level = None  # long gone before we saw it: still due, but not news
        event = "expired" if level == 0 else "due"
        payload = messages.date_payload(item.id, event, level, row.kind, module.kind_label(row.kind),
                                        row.label or module.kind_label(row.kind), device.id,
                                        device.hostname, row.due_on)
        out.append((f"date:{item.id}", level, payload, row.due_on, days <= LEVELS[0]))
    return out


def due_passwords(now):
    """The same for passwords: one message on the day a password becomes due."""
    feature = features.get("password_age")
    if feature is None:
        return None
    module = importlib.import_module(type(feature).__module__)
    from backend.models.credentials import Credential

    due_ids = set(feature.due_ids(now))
    if not due_ids:
        return []
    rows = module.PasswordAge.query.filter(module.PasswordAge.credential_id.in_(due_ids)).all()
    titles = {c.id: c.title for c in Credential.query.filter(Credential.id.in_(due_ids))}
    out = []
    for row in rows:
        when = module.due_at(row)
        if when is None or row.credential_id not in titles:
            continue
        level = 0 if now - when <= timedelta(days=CATCH_UP_DAYS) else None
        payload = messages.password_payload(row.credential_id, "due", titles[row.credential_id], when.date())
        out.append((f"password:{row.credential_id}", level, payload, when.date(), True))
    return out


def _open_items(channel):
    """{item key: latest message} of items that were announced on a channel and not
    resolved since."""
    rows = (NotificationMessage.query.filter_by(channel=channel)
            .filter(or_(NotificationMessage.item_key.like("date:%"), NotificationMessage.item_key.like("password:%")))
            .order_by(NotificationMessage.id).all())
    latest = {}
    for row in rows:
        latest[row.item_key] = row
    return {k: v for k, v in latest.items() if v.event in ("due", "expired")}


def find_work(now):
    """Queue what crossed a threshold, and "resolved" messages for the webhook. Returns the
    keys that are due now (None for a source that is not installed)."""
    active = enabled_channels()
    s = settings_row()
    today = local_today(now)
    # A source that is turned off, or not installed, is None: nothing about it is queued,
    # and its open items are not "resolved" just because we did not look.
    dates = due_dates(today) if s.send_dates else None
    passwords = due_passwords(now) if s.send_passwords else None
    current = (dates or []) + (passwords or [])
    still_due = {key for key, _, _, _, due in current if due}

    for kind, ch in active.items():
        status = "held" if ch.mode == "digest" else "pending"
        for key, level, payload, due_on, _ in current:
            if level is None:
                continue
            queue(kind, key, payload["event"], level, due_on.isoformat(), payload, status, now)
        if kind == "webhook":
            known = {"date": dates is not None, "password": passwords is not None}
            for key, last in _open_items(kind).items():
                source = key.split(":", 1)[0]
                if key in still_due or not known.get(source, False):
                    continue
                payload = dict(last.payload)
                payload["event"] = "resolved"
                queue(kind, key, "resolved", "resolved", last.slot, payload, status, now)
    return still_due, {"date": dates is not None, "password": passwords is not None}


def build_digests(now, still_due=None, known=None):
    """Put together today's digest per channel once the chosen time has passed."""
    s = settings_row()
    hours, minutes = digest_time(s)
    local = now.astimezone()
    if (local.hour, local.minute) < (hours, minutes):
        return
    today = local.date()
    for kind, ch in enabled_channels().items():
        if ch.digest_done_on is not None and ch.digest_done_on >= today:
            continue
        result = db.session.execute(
            update(NotificationChannel).where(NotificationChannel.kind == kind)
            .where(or_(NotificationChannel.digest_done_on.is_(None), NotificationChannel.digest_done_on < today))
            .values(digest_done_on=today))
        db.session.commit()
        if result.rowcount != 1:
            continue
        held = (NotificationMessage.query.filter_by(channel=kind, status="held")
                .order_by(NotificationMessage.id).all())
        keep = []
        for row in held:
            source = row.item_key.split(":", 1)[0]
            if (row.event != "resolved" and still_due is not None and (known or {}).get(source)
                    and row.item_key not in still_due):
                row.status = "skipped"  # no longer due by now: nothing to say
            else:
                keep.append(row)
        db.session.commit()
        if not keep:
            continue
        payload = {"items": [row.id for row in keep]}
        if not queue(kind, "digest", "digest", "digest", today.isoformat(), payload, "pending", now):
            continue
        digest = NotificationMessage.query.filter_by(channel=kind, item_key="digest", slot=today.isoformat()).first()
        for row in keep:
            row.status, row.digest_id = "included", digest.id
        db.session.commit()


# --- sending ------------------------------------------------------------------------------------

def render(message, now, base_url):
    if message.event == "digest":
        rows = (NotificationMessage.query.filter_by(digest_id=message.id)
                .order_by(NotificationMessage.id).all())
        latest = {}
        for row in rows:  # one line per item, the newest news about it
            latest.pop(row.item_key, None)
            latest[row.item_key] = row.payload
        return messages.render_digest(list(latest.values()), now, base_url)
    return messages.render_one(message.payload, now, base_url)


def _claim_message(message_id, now):
    result = db.session.execute(
        update(NotificationMessage).where(NotificationMessage.id == message_id)
        .where(NotificationMessage.status == "pending")
        .values(status="sending", claimed_at=_naive(now)))
    db.session.commit()
    return result.rowcount == 1


def deliver(message, ch, now):
    """Send one claimed message and record the outcome. Never raises."""
    base_url = settings_row().base_url
    try:
        rendered = render(message, now, base_url)
        channel_mod.send(ch.kind, ch.settings, ch.secrets, rendered)
        error = None
    except channel_mod.SendError as exc:
        error = str(exc)
    except Exception as exc:  # a bug must not stop the loop
        error = f"Unexpected error: {type(exc).__name__}."
    stamp = _naive(now)
    message.attempts = (message.attempts or 0) + 1
    if error is None:
        message.status, message.sent_at, message.last_error = "sent", stamp, None
        ch.last_error, ch.last_error_at = None, None
    else:
        message.last_error = error[:300]
        ch.last_error, ch.last_error_at = error[:300], stamp
        if message.attempts >= MAX_ATTEMPTS:
            message.status = "failed"
        else:
            message.status = "pending"
            wait = BACKOFF_MINUTES[min(message.attempts - 1, len(BACKOFF_MINUTES) - 1)]
            message.next_attempt_at = stamp + timedelta(minutes=wait)
    db.session.commit()
    return error


def flush(now=None, only_security=False):
    """Send what is waiting, within a time budget. Safe in several workers at once."""
    now = now or utcnow()
    stamp = _naive(now)
    db.session.execute(
        update(NotificationMessage).where(NotificationMessage.status == "sending")
        .where(NotificationMessage.claimed_at < stamp - SENDING_STALE)
        .values(status="pending"))
    db.session.commit()
    query = (NotificationMessage.query.filter_by(status="pending")
             .filter(or_(NotificationMessage.next_attempt_at.is_(None), NotificationMessage.next_attempt_at <= stamp)))
    if only_security:
        query = query.filter_by(event="security")
    waiting = query.order_by(NotificationMessage.id).limit(MAX_SENDS_PER_TICK).all()
    if not waiting:
        return 0
    active = enabled_channels()
    started, sent, broken = time.monotonic(), 0, set()
    for message in waiting:
        if time.monotonic() - started > SEND_BUDGET_SECONDS:
            break
        if message.channel in broken:
            continue  # one failure per channel per pass: an unreachable server is not asked 20 times
        ch = active.get(message.channel)
        if ch is None:
            db.session.delete(message)  # channel turned off meanwhile
            db.session.commit()
            continue
        if not _claim_message(message.id, now):
            continue
        message = db.session.get(NotificationMessage, message.id)
        if deliver(message, ch, now) is None:
            sent += 1
        else:
            broken.add(ch.kind)
    return sent


def send_test(kind, settings, secrets, now=None):
    """Send a test message now, with the given settings. Returns None or the error text.
    The attempt is listed under "Recently sent"."""
    now = now or utcnow()
    payload = messages.test_payload(channel_mod.CHANNELS[kind]["label"].lower())
    try:
        rendered = messages.render_one(payload, now, settings_row().base_url)
        channel_mod.send(kind, settings, secrets, rendered)
        error = None
    except channel_mod.SendError as exc:
        error = str(exc)
    except Exception as exc:
        error = f"Unexpected error: {type(exc).__name__}."
    stamp = _naive(now)
    db.session.add(NotificationMessage(
        channel=kind, item_key="test", event="test", level="test", slot=f"{stamp.isoformat()}-{time.monotonic_ns()}",
        payload_json=messages.to_json(payload), status="sent" if error is None else "failed",
        attempts=1, created_at=stamp, sent_at=stamp if error is None else None,
        last_error=error[:300] if error else None))
    db.session.commit()
    return error


# --- security events ---------------------------------------------------------------------------

def _limit_ok(kind, now, gap):
    stamp = _naive(now)
    if db.session.get(NotificationLimit, kind) is None:
        db.session.add(NotificationLimit(kind=kind, last_at=None))
        try:
            db.session.commit()
        except IntegrityError:
            db.session.rollback()
    result = db.session.execute(
        update(NotificationLimit).where(NotificationLimit.kind == kind)
        .where(or_(NotificationLimit.last_at.is_(None), NotificationLimit.last_at <= stamp - gap))
        .values(last_at=stamp))
    db.session.commit()
    return result.rowcount == 1


def _hourly_ok(kind, now):
    since = _naive(now) - timedelta(hours=1)
    slots = {slot for (slot,) in db.session.query(NotificationMessage.slot)
             .filter(NotificationMessage.item_key == f"security:{kind}", NotificationMessage.created_at >= since)}
    return len(slots) < OTHER_SECURITY_PER_HOUR


def _queue_security(kind, sentence, now, username=None, address=None, path=None):
    active = enabled_channels()
    if not active:
        return False
    payload = messages.security_payload(kind, sentence, username, address, path)
    slot = f"{_naive(now).isoformat()}-{time.monotonic_ns()}"
    for channel in active:
        queue(channel, f"security:{kind}", "security", "security", slot, payload, "pending", now)
    return True


def _failed_sign_in(event, now):
    stamp = _naive(now)
    username = messages.clean(event.get("username"), 80)
    ip = messages.clean(event.get("ip"), 45)
    db.session.add(NotificationSignal(at=stamp, username=username, ip=ip))
    NotificationSignal.query.filter(NotificationSignal.at < stamp - timedelta(hours=1)).delete(synchronize_session=False)
    db.session.commit()
    since = stamp - FAILED_WINDOW
    recent = NotificationSignal.query.filter(NotificationSignal.at >= since)
    by_user = recent.filter(NotificationSignal.username == username).count() if username else 0
    by_ip = recent.filter(NotificationSignal.ip == ip).count() if ip else 0
    if max(by_user, by_ip) < FAILED_SIGN_INS:
        return False
    if not _limit_ok("failed_sign_ins", now, FAILED_GAP):
        return False
    if by_user >= by_ip:
        sentence = f"{by_user} failed sign-ins for the user name {username} within 10 minutes"
    else:
        sentence = f"{by_ip} failed sign-ins from the address {ip} within 10 minutes"
    return _queue_security("failed_sign_ins", sentence, now, username=username, address=ip,
                           path="/admin/activity" if features.get("audit") else None)


def security_event(event, now=None):
    """Turn an activity event into a security message when the admin asked for that kind.
    Returns True when a message was queued."""
    now = now or utcnow()
    s = db.session.get(NotificationSetting, 1)
    if s is None:
        return False
    action = event.get("action") or ""
    label = messages.clean(event.get("label"), 80) or "an account"
    detail = event.get("detail") or ""
    user_path = f"/admin/users/edit/{event['target_id']}" if event.get("target_id") else None
    if action == "auth.sign_in_failed" and s.sec_failed_sign_ins:
        return _failed_sign_in(event, now)
    if action == "backup.failed":  # always: nobody turns a schedule on and expects silence
        return _queue_security("backup_failed", "The scheduled backup failed: "
                               + (messages.clean(detail, 150) or "see the server log"), now,
                               path="/admin/about")
    if action == "backup.offsite_failed":  # as above: a copy people count on stopped
        return _queue_security("offsite_failed", "The off-site copy of a backup failed: "
                               + (messages.clean(detail, 150) or "see the server log"), now,
                               path="/admin/about")
    if s.sec_new_admin and ((action == "user.created" and detail.startswith("Role admin"))
                            or (action == "user.updated" and "Role is now admin" in detail)):
        if not _hourly_ok("new_admin", now):
            return False
        sentence = (f"New administrator account: {label}" if action == "user.created"
                    else f"{label} is now an administrator")
        by = messages.clean(event.get("username"), 80)
        return _queue_security("new_admin", sentence + (f", by {by}" if by else ""), now,
                               username=label, address=messages.clean(event.get("ip"), 45), path=user_path)
    if s.sec_two_factor_off and action in ("auth.two_factor_disabled", "auth.two_factor_reset"):
        if not _hourly_ok("two_factor_off", now):
            return False
        by = messages.clean(event.get("username"), 80)
        sentence = (f"Two-factor sign-in turned off for {label}" if action == "auth.two_factor_disabled"
                    else f"Two-factor sign-in reset for {label}" + (f" by {by}" if by else ""))
        return _queue_security("two_factor_off", sentence, now, username=label,
                               address=messages.clean(event.get("ip"), 45), path=user_path)
    return False


def send_soon(app):
    """Send queued security messages straight away, in a thread, so the request that caused
    them does not wait for a mail server. Tests call ``flush`` themselves."""
    if app.testing:
        return None

    def work():
        with app.app_context():
            try:
                flush(only_security=True)
            except Exception as exc:
                print(f"[notifications] sending failed: {type(exc).__name__}")
            finally:
                db.session.remove()
    thread = threading.Thread(target=work, name="notifications-send", daemon=True)
    thread.start()
    return thread


# --- the minute tick ------------------------------------------------------------------------------

def periodic(app, now=None):
    """One pass. Quick when nothing is turned on."""
    if app.config.get("DEMO_MODE"):
        return
    if not NotificationChannel.query.filter_by(enabled=True).count():
        return
    now = now or utcnow()
    if claim_run(now):
        try:
            still_due, known = find_work(now)
            build_digests(now, still_due, known)
        finally:
            db.session.rollback()
            release_run()
    flush(now)


# --- for the page ------------------------------------------------------------------------------

def recent(limit=RECENT):
    return (NotificationMessage.query.filter(NotificationMessage.status.in_(("sent", "failed", "pending", "sending")))
            .order_by(NotificationMessage.created_at.desc(), NotificationMessage.id.desc()).limit(limit).all())


def describe(message, now=None):
    """What a row of "Recently sent" says about the message."""
    now = now or utcnow()
    if message.event == "digest":
        count = NotificationMessage.query.filter_by(digest_id=message.id).count()
        return f"Daily summary, {count} item{'s' if count != 1 else ''}"
    return messages.sentence(message.payload, local_today(now))


def forget_waiting(kind):
    """A channel was turned off: what it had not sent yet is dropped, so turning it back on
    later starts from what is due then, not from a backlog."""
    NotificationMessage.query.filter(NotificationMessage.channel == kind,
                                     NotificationMessage.status.in_(("held", "pending"))) \
        .delete(synchronize_session=False)


def release_held(kind):
    """A channel moved from digest to one message per item: what waited for the digest goes
    out on the next pass."""
    NotificationMessage.query.filter_by(channel=kind, status="held") \
        .update({"status": "pending"}, synchronize_session=False)


def dumps(value):
    return json.dumps(value)
