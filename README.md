# PrivateGlue

**Free, self-hosted IT documentation for homelabs and small IT teams.** Devices, Markdown notes and encrypted credentials in one place, linked together, on your own server. One Docker container or a Proxmox LXC.

[Website](https://privateglue.app/) · [Tour](https://privateglue.app/#tour) · [Documentation](https://privateglue.app/docs/) · [What's new](https://github.com/marcmylemans/privateglue-public/wiki/Changelog) · [YouTube](https://www.youtube.com/@Private_Glue)

[![PrivateGlue dashboard with device, note and credential counts, passwords to renew and what runs out soon](https://privateglue.app/img/dashboard.webp)](https://privateglue.app/#tour)

<!-- This file is maintained in the private source repo (public/README.md) and synced on each release. -->

Good for:
- Homelab documentation: servers, VMs, switches, VLANs, services
- Freelancers and consultants managing client environments
- Small IT teams building a shared, private knowledge base

## Features

**Document**
- **Device inventory** with hostname, IP, MAC, OS, location and serial numbers, filtering and CSV import
- **Markdown notes** in folders per client, site or topic, with live preview, code highlighting, tags and device links
- **Attachments and dates to watch**: files on devices and notes, and warranty, licence and certificate end dates
- **Search** across devices, notes (including their text) and credentials

**Keep secrets**
- **Encrypted credentials** linked to devices, with one-time codes, extra encrypted fields, tags and password age reminders
- **Browser extension** for Chrome and Edge that fills a saved login (off until you switch it on)
- **Users and roles** (admin, editor, read-only), two-factor sign-in and an activity log
- **Sign in with Pocket ID**, Authentik, Keycloak, Microsoft Entra ID or another OpenID Connect provider

**Connect**
- **Integrations**: Proxmox VE, NetBox, UniFi Network and Microsoft Intune, notes sync to GitHub, switch ports and VLANs over SNMP
- **Notifications** by email, ntfy or webhook before something runs out
- **AI tools** can look things up through MCP, read-only and off by default, with secrets shared per credential

**Look after it**
- **Daily backups**, an optional password on them, copies to your own S3 storage and restore from the app
- **Install as an app** on a phone or computer (needs HTTPS)
- Works offline, loads nothing from a CDN and calls no other service unless you set one up

## Quick start

You need Docker with Docker Compose.

```bash
mkdir privateglue && cd privateglue
curl -fsSL https://raw.githubusercontent.com/marcmylemans/privateglue-public/main/docker-compose.yml -o docker-compose.yml
echo "SECRET_KEY=$(openssl rand -hex 32)" > .env
docker compose up -d
```

Open [http://localhost:5000](http://localhost:5000) and create your admin account, or restore a backup.

### Proxmox VE, without Docker

In the shell of your Proxmox node:

```bash
bash -c "$(curl -fsSL https://raw.githubusercontent.com/marcmylemans/privateglue-public/main/ct/privateglue.sh)"
```

This creates an LXC container and installs PrivateGlue in it. Details are in the [guide](https://privateglue.app/docs/install-on-proxmox/).

Behind a reverse proxy with HTTPS? Two settings need to change: see [Reverse proxy and HTTPS](https://privateglue.app/docs/reverse-proxy-and-https/).

Using **Dockge** or **Portainer**? Paste `docker-compose.yml` as the stack and put `SECRET_KEY=...` in the stack's environment (`.env`). The compose file passes it into the container.

### Settings (`.env`)

| Variable | Required | Default | What it does |
|---|---|---|---|
| `SECRET_KEY` | yes | | Signs login sessions. Generate with `openssl rand -hex 32`. Keep it stable. |
| `PRIVATEGLUE_TAG` | no | `latest` | Image tag: `latest` (releases), a fixed version such as `0.11.0`, or `edge` (newest `main`) |
| `PRIVATEGLUE_PORT` | no | `5000` | Port on the host |
| `PUID` / `PGID` | no | `1000` | User and group that own the data folders |

### Data and backups

| Path | Contents |
|---|---|
| `./data` | SQLite database |
| `./notes` | Markdown notes |
| `./backups` | Backups created from the app |
| `secretkey` volume | Encryption key for stored credentials |

Without the encryption key, stored credentials can't be decrypted. The easiest safe backup is one made by PrivateGlue itself, every day or with **Create backup** under **System & backups**: it contains the database, the key and all notes, and a fresh install can restore it. Keep a copy off the server, see [Off-site backups](https://github.com/marcmylemans/privateglue-public/wiki/Off-site-backups).

### Updating

```bash
docker compose pull && docker compose up -d
```

On Proxmox VE, run `update` in the container. Make a backup first. More in [Updating](https://privateglue.app/docs/updating/).

## Changelog

See [CHANGELOG.md](.source/documentation/CHANGELOG.md) for all changes and versions.

## Support

Something broken or missing? [Open an issue](https://github.com/marcmylemans/privateglue-public/issues/new/choose): issues decide what gets built next. If PrivateGlue is useful to you, a [star](https://github.com/marcmylemans/privateglue-public) helps other people find it.

## License

MIT: free for personal and commercial use. See [LICENSE](LICENSE).
