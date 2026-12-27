# Credentials

Credentials are the usernames and passwords that belong to your environment: the root account of a host, the admin login of a switch, a service account.

## Add a credential

1. Open **Credentials** and click **Add credential**.
2. Give it a title you will recognise, a username if there is one, and the password.
3. Optionally tick the devices it is used on. The box under **Used on devices** lists the first 50 devices by name; type part of a name, IP address or type to find others. Devices you tick stay ticked when you search again.

**Generate** creates a strong random password of the length you choose.

Everything below is optional. A credential with only a title and a password works as before.

## Using a credential

Open it to see the username and password. The password is hidden until you click the eye. The copy button copies it without showing it on screen. The page itself does not contain the password: it is fetched when you click, and that click is in the [activity log](Activity-log). Hidden extra fields and previous passwords work the same way.

A credential linked to a device also shows on that device's page.

## Finding a credential

The list shows 50 credentials at a time, sorted by title. Type in the search box and press Enter to search all of them: the title, the username, the address, the names of linked devices and the tags. The links under the list go to other pages, and the menu next to them shows 25, 100 or 200 at a time. A device or tag filter stays on while you page through.

## Address

Fill in **Address** with where the login is used, for example `https://10.0.10.11:8006`. On the credential page **Open** opens it in a new tab and the copy button copies it.

- Tick a device under **Used on devices** and its addresses are suggested: `https://<ip>:8006` for a Proxmox VE host, otherwise `https://<ip>` and `ssh://<ip>`.
- An address typed without `https://` gets it added.
- Only `https`, `http`, `ssh` and `rdp` addresses get an **Open** button. Anything else is stored and can be copied, but is never a link.
- `ssh://` and `rdp://` links only do something when your computer has an app registered for them.

The address also shows in the credential list on wide screens, and the search box on the list and the search at the top find a credential by it.

## One-time codes

Many admin logins ask for a six-digit code from an authenticator app. Store the secret behind that code with the credential and PrivateGlue shows the current code, so a shared login does not depend on one person's phone.

1. Edit the credential and paste the setup key into **One-time code secret**. That is the text a site shows next to its QR code, often under "can't scan the code?". A whole `otpauth://` link works as well.
2. **Test code** shows the code for what you pasted. Compare it with your authenticator app before you save.

The credential page then shows the code with a countdown. It refreshes by itself and turns amber in its last five seconds, when it is better to wait for the next one.

- The saved secret is never shown again. When editing, an empty field keeps it, a new value replaces it and **Remove the one-time code** deletes it.
- Anyone who can see the password can see the code.
- Only time-based codes work, the usual kind. The code is only right when the server's clock is right.

## Extra fields

For what does not fit a username and a password: an SSH private key, an API token, recovery codes. In the form, use the buttons under **Extra fields** to add one.

| Kind | For | On the credential page |
|---|---|---|
| Secret | One line, such as an API token | Hidden until you click the eye |
| Secret, several lines | Keys and recovery codes | Hidden; opens into a block you can scroll |
| Plain text | A tenant id or account number | Shown as is |

- Every value is encrypted like the password, the plain text kind too.
- Hidden values are not shown in the edit form. Leave the value empty to keep it. To delete a field, use its remove button and save.
- A credential can have 20 extra fields. A name can be 80 characters and a value 16,000.

Use these in place of the notes box for anything secret: the notes are stored as plain text.

## Password age and reminders

The credential page shows when the password was last changed.

- **Remind me to change it** in the form asks for a reminder after 90 days, 180 days or a year. A password that is due gets a **Due for renewal** badge on its page, a **Renew** badge in the list and a place in **Passwords to renew** on the dashboard. Search for `renew` in the list to see only those.
- After a change, the **previous five passwords** stay on the credential page, encrypted, with the same show and copy buttons. That helps when a change never reached the device.
- Saving the same password again does not reset its age.
- PrivateGlue can send a message on the day a password becomes due. See [Notifications](Notifications).
- Credentials from before this existed say **Age unknown** and are not flagged until their password is changed once.

## Tags

Give credentials tags the same way as notes: comma separated in the form, with buttons for tags you already use, most used first. With many tags (one per client, for example) the form shows twelve and swaps them for the tags that match while you type. Click a tag, on a credential or in the list, to see every credential that has it. Above the list you see the ten most used tags; when there are more, the **Find a tag** box next to them finds the rest. The search box on the list matches tag names too: `#proxmox` or just `proxmox`.

Tags are saved in lower case. A credential can have 10 of them. Credential tags and note tags are separate lists.

## How passwords are protected

- Passwords, one-time code secrets, extra fields and previous passwords are encrypted before they are stored. The key is kept apart from the database, in the `secretkey` Docker volume.
- Without that key they cannot be read, by anyone. This is why the key must be part of your backups. See [Backup and restore](Backup-and-restore).
- A backup zip made in the app contains both the database and the key.

## Who can see them

Every account, including read-only, can read every stored password, code and extra field. See [Users and roles](Users-and-roles).

PrivateGlue records who opened a credential and who showed or copied a password. Administrators see that under [Activity](Activity-log) and at the bottom of each credential.

## What it is not

PrivateGlue documents the credentials of your infrastructure next to the devices they belong to. It is not a personal password manager: there is no sharing with people outside, and filling logins in the browser only works through the optional [browser extension](Browser-extension), which is off until you switch it on.
