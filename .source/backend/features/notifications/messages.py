"""What a notification says, for each channel.

A message is built from a small payload dict that holds only names, dates and ids, never a
password, code, key or token. The payload is stored when the message is queued; the text is
made when it is sent, so "days left" and links are right on the day it goes out.
"""
import html
import json
import re
from dataclasses import dataclass, field
from datetime import date, datetime, timezone

VERSION = 1
APP = "PrivateGlue"

_MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August",
           "September", "October", "November", "December"]
_CONTROL = re.compile(r"[\x00-\x1f\x7f]+")


def clean(text, limit=120):
    """One line of plain text: no control characters (no header injection), trimmed."""
    if text is None:
        return None
    text = " ".join(_CONTROL.sub(" ", str(text)).split())
    return text[:limit] or None


def long_date(value):
    return f"{value.day} {_MONTHS[value.month - 1]} {value.year}"


def _parse_day(text):
    try:
        return date.fromisoformat(text)
    except (TypeError, ValueError):
        return None


# --- payloads (what is stored) ---------------------------------------------------------------

def date_payload(item_id, event, level, kind, kind_label, name, device_id, device_name, due_on):
    return {
        "id": f"date:{item_id}", "event": event, "threshold": level,
        "item": {"type": "date", "kind": kind, "kind_label": clean(kind_label, 40),
                 "name": clean(name), "device": ({"id": device_id, "name": clean(device_name)}
                                                 if device_id else None),
                 "due_date": due_on.isoformat(),
                 "path": f"/devices/view/{device_id}" if device_id else None},
    }


def password_payload(credential_id, event, title, due_on):
    return {
        "id": f"password:{credential_id}", "event": event, "threshold": 0,
        "item": {"type": "password", "kind": "password", "kind_label": "Password",
                 "name": clean(title), "device": None, "due_date": due_on.isoformat(),
                 "path": f"/credentials/view/{credential_id}"},
    }


def security_payload(kind, sentence, username=None, address=None, path=None):
    return {
        "id": f"security:{kind}", "event": "security", "threshold": None,
        "security": {"kind": kind, "summary": clean(sentence, 200),
                     "username": clean(username, 80), "address": clean(address, 45),
                     "path": path},
    }


def test_payload(channel_label):
    return {"id": "test", "event": "test", "threshold": None, "channel": channel_label}


# --- wording ------------------------------------------------------------------------------------

def _what(item):
    if item.get("type") == "password":
        return f"Password for {item.get('name') or 'a credential'}"
    name = item.get("name") or item.get("kind_label") or "A date"
    device = (item.get("device") or {}).get("name")
    return f"{name} on {device}" if device else name


def days_left(item, today):
    due = _parse_day(item.get("due_date"))
    return None if due is None else (due - today).days


def sentence(payload, today):
    """One plain sentence, the title of the message."""
    event = payload.get("event")
    if event == "test":
        return f"Test message from {APP}"
    if event == "security":
        return (payload.get("security") or {}).get("summary") or "Security event"
    item = payload.get("item") or {}
    what = _what(item)
    if event == "resolved":
        return f"{what} is no longer due"
    if item.get("type") == "password":
        return f"{what} is due for renewal"
    left = days_left(item, today)
    if left is None:
        return f"{what} needs attention"
    if left > 1:
        return f"{what} runs out in {left} days"
    if left == 1:
        return f"{what} runs out tomorrow"
    if left == 0:
        return f"{what} expired today"
    if left == -1:
        return f"{what} expired yesterday"
    return f"{what} expired {-left} days ago"


def link(payload, base_url):
    if not base_url:
        return None
    path = (payload.get("item") or payload.get("security") or {}).get("path")
    return base_url.rstrip("/") + path if path else None


def urgency(payload, today):
    """Sort key: most urgent first. Security first, then by days left."""
    if payload.get("event") == "security":
        return (-1, 0)
    left = days_left(payload.get("item") or {}, today)
    return (0, left if left is not None else 9999)


def _facts(payload, today):
    item = payload.get("item") or {}
    facts = []
    if item:
        facts.append(("Kind", item.get("kind_label") or "Other"))
        device = (item.get("device") or {}).get("name")
        if device:
            facts.append(("Device", device))
        due = _parse_day(item.get("due_date"))
        if due:
            facts.append(("Renewal due" if item.get("type") == "password" else "Date", long_date(due)))
    security = payload.get("security") or {}
    if security.get("username"):
        facts.append(("Username", security["username"]))
    if security.get("address"):
        facts.append(("From address", security["address"]))
    return facts


# --- rendered messages --------------------------------------------------------------------------

@dataclass
class Rendered:
    title: str
    text: str
    html: str
    url: str = None
    priority: int = 3
    tags: list = field(default_factory=list)
    json_body: dict = field(default_factory=dict)


_FOOTER = (f"This message comes from {APP}. Change what it sends under Administration, "
           "Notifications. It never contains passwords or codes.")


def _priority(payloads, today):
    """ntfy priority: 5 for anything expired or a security event, 4 for tomorrow or a due
    password, 3 otherwise."""
    best = 3
    for p in payloads:
        if p.get("event") in ("security",):
            best = max(best, 5)
            continue
        if p.get("event") in ("test", "resolved"):
            continue
        item = p.get("item") or {}
        if item.get("type") == "password":
            best = max(best, 4)
            continue
        left = days_left(item, today)
        if left is not None and left <= 0:
            best = max(best, 5)
        elif left is not None and left <= 1:
            best = max(best, 4)
    return best


def _tags(payloads, today):
    events = {p.get("event") for p in payloads}
    if "test" in events:
        return ["test_tube"]
    if "security" in events:
        return ["rotating_light"]
    if _priority(payloads, today) >= 5:
        return ["warning"]
    if events == {"resolved"}:
        return ["white_check_mark"]
    return ["hourglass_flowing_sand"]


def item_json(payload, today, base_url):
    """The part of the webhook body that describes one item, the same in both modes."""
    out = {"id": payload.get("id"), "event": payload.get("event"),
           "threshold": payload.get("threshold"), "title": sentence(payload, today)}
    item = payload.get("item")
    if item is not None:
        out["item"] = {
            "type": item.get("type"), "kind": item.get("kind"), "kind_label": item.get("kind_label"),
            "name": item.get("name"), "device": item.get("device"),
            "due_date": item.get("due_date"), "days_left": days_left(item, today),
            "url": link(payload, base_url),
        }
    if payload.get("security") is not None:
        sec = payload["security"]
        out["security"] = {"kind": sec.get("kind"), "summary": sec.get("summary"),
                           "username": sec.get("username"), "address": sec.get("address"),
                           "url": link(payload, base_url)}
    return out


def _sent_at(now):
    return now.astimezone(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def render_one(payload, now, base_url):
    """A message about one item, one security event or a test."""
    today = now.astimezone().date() if now.tzinfo else now.date()
    title = sentence(payload, today)
    url = link(payload, base_url)
    facts = _facts(payload, today)
    lines = [title + "."]
    if payload.get("event") == "test":
        lines = [f"This is a test message from {APP}. If you can read it, the "
                 f"{payload.get('channel') or 'notification'} channel works. Nothing needs to be done."]
    if facts:
        lines.append("")
        lines += [f"{label}: {value}" for label, value in facts]
    if url:
        lines += ["", f"Open in {APP}: {url}"]
    text = "\n".join(lines) + "\n\n" + _FOOTER + "\n"

    parts = [f"<p>{html.escape(lines[0])}</p>"]
    if facts:
        parts.append("<p>" + "<br>".join(f"{html.escape(l)}: {html.escape(v)}" for l, v in facts) + "</p>")
    if url:
        parts.append(f'<p><a href="{html.escape(url, quote=True)}">Open in {APP}</a></p>')
    body_html = _wrap_html(title, "".join(parts))

    body = {"version": VERSION, "source": APP, "sent_at": _sent_at(now), "test": payload.get("event") == "test"}
    body.update(item_json(payload, today, base_url))
    body["message"] = "\n".join(lines)
    return Rendered(title=title, text=text, html=body_html, url=url,
                    priority=_priority([payload], today), tags=_tags([payload], today), json_body=body)


def render_digest(payloads, now, base_url):
    """One message listing several items, most urgent first."""
    today = now.astimezone().date() if now.tzinfo else now.date()
    payloads = sorted(payloads, key=lambda p: urgency(p, today))
    count = len(payloads)
    title = f"{count} thing needs attention" if count == 1 else f"{count} things need attention"
    intro = f"Daily summary from {APP}, {long_date(today)}."
    text_lines, html_items, short_lines = [intro, ""], [], []
    for p in payloads:
        line = sentence(p, today)
        due = _parse_day((p.get("item") or {}).get("due_date"))
        if due and (p.get("item") or {}).get("type") != "password":
            line += f" ({long_date(due)})"
        url = link(p, base_url)
        text_lines.append(f"- {line}")
        short_lines.append(f"- {line}")
        if url:
            text_lines.append(f"  {url}")
            html_items.append(f'<li>{html.escape(line)}<br><a href="{html.escape(url, quote=True)}">Open in {APP}</a></li>')
        else:
            html_items.append(f"<li>{html.escape(line)}</li>")
    text = "\n".join(text_lines) + "\n\n" + _FOOTER + "\n"
    body_html = _wrap_html(title, f"<p>{html.escape(intro)}</p><ul>{''.join(html_items)}</ul>")
    body = {"version": VERSION, "source": APP, "sent_at": _sent_at(now), "test": False,
            "event": "digest", "id": "digest", "title": title,
            "items": [item_json(p, today, base_url) for p in payloads],
            "message": "\n".join(short_lines)}
    return Rendered(title=title, text=text, html=body_html, url=(base_url.rstrip("/") + "/") if base_url else None,
                    priority=_priority(payloads, today), tags=_tags(payloads, today), json_body=body)


def _wrap_html(title, inner):
    # Plain HTML a mail client shows well: no remote images, no scripts, no tracking.
    return ("<!DOCTYPE html><html><head><meta charset=\"utf-8\">"
            f"<title>{html.escape(title)}</title></head>"
            "<body style=\"font-family: Arial, Helvetica, sans-serif; font-size: 15px; line-height: 1.5;\">"
            f"{inner}<p style=\"font-size: 13px;\">{html.escape(_FOOTER)}</p>"
            "</body></html>")


def to_json(payload):
    return json.dumps(payload, sort_keys=True)


def now_utc():
    return datetime.now(timezone.utc)
