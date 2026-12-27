# Off-site backups

A backup on the same server is lost together with that server. PrivateGlue can copy each backup to storage of your own that speaks the S3 protocol, such as Backblaze B2, Cloudflare R2, MinIO or a NAS with S3 support, and fetch it back when you need it.

**Only backups with a password are sent.** A backup holds the key to every stored password, so it never leaves your server unprotected.

## Before you start

Write down these outside PrivateGlue, for example in a password manager on your phone or on paper. When the server is gone you cannot read them from PrivateGlue.

- the backup password you are going to set,
- how to sign in at your storage provider, including its second step,
- your PrivateGlue sign-in, and your two-factor recovery codes if you use [two-factor sign-in](Two-factor-sign-in).

Then set the backup password: **System & backups**, **Backup settings**, at least 12 characters. See [A password on your backups](Backup-and-restore#a-password-on-your-backups).

## Set up the storage

Make a **private** bucket and a key that can only reach that bucket. The key needs to list, read, write and delete files.

Both providers below give the first 10 GB of storage for free (checked in December 2026). Prices and limits change, so look at [Backblaze pricing](https://www.backblaze.com/cloud-storage/pricing) or [R2 pricing](https://developers.cloudflare.com/r2/pricing/) first.

### Backblaze B2

1. When you make the account, check the **region** (for example EU Central). Backblaze does not let you change it afterwards.
2. Under **B2 Cloud Storage**, **Buckets**, create a private bucket. Note the **Endpoint** shown with it.
3. Change the bucket's **Lifecycle Settings**. A new bucket keeps all versions of a file forever, so copies that PrivateGlue removes are only hidden and still take up space. Choose **Keep prior versions for this number of days** and enter, for example, 30. With **Keep only the last version of the file** they are cleared sooner.
4. Open **Application Keys** and click **Add a New Application Key**. Allow access to your bucket only, with **Read and Write**.
5. Copy the **keyID** and the **applicationKey**. The applicationKey is shown only once.

| In PrivateGlue | From Backblaze |
|---|---|
| Storage address | `https://` followed by the bucket's Endpoint, such as `https://s3.eu-central-003.backblazeb2.com` |
| Access key | keyID |
| Secret key | applicationKey |
| Region | Leave empty |

How much space you need: with 7 copies kept and hidden versions removed after 30 days, roughly 37 daily backups are stored. In 10 GB that fits a backup of about 250 MB. The size of each backup is shown in the backups list.

### Cloudflare R2

1. In the Cloudflare dashboard, open **Storage & databases**, **R2**. R2 has to be added to your account before you can make a key, also when you stay within the free amount.
2. Create a bucket. Leave public access off.
3. On the R2 overview, click **Manage** next to **API Tokens** and create a token with **Object Read & Write**, applied to your bucket only.
4. Copy the **Access Key ID** and the **Secret Access Key**. The secret is shown only once.

| In PrivateGlue | From Cloudflare |
|---|---|
| Storage address | `https://<account id>.r2.cloudflarestorage.com`, shown with the token. A bucket in the EU jurisdiction uses the `.eu.` address shown there. |
| Access key | Access Key ID |
| Secret key | Secret Access Key |
| Region | Leave empty |

### MinIO or a NAS

Use the address of its S3 service, such as `http://nas.lan:9000`, and a key limited to one bucket. Fill in the region only if your storage asks for one. Storage in the same building does not protect you against fire or theft.

## Turn it on

1. Sign in as an administrator, open **System & backups** and go to **Off-site copies**.
2. Enter the storage address, the bucket and the two keys.
3. Turn on **Copy backups to this storage** and click **Save and test**. PrivateGlue writes a small file, reads it back and removes it. If that fails, nothing is saved and you see why.
4. Click **Create backup** and wait a few minutes. **Last copy** on the panel shows when it arrived, and **Show off-site copies** lists it.

Turn on [scheduled backups](Backup-and-restore#scheduled-backups) too, so there is a fresh copy every day.

## What is copied and removed

- The newest backup with a password, scheduled or made with **Create backup**, is copied within a few minutes. `before-restore` and uploaded backups are not.
- **Keep the newest** applies to scheduled copies: older ones are removed from the bucket. Copies of backups you made yourself stay.
- One copy can be up to 5 GB, the limit for a single upload at most providers.
- Give every install its own **folder** in the bucket, or they remove each other's copies.
- A copy that fails shows on the panel, goes to the activity log and to your [notification](Notifications) channels, and is tried again every hour.

## After losing the server

You need:

- the newest `.pgbackup` file from your bucket,
- its **backup password**,
- a PrivateGlue sign-in from the old install, and the authenticator app or a recovery code if that account used two-factor sign-in.

You do not need the old server, the old `SECRET_KEY` or the storage keys.

1. Sign in at your storage provider's website, open the bucket and the folder (`privateglue` unless you changed it), and download the newest `.pgbackup` file. The date and time are in the name.
2. Install PrivateGlue, the same version or a newer one. See [Installation](Installation) or [Install on Proxmox VE](Install-on-Proxmox). Do not create an account.
3. On the setup screen, choose your file under **Upload a backup**, enter the backup password and click **Restore**. Use this upload box, even when the screen also offers a backup it detected on the new server.
4. Wait for PrivateGlue to restart, then sign in with your old account.
5. Open a stored password to check that it reads.
6. Put your settings back. They are not in a backup: `.env`, or `/etc/privateglue/privateglue.env` on Proxmox. Behind a reverse proxy, see [Reverse proxy and HTTPS](Reverse-proxy-and-HTTPS).
7. Click **Create backup** and check that **Last copy** updates. The off-site settings came back with the restore.

For a large file, see [Large backups](Backup-and-restore#large-backups).

## Restore on a running install

Click **Show off-site copies**, then **Fetch and restore** next to the copy you want. It is put in the backups list and you see what it holds. Nothing changes until you enter your password and confirm. See [Into a running install](Backup-and-restore#into-a-running-install).

## Test it

Try the route above once on a spare machine or virtual machine, before you need it. A restored test install is a full copy: it has your off-site settings, schedule, notifications and integrations. Turn those off there, or remove the test machine when you are done.

## When something goes wrong

| Message | What to check |
|---|---|
| The access key is not known there. | The access key was copied whole and still exists at the provider. |
| The secret key or the region is not right. | Paste the secret key again. Leave the region empty, unless your storage needs one. |
| That bucket does not exist. | The bucket name, and that the address belongs to the same account and region. |
| These keys are not allowed to do this in this bucket. | The key is limited to this bucket and may read and write. |
| The storage address could not be reached. | The spelling of the address, and that the server can reach it. |
| The certificate of the storage address is not trusted. | A NAS or MinIO with a self-signed certificate: give it a trusted certificate. |
| Set a backup password first. | Set one under **Backup settings**. |

## Your keys and your copies

- The two keys are stored encrypted, like other stored secrets, and are part of your backups.
- Someone who takes over your server can use them to remove copies. A key limited to one bucket keeps the damage to that bucket. Keeping an extra copy somewhere else protects against this.
- With a key that may not delete, copies still work and nothing is removed.
