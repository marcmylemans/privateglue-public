# Backup and restore

## What a backup contains

A backup is one zip file with:

- the database (devices, credentials, accounts, integration settings),
- the encryption key that protects stored passwords,
- all notes,
- the files attached to devices and notes.

The database also holds the activity log and everyone's two-factor sign-in, so those come back with a restore.

**Treat a backup like a password export.** It holds the encrypted passwords and the key to read them. Store it somewhere only you can reach.

## Create a backup

1. Sign in as an administrator.
2. Open **System & backups**.
3. Click **Create backup**.
4. Download the file from the list and store it off the server.

Backups are also kept in the `./backups` folder next to your compose file. That folder is on the same disk as your data, so it does not protect you against losing the server. Copy backups elsewhere.

## Restore a backup

You can restore a backup into a running install, or into a fresh install from the setup screen. Both work with a backup from this install, from another self-hosted install or from a hosted PrivateGlue instance.

### Into a running install

A restore **replaces everything**: accounts, devices, credentials, settings, the activity log, the encryption key, notes and attached files. Only administrators can do it.

1. Sign in as an administrator and open **System & backups**.
2. Click **Restore** next to a backup in the list, or choose a zip under **Restore from a backup file** and click **Upload**.
3. PrivateGlue checks the backup first and shows what it holds: when it was made and how many users, devices, credentials, notes and files it has. A backup that cannot be restored is refused here and nothing changes. See [Why a backup is refused](#why-a-backup-is-refused).
4. Enter your password, type `RESTORE` and click **Restore this backup**.
5. PrivateGlue first saves the current state as a backup named `before-restore-<date>.zip`, then puts the backup in place and restarts itself. That takes a few seconds.
6. Everyone is signed out. Sign in with an account from the backup.

Changed your mind? The `before-restore` backup is in the list under System & backups: restore that one to go back.

### Into a fresh install

1. Install PrivateGlue in a new folder. See [Installation](Installation). Do not create an account yet.
2. Open PrivateGlue. The setup screen offers **restore a backup**.
3. Upload your backup zip and click **Restore**. Alternatively, copy the zip into the new install's `./backups` folder before opening the page: the setup screen then offers **Restore detected backup** (the newest zip in the folder).
4. PrivateGlue shows **Backup restored** and restarts by itself to load the restored database and encryption key. That takes a few seconds, then the sign-in page opens. Sign in with an account from the backup.

The container or service keeps running during this; only the app inside it reloads. If the page instead asks you to restart, do that by hand: `docker compose restart`, or `systemctl restart privateglue` on a Proxmox install.

### Large backups

An upload for a restore can be up to 2048 MB. To change that, set `PG_RESTORE_MAX_MB` (see [Configuration](Configuration)).

An upload has 5 minutes to arrive. For a large backup over a slow connection, copy the zip into the `./backups` folder instead and click **Restore** next to it in the list: nothing is uploaded then. Proxmox installs made before this version still allow 30 seconds; copying the zip into `/opt/privateglue/backups` works there too.

### Why a backup is refused

PrivateGlue checks every backup before it changes anything. It refuses a zip that:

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
