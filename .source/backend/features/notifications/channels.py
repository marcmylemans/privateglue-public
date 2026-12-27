"""The three ways out: email (SMTP), ntfy and a webhook.

Every failure becomes a ``SendError`` with a short sentence for the settings page: could not
connect, sign-in refused, certificate problem, address not found, timed out. Messages never
include a password or token.
"""
import hashlib
import hmac
import json
import re
import smtplib
import socket
import ssl
from email.message import EmailMessage
from email.utils import formatdate, make_msgid
from urllib.parse import urlsplit

import requests

from backend.utils import hosted_defaults

from . import targets
from .targets import TargetRefused

SMTP_TIMEOUT = 15
HTTP_TIMEOUT = (5, 10)  # connect, read
MAX_RECIPIENTS = 10
SIGNATURE_HEADER = "X-PrivateGlue-Signature"


class SendError(Exception):
    """Sending failed. The message is for people."""


# --- what each channel needs ----------------------------------------------------------------

class Field:
    def __init__(self, name, label, kind="text", default="", required=False, secret=False,
                 help=None, placeholder="", choices=None):
        self.name, self.label, self.kind, self.default = name, label, kind, default
        self.required, self.secret, self.help = required, secret, help
        self.placeholder, self.choices = placeholder, choices or []


SECURITY_CHOICES = [("starttls", "STARTTLS (usually port 587)"),
                    ("ssl", "SSL/TLS (usually port 465)"),
                    ("none", "None (only on a trusted local network)")]

CHANNELS = {
    "email": {
        "label": "Email", "icon": "envelope", "default_mode": "digest",
        "fields": [
            Field("host", "SMTP server", required=True, placeholder="smtp.example.com"),
            Field("port", "Port", kind="number", default="587", required=True),
            Field("security", "Security", kind="select", default="starttls", choices=SECURITY_CHOICES),
            Field("username", "User name", placeholder="Leave empty when the server needs no sign-in"),
            Field("password", "Password", secret=True,
                  help="For Microsoft 365 or Gmail with two-step sign-in this is usually an app password."),
            Field("from_address", "From address", kind="email", required=True, placeholder="privateglue@example.com"),
            Field("recipients", "Send to", required=True, placeholder="it@example.com, alex@example.com",
                  help=f"One or more addresses, separated by commas. At most {MAX_RECIPIENTS}."),
        ],
    },
    "ntfy": {
        "label": "ntfy", "icon": "bell", "default_mode": "digest",
        "fields": [
            Field("server", "Server", kind="url", default="https://ntfy.sh", required=True),
            Field("topic", "Topic", required=True, placeholder="privateglue-k3x9w2",
                  help="Letters, digits, - and _. On ntfy.sh anyone who knows the topic can read it: pick one that is hard to guess."),
            Field("token", "Access token", secret=True, placeholder="Only when the topic is protected"),
        ],
    },
    "webhook": {
        "label": "Webhook", "icon": "broadcast", "default_mode": "item",
        "fields": [
            Field("url", "Address", kind="url", required=True, placeholder="https://hooks.example.com/privateglue"),
            Field("secret", "Signing secret", secret=True, placeholder="Optional",
                  help="Optional. Proves a message came from PrivateGlue."),
        ],
    },
}
KINDS = list(CHANNELS)

_HOST = re.compile(r"^[A-Za-z0-9.-]{1,253}$|^\[?[0-9A-Fa-f:.]+\]?$")
_EMAIL = re.compile(r"^[^@\s,;<>\"]{1,64}@[A-Za-z0-9.-]{1,253}\.[A-Za-z]{2,63}$")
_TOPIC = re.compile(r"^[A-Za-z0-9_-]{1,64}$")


def split_recipients(text):
    return [r for r in re.split(r"[,;\s]+", text or "") if r]


# Where a channel's saved secret is sent, and the field that holds that secret. Changing one
# of these needs the secret again, so it never goes to a new server by itself. The webhook
# is not here: its secret only signs the message and is never sent.
DESTINATIONS = {"email": ("password", ("host",)), "ntfy": ("token", ("server",))}


def _moved(kind, saved_settings, settings):
    def same(value):
        return str(value or "").strip().rstrip("/").lower()
    if kind == "email" and settings.get("security") == "none" and saved_settings.get("security") != "none":
        return True  # the password would now cross the network unencrypted
    return any(same(saved_settings.get(name)) != same(settings.get(name))
               for name in DESTINATIONS[kind][1])


def needs_secret_again(kind, form, saved_settings, saved_secrets, settings):
    """Would the saved secret go to another server without anyone typing it?"""
    if kind not in DESTINATIONS or not saved_settings:
        return False
    name = DESTINATIONS[kind][0]
    return (name in saved_secrets and form.get(f"clear_{name}") != "on"
            and not (form.get(name) or "").strip() and _moved(kind, saved_settings, settings))


def read_form(kind, form, saved_settings, saved_secrets):
    """The posted fields of one channel: (settings, secrets, problems). An empty secret field
    keeps the saved value; the "Remove the saved value" box removes it."""
    spec = CHANNELS[kind]
    settings, secrets, problems = {}, dict(saved_secrets), []
    for f in spec["fields"]:
        raw = (form.get(f.name) or "").strip()
        if f.secret:
            if form.get(f"clear_{f.name}") == "on":
                secrets.pop(f.name, None)
            elif raw:
                secrets[f.name] = raw[:500]
            continue
        settings[f.name] = raw[:500]
    problems += _check(kind, settings)
    if needs_secret_again(kind, form, saved_settings, saved_secrets, settings):
        name = DESTINATIONS[kind][0]
        label = next(f.label for f in spec["fields"] if f.name == name).lower()
        problems.append(f"The server changed, so enter the {label} again, "
                        "or tick \"Remove the saved value\".")
    return settings, secrets, problems


def _check(kind, s):
    problems = []
    if kind == "email":
        if not s.get("host"):
            problems.append("Fill in the SMTP server.")
        elif not _HOST.match(s["host"]):
            problems.append("The SMTP server should be a name such as smtp.example.com.")
        try:
            port = int(s.get("port") or 0)
        except ValueError:
            port = 0
        if not 1 <= port <= 65535:
            problems.append("The port must be a number from 1 to 65535.")
        else:
            s["port"] = str(port)
        if s.get("security") not in dict(SECURITY_CHOICES):
            s["security"] = "starttls"
        if not _EMAIL.match(s.get("from_address") or ""):
            problems.append("The from address is not a valid email address.")
        recipients = split_recipients(s.get("recipients"))
        if not recipients:
            problems.append("Fill in at least one address to send to.")
        elif len(recipients) > MAX_RECIPIENTS:
            problems.append(f"Send to at most {MAX_RECIPIENTS} addresses.")
        elif not all(_EMAIL.match(r) for r in recipients):
            problems.append("One of the addresses to send to is not a valid email address.")
        else:
            s["recipients"] = ", ".join(recipients)
    elif kind == "ntfy":
        s["server"] = (s.get("server") or "https://ntfy.sh").rstrip("/")
        problems += _url_problem(s["server"], "server")
        if not _TOPIC.match(s.get("topic") or ""):
            problems.append("The topic can only have letters, digits, - and _ (at most 64).")
    elif kind == "webhook":
        if not s.get("url"):
            problems.append("Fill in the address.")
        else:
            problems += _url_problem(s["url"], "address")
    return problems


def _url_problem(url, what):
    try:
        parts = urlsplit(url)
        parts.port  # noqa: B018  (raises on a bad port)
    except ValueError:
        return [f"The {what} cannot be read."]
    if parts.scheme.lower() not in ("http", "https") or not parts.hostname:
        return [f"The {what} must start with http:// or https://."]
    if parts.username or parts.password:
        return [f"Put no user name or password in the {what}."]
    return []


def check_target(kind, settings):
    """Refuse an internal address when NOTIFICATION_TARGETS=public. Raises SendError."""
    try:
        if kind == "email":
            if hosted_defaults.is_mail_relay(settings.get("host"), settings.get("port") or 25):
                return  # the mail relay the operator set in PG_MAIL_RELAY
            targets.check_host(settings.get("host"), int(settings.get("port") or 25))
        elif kind == "ntfy":
            targets.check_url(settings.get("server"))
        elif kind == "webhook":
            targets.check_url(settings.get("url"))
    except TargetRefused as exc:
        raise SendError(str(exc))


# --- sending ----------------------------------------------------------------------------------

def send(kind, settings, secrets, rendered):
    """Send one rendered message. Raises SendError."""
    check_target(kind, settings)
    if kind == "email":
        return send_email(settings, secrets, rendered)
    if kind == "ntfy":
        return send_ntfy(settings, secrets, rendered)
    if kind == "webhook":
        return send_webhook(settings, secrets, rendered)
    raise SendError("Unknown channel.")


def _server_said(exc):
    """The server's own words, short: they often say exactly what is wrong."""
    text = getattr(exc, "smtp_error", b"")
    if isinstance(text, bytes):
        text = text.decode("utf-8", "replace")
    text = " ".join(str(text).split())[:160]
    return f" The server said: {text}" if text else ""


def build_email(settings, rendered):
    msg = EmailMessage()
    msg["Subject"] = f"[PrivateGlue] {rendered.title}"
    msg["From"] = settings.get("from_address")
    msg["To"] = ", ".join(split_recipients(settings.get("recipients")))
    msg["Date"] = formatdate(localtime=True)
    domain = (settings.get("from_address") or "privateglue.local").rpartition("@")[2] or None
    msg["Message-ID"] = make_msgid(domain=domain)
    msg.set_content(rendered.text)
    msg.add_alternative(rendered.html, subtype="html")
    return msg


def _smtp_connect(host, port, security, context, checked=False):
    """checked=True also refuses the connection when the address it reached is not public
    (NOTIFICATION_TARGETS=public), which a name lookup check alone cannot promise."""
    if security == "ssl":
        cls = targets.CheckedSMTP_SSL if checked else smtplib.SMTP_SSL
        return cls(host, port, timeout=SMTP_TIMEOUT, context=context)
    cls = targets.CheckedSMTP if checked else smtplib.SMTP
    return cls(host, port, timeout=SMTP_TIMEOUT)


def send_email(settings, secrets, rendered):
    host = settings.get("host")
    port = int(settings.get("port") or 587)
    security = settings.get("security") or "starttls"
    username = settings.get("username") or ""
    password = secrets.get("password") or ""
    msg = build_email(settings, rendered)
    context = ssl.create_default_context()
    try:
        checked = targets.public_only() and not hosted_defaults.is_mail_relay(host, port)
        smtp = _smtp_connect(host, port, security, context, checked=checked)
        try:
            smtp.ehlo()
            if security == "starttls":
                smtp.starttls(context=context)
                smtp.ehlo()
            if username:
                smtp.login(username, password)
            smtp.send_message(msg)
        finally:
            try:
                smtp.quit()
            except Exception:
                smtp.close()
    except TargetRefused as exc:
        raise SendError(str(exc))
    except smtplib.SMTPAuthenticationError as exc:
        raise SendError("Sign-in refused: check the user name and password." + _server_said(exc))
    except smtplib.SMTPNotSupportedError:
        if security == "starttls":
            raise SendError("The server does not offer STARTTLS on this port. Check the port and the security setting.")
        raise SendError("The server does not accept a sign-in this way. Check the security setting.")
    except smtplib.SMTPSenderRefused as exc:
        raise SendError("The server refused the from address." + _server_said(exc))
    except smtplib.SMTPRecipientsRefused:
        raise SendError("The server refused the addresses to send to.")
    except smtplib.SMTPServerDisconnected:
        raise SendError("The server closed the connection. Check the port and the security setting.")
    except smtplib.SMTPResponseException as exc:
        raise SendError(f"The server refused the message (code {exc.smtp_code})." + _server_said(exc))
    except smtplib.SMTPException as exc:
        raise SendError(f"Sending failed: {type(exc).__name__}.")
    except ssl.SSLCertVerificationError:
        raise SendError("Certificate problem: the server's certificate could not be verified.")
    except ssl.SSLError:
        raise SendError("The secure connection failed. Check that the security setting fits the port (STARTTLS for 587, SSL/TLS for 465).")
    except socket.gaierror:
        raise SendError(f"Address not found: the name {host} could not be found.")
    except (socket.timeout, TimeoutError):
        raise SendError(f"Timed out: {host} did not answer within {SMTP_TIMEOUT} seconds.")
    except OSError:
        raise SendError(f"Could not connect to {host} on port {port}.")


def _post(url, body, headers, what):
    try:
        if targets.public_only():
            # Also check the address each connection really reached (DNS rebinding).
            with targets.http_session() as session:
                resp = session.post(url, data=body, headers=headers, timeout=HTTP_TIMEOUT,
                                    allow_redirects=False)
        else:
            resp = requests.post(url, data=body, headers=headers, timeout=HTTP_TIMEOUT,
                                 allow_redirects=False)
    except TargetRefused as exc:
        raise SendError(str(exc))
    except requests.exceptions.SSLError:
        raise SendError(f"Certificate problem: the certificate of {what} could not be verified.")
    except requests.exceptions.Timeout:
        raise SendError(f"Timed out: {what} did not answer in time.")
    except requests.exceptions.ConnectionError as exc:
        text = repr(exc)
        if any(s in text for s in ("NameResolution", "Name or service not known", "nodename nor servname",
                                   "Temporary failure in name resolution", "getaddrinfo failed", "No address associated")):
            raise SendError(f"Address not found: the name of {what} could not be found.")
        raise SendError(f"Could not connect to {what}.")
    except requests.exceptions.RequestException as exc:
        raise SendError(f"Sending to {what} failed: {type(exc).__name__}.")
    code = resp.status_code
    if 300 <= code < 400:
        raise SendError(f"{what} answered with a redirect (HTTP {code}). Use the final address; redirects are not followed.")
    if code in (401, 403):
        raise SendError(f"Sign-in refused by {what} (HTTP {code}). Check the token.")
    if code == 404:
        raise SendError(f"{what} answered 404 Not Found. Check the address.")
    if code == 429:
        raise SendError(f"{what} says too many messages were sent (HTTP 429). It will be tried again later.")
    if code >= 400:
        raise SendError(f"{what} answered with an error (HTTP {code}).")
    return code


def send_ntfy(settings, secrets, rendered):
    server = (settings.get("server") or "https://ntfy.sh").rstrip("/")
    # Publishing as JSON to the server root keeps any characters in titles intact.
    body = {"topic": settings.get("topic"), "title": rendered.title[:250],
            "message": rendered.json_body.get("message", rendered.text)[:3500],
            "priority": rendered.priority, "tags": rendered.tags}
    if rendered.url:
        body["click"] = rendered.url
    headers = {"Content-Type": "application/json", "User-Agent": "PrivateGlue"}
    if secrets.get("token"):
        headers["Authorization"] = f"Bearer {secrets['token']}"
    return _post(server + "/", json.dumps(body).encode("utf-8"), headers, "the ntfy server")


def webhook_body(rendered):
    return json.dumps(rendered.json_body, ensure_ascii=False, separators=(",", ":")).encode("utf-8")


def sign(secret, body):
    """The value of the signature header: "sha256=" and the hex HMAC-SHA256 of the body."""
    return "sha256=" + hmac.new(secret.encode("utf-8"), body, hashlib.sha256).hexdigest()


def send_webhook(settings, secrets, rendered):
    body = webhook_body(rendered)
    headers = {"Content-Type": "application/json; charset=utf-8", "User-Agent": "PrivateGlue",
               "X-PrivateGlue-Event": rendered.json_body.get("event", "")}
    if secrets.get("secret"):
        headers[SIGNATURE_HEADER] = sign(secrets["secret"], body)
    return _post(settings.get("url"), body, headers, "the webhook address")
