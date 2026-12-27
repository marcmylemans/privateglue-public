# Notifications

PrivateGlue can tell you when something is running out, so you do not have to open the dashboard to find out. An administrator sets it up under **Administration > Notifications**. Everything is off until you turn it on.

## What is sent

| What | When |
|---|---|
| A date to watch on a device (warranty, licence, certificate, support) | 30 days, 7 days and 1 day before, and once on the day itself |
| A password with a reminder | Once, on the day it becomes due |
| A scheduled backup that failed | At once, on every channel that is on |
| An off-site backup copy that failed | At once, on every channel that is on |
| Security events, if you tick them | At once: five failed sign-ins within ten minutes, a new administrator, two-factor sign-in turned off or reset |

Each reminder is sent once. A date you move, such as a renewed certificate, gets its reminders again for the new date. Things that ran out more than 7 days before you turned notifications on are not announced.

**A message never contains a password, code or key.** It has the name of the item, the device, the date and a link.

## Channels

You can use one or several. Each has a **Send test** button that tells you in plain words what went wrong if the test fails. The test uses what is in the form, saved or not. When you change the server of the email or ntfy channel, type the password or access token again (or tick **Remove the saved value**): a saved one is never sent to a new server by itself.

### Email

Sends through your own mail server or provider (SMTP). Fill in the server, the port, the security (STARTTLS is usual on port 587, SSL/TLS on port 465), the sign-in if the server needs one, a from address and up to ten recipients.

Mail providers often refuse a normal account password for this and want a separate "app password" or a setting that allows sending this way. If the test says the sign-in was refused, the message shows the server's own reply, which usually names the cause. Check your provider's help pages for sending mail through SMTP.

### ntfy

Push messages to the [ntfy](https://ntfy.sh) app. Fill in the server, a topic and, if your server asks for one, an access token.

`ntfy.sh` is a public server run by someone else, and the names of your devices and credentials pass through it. Run your own ntfy server, or pick a topic nobody can guess and protect it with an access token.

### Webhook

PrivateGlue posts a small JSON message to an address you give. Use it for Home Assistant, n8n, Node-RED or a ticketing system.

- Every message about one item carries the same `id` (for example `date:17`), so a ticketing system can update one ticket and not open three.
- When an item stops being due (the date was moved, the password was changed, the device was deleted) the webhook gets a `resolved` message, so a ticket can close by itself.
- The `event` is one of `due`, `expired`, `resolved`, `security`, `test` or `digest`. It is also in the `X-PrivateGlue-Event` header.
- Fill in a signing secret and every message carries `X-PrivateGlue-Signature: sha256=<hex>`: an HMAC-SHA256 of the exact message body with your secret as the key. Check it on the receiving side to be sure the message came from your PrivateGlue.

A message for one item looks like this:

```json
{
  "version": 1,
  "source": "PrivateGlue",
  "sent_at": "2026-11-29T04:50:11Z",
  "test": false,
  "id": "date:1",
  "event": "due",
  "threshold": 7,
  "title": "Web certificate on pve01 runs out in 5 days",
  "item": {
    "type": "date",
    "kind": "certificate",
    "kind_label": "Certificate",
    "name": "Web certificate",
    "device": {"id": 1, "name": "pve01"},
    "due_date": "2026-12-04",
    "days_left": 5,
    "url": "https://glue.example.com/devices/view/1"
  },
  "message": "Web certificate on pve01 runs out in 5 days. ..."
}
```

## One summary or one message per item

Each channel has its own choice.

- **One daily summary** lists everything that crossed a reminder since the last one, most urgent first, at the time of day you pick. Nothing is sent on a day with nothing to report. This is the default for email and ntfy.
- **One message per item** is the default for the webhook, because a ticketing system wants one ticket per thing.

Security events always go out at once, also on a channel set to a summary.

The summary time is the server's time. The page shows what time the server thinks it is.

## Links in messages

Fill in **Address of this PrivateGlue** (for example `https://glue.example.com`) so messages can link to the item. Without it, messages carry no links.

## Good to know

- **Recently sent** on the page shows the last 20 messages and whether they arrived. A message that fails is tried again after 1, 5, 15, 60 and 180 minutes, then marked "Not sent".
- Turning a channel off drops what it had not sent yet. Turning it on again starts from what is due at that moment.
- Notifications run on the same timer as the automatic syncs of integrations. If `INTEGRATIONS_SCHEDULER` is set to `off`, nothing is sent except a test.
- Whoever runs the server can set `NOTIFICATION_TARGETS=public` so that no channel can send to an address inside the server's own network. See [Configuration](Configuration).
- In the demo, notifications cannot be set up.
