# Install as an app

You can install your PrivateGlue as an app on a phone or computer. It gets its own icon, its own window and no address bar. There is no app store involved and nothing to update: it is your own PrivateGlue, so it is always the same version as your server.

## What you need

- **HTTPS.** Browsers only offer this for an `https://` address, see [Reverse proxy and HTTPS](Reverse-proxy-and-HTTPS). Over plain `http://` you mostly get an ordinary shortcut.
- **A connection to your server.** The app stores no passwords, notes or devices on your phone or computer. Away from home it works when your server can be reached from there, for example over your VPN.

## Install it

Open your PrivateGlue in the browser first. Menu names differ a little between browser versions.

| Device | How |
|---|---|
| Windows, Microsoft Edge | Menu (three dots), **Apps**, **Install this site as an app** |
| Windows, macOS or Linux, Google Chrome | The install icon at the right of the address bar, or the menu (three dots) and look for **Install** |
| Android, Chrome | Menu (three dots), **Add to Home screen** or **Install app** |
| iPhone and iPad, Safari | Share button, **Add to Home Screen** |
| macOS, Safari | **File**, **Add to Dock** |

To remove it, uninstall it like any other app. Your data stays on the server.

## Good to know

- You sign in the same way as in the browser, including two-factor.
- If the server cannot be reached, the app says so and offers **Try again**.
- If an authentication proxy sits in front of PrivateGlue, it must let you reach `/manifest.webmanifest` and `/sw.js` once you are signed in to it.
