# Browser extension

A Chrome and Edge extension that fills a login from your own PrivateGlue on the page it belongs
to. It is off until you switch it on, it is not in a browser store and you load it by hand.

## Switch it on

Set `BROWSER_EXTENSION=on` for PrivateGlue and restart it.

- **Docker Compose:** add this line under `environment:` in `docker-compose.yml`, then run
  `docker compose up -d`:

  ```yaml
        BROWSER_EXTENSION: "on"
  ```
- **Proxmox or another install without Docker:** add `BROWSER_EXTENSION=on` to
  `/etc/privateglue/privateglue.env`, then `systemctl restart privateglue`.

Use HTTPS: the extension sends your password to the server. See
[Reverse proxy and HTTPS](Reverse-proxy-and-HTTPS).

## Install it in the browser

1. In PrivateGlue, open your **Profile** and press **Download** under **Browser extension**.
2. Unzip the file into a folder you keep.
3. Open `chrome://extensions` (Edge: `edge://extensions`) and turn on **Developer mode**.
4. Press **Load unpacked** and pick the unzipped `privateglue-extension` folder.
5. Click the PrivateGlue icon, enter the address you open PrivateGlue on and your username, and
   allow access to that address.

It does not update by itself. After you update PrivateGlue, download it again, replace the files
in that folder and press the reload button on the extensions page.

## What it does

- Save an address on a credential (for example `https://192.168.10.2`), or link the credential to
  a device with that address. On that page, click the icon, unlock and press **Fill**.
- **Fill** only happens when you click and only on the saved address. Your server checks that too.
- A page that only looks like a saved address gets a warning and no Fill. So does an `http` page
  for a login saved with `https`.
- On any other page you can search and copy a username, password or one-time code.
- Every fill and copy is in the [activity log](Activity-log).

## Signing in and the PIN

You unlock with your password, plus your two-factor code when you have that on. It locks after
30 minutes without use and when the browser closes.

You can set a PIN (at least 6 characters) for one browser. The server checks it, five wrong tries
remove it and so do 30 days, a password or role change, or **Sign out**. The PIN does not ask for
the two-factor code: it only exists after a full sign-in in that browser.

An account that was made by [signing in with a provider](Sign-in-with-a-provider) has no password,
so it cannot use the extension until an administrator sets one.

## Limits

- Chrome and Edge only (version 116 or later).
- With a self-signed certificate, open PrivateGlue in a tab once and accept it first.
- It fills the page itself, not frames from another address.
- A copied password is cleared from the clipboard after 30 seconds only while the popup is open.
