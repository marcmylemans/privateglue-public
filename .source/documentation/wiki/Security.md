# Security

PrivateGlue holds passwords and a map of your network. This page lists what it does to protect them and what is up to you.

## What PrivateGlue does

- Account passwords are stored as salted hashes. Stored credentials and integration tokens are encrypted, with a key kept apart from the database.
- There is no public sign-up. The first account is created at installation, every other account by an administrator.
- A credential page does not contain its password. Each password, hidden field or old password is fetched when someone clicks show or copy, and that is written to the activity log.
- Sign-in attempts are limited per address and per username. A wrong username takes as long to refuse as a wrong password.
- Changing a password signs out every other session of that account.
- Two-factor sign-in with an authenticator app, which an administrator can require. See [Two-factor sign-in](Two-factor-sign-in).
- A record of who opened, copied and changed what. See [Activity](Activity-log).
- AI agents can only connect after an administrator turns that on, only read, and only get a secret that was shared with them on purpose. See [AI agents (MCP)](AI-agents).
- Uploaded files are only ever sent as downloads, so a file can never run as a page inside PrivateGlue.
- Pages only run PrivateGlue's own scripts, and notes are cleaned before they are shown. Images from other sites stay links unless you change that.
- The container runs as an unprivileged user.
- You can sign in through your own OpenID Connect provider, such as Pocket ID. PrivateGlue never matches accounts by email address. See [Sign-in with a provider](Sign-in-with-a-provider).
- Backups can carry a password, and only those are ever copied off the server. See [Off-site backups](Off-site-backups).
- The browser extension is off unless you switch it on, and only fills a login on the address saved with it. See [Browser extension](Browser-extension).
- It works offline and contacts no other service unless you turn on an integration, notifications, off-site copies or a sign-in provider.

## What you should do

1. **Use HTTPS** for anything reachable beyond your own network. See [Reverse proxy and HTTPS](Reverse-proxy-and-HTTPS).
2. **Back up, and protect the backups.** A backup zip contains the database and the key that decrypts it, so set a password on it. See [Backup and restore](Backup-and-restore).
3. **Give accounts sparingly.** Every role can read every stored password.
4. **Turn on two-factor sign-in**, at least for administrators, for anything reachable beyond your own network.
5. **Keep it up to date.** See [Updating](Updating).
6. **Keep `SECRET_KEY` and `.env` private.**

## Things to know

- Two-factor sign-in and sign-in with a provider are off until someone sets them up.
- Attachments and notes are stored as they are, not encrypted. Secrets belong in a credential.
- The activity log is kept for 12 months and stores IP addresses and usernames.
- One install is one environment. To keep customers or teams apart, run one install for each.
- The app connects to addresses that its users enter: device addresses for the live Proxmox and SNMP details, integration addresses, and scan ranges when scanning from the server is on. On a network you share with others, limit what the container can reach.
- Scanning from the server is off unless you turn it on. Leave it off on a shared server.
- With the host-network compose file, PrivateGlue listens directly on the host. Protect the port.

## Reporting a problem

Please report a vulnerability privately, through a security advisory on the [GitHub repository](https://github.com/marcmylemans/privateglue-public), not in a public issue.
