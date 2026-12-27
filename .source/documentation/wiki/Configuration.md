# Configuration

Settings go in the `.env` file next to `docker-compose.yml`, one `NAME=value` per line. After a change, apply it with:

```bash
docker compose up -d
```

Installed with the Proxmox VE script? The same settings live in `/etc/privateglue/privateglue.env`, see [Install on Proxmox VE](Install-on-Proxmox).

## Settings

| Setting | Default | What it does |
|---|---|---|
| `SECRET_KEY` | none, required | Signs login sessions. Use a long random value (`openssl rand -hex 32`) and keep it the same. Changing it signs everyone out. |
| `PRIVATEGLUE_TAG` | `latest` | Which image to run. See [Installation](Installation). |
| `PRIVATEGLUE_PORT` | `5000` | The port PrivateGlue is reachable on. |
| `PUID` / `PGID` | `1000` | The user and group id that own the data folders. Set these to match a user on the host if you want to edit notes there. |
| `FORCE_HTTPS` | `false` | Set to `true` when PrivateGlue is only reached over HTTPS. Marks cookies as secure. |
| `TRUSTED_PROXIES` | `0` | The number of reverse proxies in front of PrivateGlue, usually `1`. See [Reverse proxy and HTTPS](Reverse-proxy-and-HTTPS). |
| `NOTIFICATION_TARGETS` | `any` | Where notifications may be sent. `any`: any address. `public`: refuses addresses inside the server's own network (private, loopback and link-local ranges), for a server you share with others. It checks both the name and the address each connection reaches, and ignores `HTTP_PROXY`/`HTTPS_PROXY` for notifications. See [Notifications](Notifications). |
| `MCP` | not set | `never` turns access for AI agents off, whatever the switch in the app says. See [AI agents (MCP)](AI-agents). |
| `MCP_SECRETS` | not set | `never` keeps AI agents from reading any secret, whatever the switch in the app says. |
| `ALLOW_SERVER_SCAN` | `false` | Overrules the switch in the app for scanning from the server. `false`: an administrator decides in the app (off until turned on). `true`: always on. `never`: always off and the switch is hidden, for a server you share with others. See [Network scan](Network-scan). |
| `SNMP_COMMUNITY` / `SNMP_PORT` | `public` / `161` | The SNMP v1/v2c community and port used to read interfaces and VLANs of switches, routers, access points and firewalls on their device page. Set the community to the one your devices use. Not in the standard compose file: add `SNMP_COMMUNITY: ${SNMP_COMMUNITY:-public}` under `environment` to use it. See [Devices](Devices). |
| `NOTE_IMAGES` | not set | `remote`: notes show images from other sites (`https://` only). Not set: such an image is a link, so opening a note contacts nobody. Not in the standard compose file: add `NOTE_IMAGES: ${NOTE_IMAGES:-}` under `environment` to use it. |
| `BROWSER_EXTENSION` | not set | `on`: turns the [browser extension](Browser-extension) on. Not in the standard compose file: add `BROWSER_EXTENSION: "on"` under `environment` to use it. |
| `INTEGRATIONS_SCHEDULER` | `on` | Set to `off` to stop integrations from syncing on a schedule. Manual syncs keep working. This also stops scheduled backups and notifications. |
| `PG_RESTORE_MAX_MB` | `2048` | The largest backup zip you can upload to restore, in MB. Not in the standard compose file: add `PG_RESTORE_MAX_MB: ${PG_RESTORE_MAX_MB:-2048}` under `environment` to use it. See [Backup and restore](Backup-and-restore). |
| `PG_TWO_FACTOR_MIN` | not set | `admins` or `everyone`: two-factor sign-in is always required for at least those accounts, and the setting under Users cannot go below it. An admin can still make it stricter. See [Two-factor sign-in](Two-factor-sign-in). |
| `PG_BASE_URL` | not set | The address people use to reach PrivateGlue, such as `https://docs.example.com`. Filled in as "Address of this PrivateGlue" under Notifications while that field is still empty. |
| `PG_MAIL_RELAY`, `PG_MAIL_RELAY_USER`, `PG_MAIL_RELAY_PASSWORD`, `PG_MAIL_FROM`, `PG_ADMIN_EMAIL` | not set | Sets up the email channel on first start: through the mail server at `PG_MAIL_RELAY` (`host:port`, no TLS, so only a relay on the same private network), from `PG_MAIL_FROM` to `PG_ADMIN_EMAIL`, with the security alerts on. Once the channel has a server it is never changed again. This one address is allowed even with `NOTIFICATION_TARGETS=public`. |
| `PG_MAX_USERS` | not set | The most accounts this install may have, read-only ones included. Not set: no limit. At the limit an administrator can't add users until one is removed; nobody already there loses access, also when there are more accounts than the limit. Not in the standard compose file: add `PG_MAX_USERS: ${PG_MAX_USERS:-}` under `environment` to use it. |
| `PG_ACCOUNT_API`, `PG_ACCOUNT_TOKEN` | not set | Only for an install a provider runs for you: adds a Plan page under Administration that shows the subscription and opens the provider's billing page. Leave both empty on your own server. |
| `PRIVATEGLUE_HOME` | `/app` | Only for installs without Docker: the folder that holds `data`, `notes`, `backups` and `secret`. The Proxmox VE script sets it to `/opt/privateglue`. Leave it alone in Docker, where the compose file decides where data lives. |

## Example

```ini
SECRET_KEY=3f9c...your-own-random-value
PRIVATEGLUE_PORT=8080
FORCE_HTTPS=true
TRUSTED_PROXIES=1
```

## If a setting seems to be ignored

The compose file decides which settings reach the container. An older copy of `docker-compose.yml` does not know newer settings. Download the current file again (see [Updating](Updating)) and run `docker compose up -d`.

## Checking that it runs

```bash
docker compose ps          # the state should be "healthy"
docker compose logs -f     # live log output, stop with Ctrl+C
```
