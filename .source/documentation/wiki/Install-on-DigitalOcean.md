# Install on DigitalOcean

This page takes you from an empty DigitalOcean account to PrivateGlue on its own droplet (a small virtual server), reachable over HTTPS on your own domain name. It uses the normal Docker install from [Installation](Installation), plus the parts a server on the internet needs: a firewall, a certificate and backups.

Plan on about 30 minutes. You need a domain name where you can add a DNS record.

## Create an account

New to DigitalOcean? You can sign up through the PrivateGlue referral link: [m.do.co/c/e03b740d65fb](https://m.do.co/c/e03b740d65fb). Your new account gets DigitalOcean's standard signup credit. Once you have spent and paid $25 there, the PrivateGlue maintainer gets $25 in DigitalOcean credit. It supports the project and costs you nothing extra. When this page was written (December 2026), the signup credit was $5, valid for 90 days. Check [DigitalOcean's signup credit page](https://docs.digitalocean.com/platform/billing/signup-credit/) for the current amount.

Using a normal signup instead changes nothing in the steps below.

## Choose a droplet

In the control panel, click **Create** and then **Droplets**.

| Choice | What to pick |
|---|---|
| Region | The one closest to you and your colleagues. |
| Image | Ubuntu, the newest LTS version. |
| Size | Basic, Regular CPU, the smallest plan with **1 GB** of memory. |
| Authentication | SSH key, not a password. See [Make an SSH key](#make-an-ssh-key) if you do not have one yet. |
| Backups | Turn them on. See [Backups](#backups) below. |
| Hostname | Something you recognise, for example `privateglue`. |

**How big?** One team using PrivateGlue fits comfortably in 1 GB of memory and the smallest disk. Take 2 GB if you plan to run many integrations on short sync intervals or other software on the same droplet. You can resize a droplet later; it is switched off for a few minutes while that happens. Prices are on [DigitalOcean's droplet pricing page](https://www.digitalocean.com/pricing/droplets).

Click **Create Droplet** and note its public IPv4 address.

### Make an SSH key

An SSH key is a pair of files on your own computer: a private key that never leaves it and a public key that you give to the server. Signing in with a key cannot be guessed the way a password can.

On your own computer (Linux, macOS or Windows 10 and 11 in PowerShell; all of them include OpenSSH):

```bash
ssh-keygen -t ed25519
```

Press Enter to accept the file name and choose a passphrase when asked. The passphrase protects the key if someone copies it off your computer.

Then show the public key and paste it into DigitalOcean under **New SSH Key** while you create the droplet:

```bash
cat ~/.ssh/id_ed25519.pub
```

On Windows the file is `C:\Users\<you>\.ssh\id_ed25519.pub`. Only ever share the file that ends in `.pub`.

## Point your domain at it

At the company that manages your domain, add an `A` record:

| Name | Type | Value |
|---|---|---|
| `glue` (or any name you like) | `A` | The droplet's IPv4 address |

This page uses `glue.example.com` as the address. Replace it with yours everywhere below.

DNS can take a few minutes to update. Check it from your own computer with `nslookup glue.example.com`: it should print the droplet's address before you continue to the HTTPS step.

## Set up the firewall

Use a DigitalOcean Cloud Firewall, not only a firewall inside the droplet. Docker opens the ports it publishes past the droplet's own firewall rules (`ufw`), so a cloud firewall in front of the droplet is the reliable way to close everything you did not mean to open.

1. Open **Networking**, then **Firewalls**. Click **Create Firewall**.
2. Inbound rules: keep **SSH** (port 22) and add **HTTP** (80) and **HTTPS** (443). Remove anything else.
3. If you only connect from a fixed address, limit SSH to that address under **Sources**.
4. Leave the outbound rules as they are.
5. Under **Apply to Droplets**, choose your droplet and click **Create Firewall**.

Port 5000, where PrivateGlue itself listens, stays closed. Visitors reach the app through HTTPS only.

## Secure the server

A new droplet lets `root` sign in over SSH. Before you install anything, give yourself your own account, then switch off sign-in as `root` and with passwords. Bots try SSH on every public address within minutes of it going online, so do this first.

### Sign in and update

From your own computer:

```bash
ssh root@<droplet address>
```

Bring the system up to date:

```bash
apt update && apt upgrade -y
```

If it asks about a changed configuration file, keep the version that is installed. Reboot when the upgrade says a restart is needed (`reboot`), wait a minute and sign in again.

### Create your own account

Replace `alex` with the name you want. `adduser` asks for a password: choose a strong one. You will not sign in with it, but `sudo` asks for it.

```bash
adduser alex
usermod -aG sudo alex
install -d -m 700 -o alex -g alex /home/alex/.ssh
install -m 600 -o alex -g alex /root/.ssh/authorized_keys /home/alex/.ssh/authorized_keys
```

The last two lines copy the SSH key you gave DigitalOcean to the new account, so the same key works for it.

**Keep this window open.** Open a second terminal on your own computer and check that the new account works:

```bash
ssh alex@<droplet address>
sudo whoami
```

`sudo whoami` should print `root` after you type the account's password. Only continue when it does. The open `root` window is your way back if something is wrong.

### Switch off root and password sign-in

In the window where you are signed in as `alex`, create a settings file for the SSH server:

```bash
sudo tee /etc/ssh/sshd_config.d/00-hardening.conf > /dev/null <<'EOF'
PermitRootLogin no
PasswordAuthentication no
KbdInteractiveAuthentication no
EOF
```

The `00-` at the start matters: the SSH server uses the first value it reads for each setting. This file is read before the one Ubuntu and DigitalOcean put there.

Check the settings and apply them:

```bash
sudo sshd -t && sudo systemctl reload ssh
sudo sshd -T | grep -E '^(permitrootlogin|passwordauthentication|kbdinteractiveauthentication) '
```

`sshd -t` prints nothing when the file is fine. The last command should show `permitrootlogin no`, `passwordauthentication no` and `kbdinteractiveauthentication no`.

Test from your own computer once more: `ssh alex@<droplet address>` still works and `ssh root@<droplet address>` is refused with `Permission denied (publickey)`. Then close the `root` window. From here on, sign in as `alex`.

### Security updates

Ubuntu installs security updates by itself through `unattended-upgrades`, which is on by default. Check it:

```bash
cat /etc/apt/apt.conf.d/20auto-upgrades
```

Both lines should end in `"1";`. If the file is missing, run `sudo dpkg-reconfigure -plow unattended-upgrades` and answer **Yes**.

Some updates only take effect after a reboot. When `/var/run/reboot-required` exists, run `sudo reboot` at a quiet moment. PrivateGlue and Caddy start again by themselves.

### Optional: fail2ban

With passwords switched off, nobody gets in by guessing. Bots still knock; every attempt lands in the log. [fail2ban](https://github.com/fail2ban/fail2ban) blocks an address for a while after a few failed attempts:

```bash
sudo apt install -y fail2ban
sudo fail2ban-client status sshd
```

Ubuntu's package watches SSH out of the box. Limiting SSH to your own address in the cloud firewall (see [Set up the firewall](#set-up-the-firewall)) is the stronger fix, when your address does not change.

## Install Docker

Install Docker with Docker's own install script, then let your account use it without `sudo`:

```bash
curl -fsSL https://get.docker.com | sudo sh
sudo usermod -aG docker alex
```

Sign out and in again so the new group applies, then check:

```bash
docker compose version
```

It should print a version number.

Being in the `docker` group is as powerful as `root` on this server. That is fine for your own account; do not add other people to it.

## Install PrivateGlue

These are the commands from [Installation](Installation), with one extra line: `PRIVATEGLUE_PORT` makes the app listen on the droplet itself only, so it can only be reached through the HTTPS proxy you add next.

```bash
sudo mkdir /opt/privateglue && sudo chown alex: /opt/privateglue
cd /opt/privateglue
curl -fsSL https://raw.githubusercontent.com/marcmylemans/privateglue-public/main/docker-compose.yml -o docker-compose.yml
echo "SECRET_KEY=$(openssl rand -hex 32)" > .env
echo "PRIVATEGLUE_PORT=127.0.0.1:5000" >> .env
```

Do not start it yet. Without HTTPS the setup screen would be on plain HTTP; that is where you choose the administrator password.

## Add HTTPS

[Caddy](https://caddyserver.com) runs next to PrivateGlue and gets a free Let's Encrypt certificate by itself. Docker Compose reads a file called `docker-compose.override.yml` automatically, so Caddy goes in there and the downloaded compose file stays as it is. That keeps [Updating](Updating) simple.

Create the two files in `/opt/privateglue`. First `Caddyfile`, with your own address:

```
glue.example.com {
    reverse_proxy privateglue:5000
}
```

Then `docker-compose.override.yml`:

```yaml
services:
  caddy:
    image: caddy:2
    restart: unless-stopped
    ports:
      - "80:80"
      - "443:443"
    volumes:
      - ./Caddyfile:/etc/caddy/Caddyfile:ro
      - caddy_data:/data
      - caddy_config:/config

volumes:
  caddy_data:
  caddy_config:
```

Tell PrivateGlue it is behind HTTPS and one proxy (see [Reverse proxy and HTTPS](Reverse-proxy-and-HTTPS) for what these two settings do), then start everything:

```bash
echo "FORCE_HTTPS=true" >> .env
echo "TRUSTED_PROXIES=1" >> .env
docker compose up -d
```

Open `https://glue.example.com`. The first visit can take a few seconds while Caddy fetches the certificate. The setup screen lets you create the first account (it becomes the administrator) or restore a backup from another install.

If the page does not load, `docker compose logs caddy` usually names the cause. The most common one is a DNS record that does not point at the droplet yet.

## Email notifications

DigitalOcean blocks outgoing mail on ports 25, 465 and 587 on every droplet ([DigitalOcean: why is SMTP blocked](https://docs.digitalocean.com/support/why-is-smtp-blocked/)). An email channel under [Notifications](Notifications) that points at a normal mail server on those ports will fail its test. Use a mail provider that accepts SMTP on another port (some offer 2525). Or send alerts through one of the other channels, such as a webhook.

## Backups

Use two kinds of backup. They protect against different things.

**Droplet backups** are copies of the whole disk, made by DigitalOcean. They bring the server back after a broken update or a deleted droplet, with PrivateGlue, its encryption key and Caddy's certificates in one go. Turn them on under the droplet's **Backups** tab if you did not at creation. Weekly is enough for most teams; daily costs a little more. DigitalOcean charges them as a percentage of the droplet price, see [Backups pricing](https://docs.digitalocean.com/products/backups/details/pricing/). DigitalOcean notes that these backups are not encrypted at rest. Stored passwords are encrypted inside PrivateGlue, but the key sits on the same disk, so treat a droplet backup like a password export.

**PrivateGlue backups** are one zip file with everything the app holds. Create one under **System & backups** and download it to a place outside DigitalOcean. That copy still works if you lose the account. It also lets you move to any other server. See [Backup and restore](Backup-and-restore).

## Keep it up to date

Updates work as on any Docker install, from `/opt/privateglue`. See [Updating](Updating). `docker compose pull` also fetches a new Caddy image when there is one. Ubuntu's own security updates arrive by themselves, see [Security updates](#security-updates).

## Next steps

- [Users and roles](Users-and-roles) to add your colleagues.
- [Two-factor sign-in](Two-factor-sign-in), which matters more on a server anyone on the internet can reach.
- [Configuration](Configuration) for the other settings.
