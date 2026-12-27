# Backup and restore

## What a backup contains

A backup is one zip file with:

- the database (devices, credentials, accounts, integration settings),
- the encryption key that protects stored passwords,
- all notes,
- the files attached to devices and notes.

The database also holds the activity log and everyone's two-factor sign-in, so those come back with a restore.

**Treat a backup like a password export.** It holds the encrypted passwords and the key to read them. Give your backups a [password](#a-password-on-your-backups), or store them somewhere only you can reach.

## Create a backup

1. Sign in as an administrator.
2. Open **System & backups**.
3. Click **Create backup**.
4. Download the file from the list and store it off the server.

Backups are also kept in the `./backups` folder next to your compose file. That folder is on the same disk as your data, so it does not protect you against losing the server. Copy backups elsewhere, or let PrivateGlue do it with [off-site backups](Off-site-backups).

## Scheduled backups

PrivateGlue can make a backup every day. A new install does that from the start: at 03:00 server time, keeping the newest seven. On an install from before this existed it is off until you turn it on.

1. Open **System & backups** and go to **Backup settings**.
2. Turn on **Make a backup every day**, choose the hour and how many to keep, and save. The first one follows within a few minutes.

- Scheduled backups are named `automatic-<date>`. Only those are removed when there are more than you want to keep. Backups you made or uploaded, and `before-restore` ones, stay until you remove them from the `./backups` folder.
- If the server was off at that hour, the backup is made when it is back.
- If a backup fails, for example because the disk is full, the page shows why, the activity log has an entry and every notification channel you turned on gets a message. PrivateGlue tries again every hour and removes no old backups in the meantime.
- Each backup is a complete copy. With many attachments, check that the disk has room for the number you keep.
- With `INTEGRATIONS_SCHEDULER=off` (see [Configuration](Configuration)) no scheduled backups are made.

## A password on your backups

Under **Backup settings** you can set a password of at least 12 characters. From then on every new backup, scheduled or not, is encrypted with it (AES-256) and named `.pgbackup` instead of `.zip`. Such a file is useless to someone who does not know the password.

- **Keep the password outside PrivateGlue.** You need it when the server is gone, and nobody can recover it.
- Restoring on the same install does not ask for it. Another install, or a backup made with an earlier password, does.
- A changed password applies to new backups only. Older files keep the password they were made with.
- To look inside one without restoring it, turn it into a normal zip: `docker compose exec privateglue python -m backend.utils.backup_crypto backups/<name>.pgbackup backups/<name>.zip`. Delete the zip when you are done, it holds the encryption key.

## Off-site copies

PrivateGlue can copy each backup with a password to your own S3 storage, such as Backblaze B2, Cloudflare R2 or MinIO, and fetch it back. Setting it up, and getting your data back after losing the server, is on [Off-site backups](Off-site-backups).

## Restore a backup

You can restore a backup into a running install, or into a fresh install from the setup screen. Both work with a backup from this install, from another self-hosted install or from a hosted PrivateGlue instance.

### Into a running install

A restore **replaces everything**: accounts, devices, credentials, settings, the activity log, the encryption key, notes and attached files. Only administrators can do it.

1. Sign in as an administrator and open **System & backups**.
2. Click **Restore** next to a backup in the list, or choose a file under **Restore from a backup file** and click **Upload**.
3. PrivateGlue checks the backup first and shows what it holds: when it was made and how many users, devices, credentials, notes and files it has. A backup that cannot be restored is refused here and nothing changes. See [Why a backup is refused](#why-a-backup-is-refused).
4. Enter your password (and the password of the backup, if PrivateGlue asks for it), type `RESTORE` and click **Restore this backup**.
5. PrivateGlue first saves the current state as a backup named `before-restore-<date>.zip`, then puts the backup in place and restarts itself. That takes a few seconds.
6. Everyone is signed out. Sign in with an account from the backup.

Changed your mind? The `before-restore` backup is in the list under System & backups: restore that one to go back.

### Into a fresh install

1. Install PrivateGlue in a new folder. See [Installation](Installation). Do not create an account yet.
2. Open PrivateGlue. The setup screen offers **restore a backup**.
3. Upload your backup, fill in its password if it has one, and click **Restore**. Alternatively, copy the zip into the new install's `./backups` folder before opening the page: the setup screen then offers **Restore detected backup** (the newest backup in the folder that has at least one account in it).
4. PrivateGlue shows **Backup restored** and restarts by itself to load the restored database and encryption key. That takes a few seconds, then the sign-in page opens. Sign in with an account from the backup.

The container or service keeps running during this; only the app inside it reloads. If the page instead asks you to restart, do that by hand: `docker compose restart`, or `systemctl restart privateglue` on a Proxmox install.

### Large backups

An upload for a restore can be up to 2048 MB. To change that, set `PG_RESTORE_MAX_MB` (see [Configuration](Configuration)).

An upload has 5 minutes to arrive. For a large backup over a slow connection, copy the zip into the `./backups` folder instead and click **Restore** next to it in the list: nothing is uploaded then. Proxmox installs made before this version still allow 30 seconds; copying the zip into `/opt/privateglue/backups` works there too.

### Why a backup is refused

PrivateGlue checks every backup before it changes anything. It refuses a zip that:

- has a password you did not enter correctly,
- has no database or no encryption key,
- has an encryption key that does not open the passwords stored in its database,
- has no administrator account,
- has a damaged database, or files PrivateGlue does not make,
- needs more free disk space than the server has.

## Move to another server

Moving is a backup on the old server and a restore on the new one, exactly as above. Afterwards, check that a stored password opens: that proves the encryption key came along.

## Backing up the folders instead

You can also copy the install folder (`data`, `notes`, `backups`) with your normal backup tool. If you do, back up the `secretkey` Docker volume as well. The folders without the key give you everything except readable passwords.

To copy the key out of the volume:

```bash
docker compose cp privateglue:/app/secret/secret.key ./secret.key.backup
```

Keep that file as safe as a backup zip.

## What is not in a backup

- The network probe's API key. A restored install creates a new one. Copy it to your probes again (see [Network scan](Network-scan)).
- The list of discovered devices that you have not imported yet.
- Your `.env` file. Keep a copy of it with your backups.
