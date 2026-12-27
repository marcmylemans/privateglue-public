# Changelog

All notable changes to **PrivateGlue** will be documented in this file.

---

## Unreleased

## v0.11.0 (2026-12-27)

### Changed
- **Less text on the pages.** Explanation that is still useful now sits behind an ⓘ icon: hover
  over it, tap it or tab to it. The words are shorter and simpler, and repeated subtitles are
  gone. Warnings stay on the page.
- **The AI secrets switch** stays greyed out until AI agents may connect, and turning the first
  switch off also turns this one off when you save.

### Added
- **Sign in with Pocket ID, Authentik, Keycloak, Microsoft Entra ID or another OpenID Connect
  provider.** Off until an administrator sets one up under **Sign-in provider**. Passwords keep
  working. See [Sign-in with a provider](https://github.com/marcmylemans/privateglue-public/wiki/Sign-in-with-a-provider).
- **Off-site copies of backups.** PrivateGlue can copy each backup to your own S3-compatible
  storage, such as Backblaze B2, Cloudflare R2 or MinIO, and fetch one back to restore it.
  Only backups with a password are sent. Set it up under **System & backups**.
- **Install PrivateGlue as an app.** On a phone or computer your browser can now install it with
  its own icon and window. It needs HTTPS and a connection to your server: nothing is stored on
  the device. See "Install as an app" in the guide.
- **Browser extension for Chrome and Edge.** Fills a saved login on the page it belongs to, and
  warns on a look-alike page. Off until the server sets `BROWSER_EXTENSION=on`; you then download
  it from your profile and load it by hand. See "Browser extension" in the guide.
- **Scheduled backups.** PrivateGlue can make a backup every day and keep the newest ones: set
  the hour and the number under **System & backups**. New installs start with this on, and
  the first backup waits until the first account exists. A backup
  that fails shows on that page and goes to your notification channels.
- **A password on your backups.** Optional. Backups are then encrypted as a whole and can only
  be restored with that password. Keep it outside PrivateGlue, nobody can recover it.
- **Proxmox installs behind a reverse proxy.** The install script and its guide page now tell
  you which two settings to change.

### Fixed
- **Empty strip in cards** that stand side by side, on the dashboard and other pages.
- The first screen of a new install left out how large a backup you may upload.
- An empty CSV file gave an error page.
- The SNMP page of a device without a type gave an error page.
- A credential could be linked to the same device twice. Double links are removed when the
  new version starts.
- The device box on the credential and note forms kept saying "Loading devices…" in a browser
  without JavaScript.

### Security
- **Sign out now works with "Keep me signed in".** Before, the browser stayed signed in after
  Sign out when that box was ticked. Sign out once more after updating.
- **Passwords are no longer part of the credential page.** The password, hidden extra fields
  and previous passwords are fetched when you click show or copy, and each of those clicks is
  written to the activity log by the server.
- **Fetching Proxmox details is stricter.** It takes an editor or administrator and a click on
  the button, you see and choose which credential is used, and the host's certificate is
  checked before the password is sent. A click on a prepared link can no longer start it.
- **SNMP details are for editors and administrators.** Read-only accounts can no longer make
  the server contact devices.
- **Images from other sites in notes are links.** Opening a note no longer tells another site
  who reads it.
- Sign-in takes the same time for a username that does not exist, so usernames cannot be
  guessed from the response time.
- A "keep me signed in" cookie of a deleted account can no longer sign in to an account
  made after it.
- After you change the server address of the email channel, the ntfy channel or an
  integration, type its saved password or token again. It is no longer sent to a new
  address by itself.
- With two-factor sign-in required, an AI agent token of an account that has not set it up
  is paused until it has.
- With `NOTIFICATION_TARGETS=public`, a connection is only opened to an address that passed
  the check.
- Three unused addresses that could add, change or delete a credential without a trace in the
  activity log are gone.

### Improved
- **Two people editing the same thing no longer overwrite each other.** When someone else saved
  the same device, credential or note while you had it open, PrivateGlue tells you, saves
  nothing and keeps what you typed. Save again to replace the other version.
- **CSV files from Excel import as they are.** Files with semicolons or tabs, in the Windows
  character set, or with `.CSV` in capitals are now read correctly. Rows without a hostname
  are skipped and counted.
- **Importing a CSV file twice no longer doubles your devices.** Rows with a hostname that is
  already in the list are skipped and named. Tick **Also add hostnames that already exist** if
  two devices really share a name.
- **Search ignores accents as well as capitals.** Searching for `ecole` or `école` finds
  `ÉCOLE-NAS`, in devices, credentials, notes and AI agent lookups.
- **Lists sort the way people count.** `dev-2` comes before `dev-10`, and `10.0.0.9` before
  `10.0.0.100`.

### Good to know when updating
- Scheduled backups are off on an install you update. Turn them on under **System & backups**,
  **Backup settings**.
- Proxmox VE hosts with their standard self-signed certificate: tick **Accept a self-signed
  certificate** when you fetch details.
- Do your notes show images from another site? Set `NOTE_IMAGES=remote` to keep that.

### Documentation
- **The SNMP settings are documented.** `SNMP_COMMUNITY` and `SNMP_PORT` decide how the device
  page reads interfaces and VLANs. The app already pointed at `SNMP_COMMUNITY`, the guide did not.

## v0.10.2 (2026-12-19)

### Security
- **Docker image ships the latest Debian security fixes.** The image now installs Debian's
  security updates when it is built, so a release no longer waits for the Python base image
  to be rebuilt. The first image with this change includes the December 2026 OpenSSL and
  glibc fixes (Debian DSA-6682-1 and DSA-6693-1).

### Good to know when updating
- Nothing to do by hand. Docker: `docker compose pull` and `docker compose up -d`. Proxmox
  VE script: run `update` in the container. Your data, settings and backups stay as they are.

## v0.10.1 (2026-12-14)

### Added
- **Settings for a ready-made first start.** `PG_TWO_FACTOR_MIN=admins` makes two-factor
  sign-in required for every admin and keeps it that way. `PG_BASE_URL` fills in the address
  of your PrivateGlue for links in notifications. The `PG_MAIL_RELAY` settings set up the
  email channel through a mail relay on the same private network. All are off unless you set
  them. See Configuration in the user guide.
- **Restore a backup in a running install.** Under System & backups, click Restore next to a
  backup or upload a zip. PrivateGlue checks the backup first (its encryption key must open
  its stored passwords), shows what it holds and asks for your password before it replaces
  anything. It keeps a copy of the current state as a `before-restore` backup, then restarts
  and signs everyone out. Backups from a hosted PrivateGlue instance restore the same way.
- **Optional cap on accounts.** The new setting `PG_MAX_USERS` limits how many accounts an
  install may have, read-only ones included. Under Users you see "3 of 5 users", and Add user
  goes away at the limit. Nobody loses access when there are already more accounts. Not set
  means no limit, as before.

### Good to know when updating
- Nothing to do by hand.
- Restoring now accepts backups up to 2048 MB (it was 5 MB on the setup screen). The limit is
  the new optional setting `PG_RESTORE_MAX_MB`. Requests may now take up to 5 minutes before
  the server gives up, so a large upload is not cut off.

### Documentation
- **New guide page: Install on DigitalOcean.** From an empty account to PrivateGlue on a droplet
  with a cloud firewall, SSH key sign-in with root and password login switched off, HTTPS through
  Caddy, a note on blocked mail ports and backups.

### Fixed
- **`NOTIFICATION_TARGETS=public` can no longer be tricked by a changing DNS answer.** It used
  to check a webhook, ntfy or mail server name and then connect, which looked the name up a
  second time. A name that answered with a public address first and an internal one next got
  through. Now the address each connection actually reaches is checked too, and the
  connection is closed before anything is sent if it is internal. With this setting,
  notifications no longer go through `HTTP_PROXY`/`HTTPS_PROXY`.
- **The setup screen restores the newest backup** in the backups folder, not a random one.

## v0.10.0 (2026-12-14)

### Added
- **Ready for hundreds of clients.** With a tag or location per client, pages no longer list
  them all. The credential form suggests twelve tags and finds the others as you type, the
  credential list shows the ten most used tags with a **Find a tag** box for the rest, and
  the device list filters on location with a type-to-find box once there are more than 50.
  Search results open with links to each group. Big numbers get separators (15,162).
- **Notes with hundreds of clients.** The notes list shows the twelve most used tags with a
  **Find a tag** box for the rest, pages folder rows together with the notes and keeps the
  folder tree to twelve subfolders per level ("643 more folders"). The search box above the
  list also finds folder names and linked device names, and the device dropdown makes way
  for that search once more than 50 devices have notes. Each row shows one tag and how many
  more. The note editor suggests twelve tags, the ones used in the same folder first, and
  finds the others as you type.
- **Lists fit on a phone.** Device and credential rows stay on one line, the credential's
  username moves under its title and the tag filter scrolls sideways instead of filling the
  screen.
- **Folders for notes.** Keep notes apart per client, site or topic: `Clients/Acme`,
  `Homelab/Network`, up to four levels deep. Pick or type a folder when you write a note,
  change it to move the note, and browse folders in the list next to the notes. Notes can now
  be renamed too, and two notes in different folders can share a title. Folders are real
  folders in `./notes`. Links, attachments and the activity log follow a note when it moves.
- **A tidier notes list.** Notes show as compact rows instead of cards. A folder opens like
  a file browser, with its subfolders on top, and a folder can be renamed or moved with
  everything in it. On a phone a note's text now comes before its attachments.
- **GitHub notes sync keeps folders.** Push and pull now include notes in folders, in the
  same folders on both sides. A note you move or rename is moved on the other side at the
  next sync, as long as the old copy there was not changed in the meantime.
- **Notifications.** PrivateGlue can send a message by email, ntfy or webhook when a date to
  watch runs out (30, 7 and 1 day before, and on the day) or a password becomes due. Choose
  one daily summary or one message per item for each channel. Optional alerts for repeated
  failed sign-ins, a new administrator and two-factor sign-in being turned off. Set it up
  under Administration, Notifications. A message never contains a password or code.
- **Access for AI agents (MCP).** AI tools can look things up in PrivateGlue: devices, notes,
  dates to watch, and the credentials someone shared with them by ticking "AI agents may read
  this". Credentials that are not shared are invisible to agents. Read-only, with a personal
  token from your profile page, and off until an administrator turns it on. A shared
  credential's secret is only readable when an administrator allows it.
  Every call is in the activity log.

### Good to know when updating
- Nothing to do by hand. Notifications and AI agent access are off until you turn them on.
- New optional settings for a server you share with others: `NOTIFICATION_TARGETS`, `MCP` and
  `MCP_SECRETS`. See the Configuration page of the guide.
- On the first start, PrivateGlue links attachments and activity of notes to each note's
  fixed id instead of its file name. It makes a backup first, named
  `backup-<date>-before-note-folders.zip` in your backups. Old links to notes still work.
- After this update, going back to an older version is not supported. An older version does
  not see notes in folders, and it loses track of every note's attachments and activity,
  because those now follow the note's id. If you must go back, start the older version on an
  empty install and restore `backup-<date>-before-note-folders.zip` there. Anything you
  changed after the update is not in that backup.
- The first GitHub notes push after this update sends every `.meta.json` file once, because
  each note now has its id in it.

### Fixed
- **Faster note pages with thousands of notes.** Opening the note editor or a new note
  looked through the whole notes folder up to four times per page; it now does it once.
  With 2,000 notes the editor opens in 16 ms instead of 78 ms, and the notes list in 25 ms
  instead of 34 ms.
- **A note folder with a space in its name opens again.** A folder copied into `./notes` by
  hand, such as `Clients/Client 042`, showed in the folder list but opened empty.
- **The notes list loads fast with many notes.** It shows 50 notes at a time, last changed
  first or by name, and its search box now searches names, tags and text across all notes.
  Before, every note was opened and shown at once: with about 2,000 notes the page took
  half a second and grew to almost 2 MB. Notes changed outside PrivateGlue, by hand or by a
  GitHub pull, still show up straight away.
- **Long credential and device lists load fast.** Both lists now show 50 rows at a time
  (25, 100 or 200 if you prefer) and the search box searches the whole list on the server.
  Before, every row was sent at once: with thousands of credentials the page took many
  seconds and could time out. Device column sorting now sorts the whole list too.
  Filters on device, tag, type and location stay on while you page through.
- **Credential and note forms open fast with many devices.** The device box on these forms
  shows the linked devices and a search: with nothing typed it lists the first 50 devices
  by name, type to find others. Before, every device was put on the form, which made it
  several megabytes with thousands of devices. The device filter on the notes list now
  offers the devices that have notes.
- **Credential list, credential page, dashboard and search stay fast with thousands of
  items.** The credential list and page now read tags and password reminders only for the
  credentials on screen, and the dashboard counts devices and passwords to renew in the
  database instead of loading them all. Search shows the first 25 devices, credentials and
  notes with the total for each, and links to the full device and credential lists for the
  rest. Before, a short search term could build a page of several megabytes and take
  seconds.
- **Backups are a clean copy of the database, even while people are working.** The backup
  now copies the database with SQLite's own backup method instead of reading the file as
  it is. A backup made while someone saves a change can no longer catch it half written.
  The zip has the same layout as before, so older and newer backups restore the same way.
  During a backup the copy briefly needs as much free disk space as the database itself.
- **Scan from this server works when Docker runs in an unprivileged LXC.** On some hosts,
  such as Docker inside an unprivileged Proxmox container, ping was refused for the app and
  the scan found nothing. The image now gives ping the permission it needs itself.

### Changed
- **Every note gets a fixed id.** It is stored in the note's `.meta.json` file, so a note keeps
  its links, attachments and activity when you move or rename it.
- **Plainer wording in a few messages.** Sign-in, sign-up, CSV import and error messages
  say "sign in" throughout and drop filler. The error page now points to the server logs,
  which fits a Proxmox install as well as Docker. The demo banner no longer promises an
  hourly reset.

## v0.9.0 (2026-11-26)

### Fixed
- The "Roadmap" link under System & backups pointed to a page that was no longer kept up to
  date. It is replaced by links to the guide and to "What's new" on privateglue.app.

### Added
- **What's new** is now a page in the guide (privateglue.app/docs/changelog), with what each
  version brought.
- **Address on a credential.** Give a credential an address such as `https://10.0.10.11:8006`
  and open it in a new tab or copy it. It shows in the credential list, and a device gets
  "Open web interface" and "Copy SSH command" buttons.
- **One-time codes.** A credential can store the secret behind a two-factor login and shows
  the current six-digit code, ready to copy, so a shared login no longer depends on one
  person's phone.
- **Extra encrypted fields** on a credential, for an SSH private key, an API token or recovery
  codes. Each one is hidden until you show it and can be copied without showing it.
- **Password age and reminders.** A credential shows when its password was last changed. Ask
  for a reminder after 90 days, 180 days or a year; due passwords show on the dashboard and in
  the list. The previous five passwords are kept, encrypted, on the credential page.
- **Tags on credentials**, like the ones on notes, with a tag filter on the list.
- **Attachments.** Devices and notes can hold files such as a config export, a warranty PDF or
  a rack photo: 20 files of up to 5 MB each, included in backups.
- **Dates to watch.** Record warranty, support, licence and certificate end dates on a device.
  "Running out soon" on the dashboard lists what has expired or ends within 60 days.
- **Activity log** for administrators: who signed in, opened a credential, showed or copied a
  password and changed what, with filters and a CSV export. Each credential shows its recent
  activity. Passwords are never written to the log.
- **Two-factor sign-in.** Turn it on in your profile: after your password you type a code from
  an authenticator app, with ten recovery codes for when your phone is not at hand.
  Administrators can require it for admins or for everyone, and reset it for someone who lost
  their phone.

### Changed
- When a credential cannot be saved, the form comes back with what you typed. Before, it came
  back empty.
- Uploading a file that is too large now gives a clear message for attachments.

### Good to know when updating
- On the first start, PrivateGlue links attachments and activity of notes to each note's
  fixed id instead of its file name. It makes a backup first, named
  `backup-<date>-before-note-folders.zip` in your backups. Old links to notes still work.
- After this update, going back to an older version is not supported. An older version does
  not see notes in folders, and it loses track of every note's attachments and activity,
  because those now follow the note's id. If you must go back, start the older version on an
  empty install and restore `backup-<date>-before-note-folders.zip` there. Anything you
  changed after the update is not in that backup.
- The GitHub notes sync does not sync notes in folders yet.
- Nothing to do by hand. New tables are created at start-up, and attachments are stored inside
  the existing data folder.
- The Docker image and the Proxmox install pick up one new library by themselves (`segno`, for
  the QR code of two-factor sign-in).

## v0.8.2 (2026-11-25)

### Fixed
- **UniFi: a filled-in username and password are now used.** In v0.8.1 they were ignored while
  "Sign in with" still said "API key", and the test answered "Fill in the API key". The settings
  page now also shows only the fields of the way you chose.

## v0.8.1 (2026-11-25)

### Added
- **UniFi: sign in with username and password.** The self-hosted UniFi Network Server cannot
  create API keys, so the integration could not be used with it. Choose "Username and password"
  under "Sign in with" and use a local, view-only account. Signing in with an API key keeps
  working as before.

## v0.8.0 (2026-11-24)

### Added
- Versions now follow one scheme, `vBIG.SMALL.FIX` (for example `v0.8.0`), so every release
  also gets its own Docker image tag. The four-part versions `v0.7.0.1` to `v0.7.0.3` were
  the last of their kind.
- **More names in a scan from the server.** Besides DNS, the scan now asks each device for
  its NetBIOS name (Windows, NAS, Samba) and its mDNS name (Apple, Linux, printers). Devices
  that showed as a bare IP address now often show with their name.
- The server itself now shows with its MAC address in the scan result.

## v0.7.0.3 (2026-11-24)

### Changed
- **Scanning from the server is now a switch in the app.** An administrator turns it on under
  Devices > Discovered, without editing `.env` or restarting. It is still off by default.
  `ALLOW_SERVER_SCAN=true` keeps working and keeps it on. New: `ALLOW_SERVER_SCAN=never`
  keeps it off and hides the switch, for a server you share with others.

### Changed
- The user guide is now also published at https://privateglue.app/docs, with search. It is
  built from the same pages as the wiki and follows every release.

## v0.7.0.2 (2026-11-14)

### Fixed
- **Restoring a backup now takes effect by itself.** The app reloads after a restore, so the
  restored accounts and stored passwords work straight away. Before, the old database and
  encryption key stayed in use until someone restarted the container, and the notice that
  asked for it was easy to miss. A "Backup restored" page shows while it reloads.

### Removed
- The unused `/admin/restore` address. It could replace the database of a running install
  with a backup file from the backups folder. Restoring is only offered on the setup screen
  of a new install.

## v0.7.0.1 (2026-11-14)

### Added
- **Install on Proxmox VE without Docker.** One command in the Proxmox shell creates an LXC
  container and installs PrivateGlue in it as a systemd service, built on the community-scripts
  engine. `update` inside the container moves to the newest release and keeps your data. See
  "Install on Proxmox VE" in the guide.
- `PRIVATEGLUE_HOME`: the folder that holds data, notes, backups and the encryption key, for
  installs without Docker. The default is `/app`, so Docker installs do not change.
- Every release now comes with `privateglue-<version>.tar.gz` on the public repo: the app
  without Docker files or tests, which is what the Proxmox script downloads.

### Security
- **Sign-up is closed after the first account.** `/register` only works on a new install to
  create the first admin. Before, anyone who could reach the login page could create a
  read-only account, and read-only accounts can read every stored password. Admins create
  accounts under Users.
- Changing a password (or an admin changing a user's role or password) signs out every other
  session of that user.
- "Must change password at next sign-in" is now enforced: the user can reach nothing else first.
- The last administrator can no longer delete their own account (that would reopen the setup
  wizard for the next visitor).
- Signing out and creating a backup need a button press (POST). A link or an image in a note
  can no longer trigger them.
- Pages send a Content-Security-Policy: only the app's own scripts run. External images in
  notes still load over https; plain http images no longer do.
- Pages are no longer stored in browser or proxy caches.
- Redirects after sign-in and after a "no permission" message only go to pages of this app.
- The username check no longer answers anonymous visitors.
- Extra login rate limit per username (20 attempts an hour), next to the existing limit per address.
- New `TRUSTED_PROXIES` setting so rate limits see real visitor addresses behind a reverse proxy.
- Probe results are reduced to the known device fields before they are kept.
- Proxmox fetch errors no longer show internal details on the page.

- Updated Flask, Markdown, bleach, cryptography and requests to versions without known
  vulnerabilities (21 known issues in the old versions).

### Added
- **A user guide.** Installing, configuration, updating, backup and restore, reverse proxy,
  users, devices, network scan, integrations, notes, credentials, security and
  troubleshooting. It is written in `documentation/wiki` and published to the wiki of
  privateglue-public on every release.
- **Scan from this server.** Administrators can scan a private network straight from
  PrivateGlue under Devices > Discovered, without the separate probe. The result lands in
  the same review list. It is off unless you set `ALLOW_SERVER_SCAN=true`, only accepts
  private ranges and at most 1024 addresses per scan, and can also find machines that do
  not answer ping by trying a few common ports.
- **`docker-compose.host.yml`**: runs PrivateGlue on the host network. The scan needs that
  to see MAC addresses. It uses the same folders and key volume, so you can switch an
  existing install by swapping the compose file.
- The image now contains `ping` and `ip` for the scan.

### Changed
- **Every way to add devices is now in plain sight.** The device list has an Import menu
  (CSV file, network probe, sync from another system), the Add device page shows the same
  options next to the form, and so do the empty device list and the dashboard's New menu.
- The Discovered devices page always explains the probe in three steps, with a download
  link, the address and (for administrators) the key. Before, it was an empty page until a
  probe had already run.
- Device list: click a column header to sort. Administrators can tick several devices and
  delete them in one go, which helps after an import brought in too much.
- A device that came from an integration shows "Synced from" with a link to its record in
  the other system.
- Integrations: each one has a setup guide that opens inside the app, and Test connection
  and Sync now sit next to the settings instead of below them, with the current state.
- The device page's "Integrations" panel (live Proxmox and SNMP details) is now called
  "Live details", so it is not confused with the Integrations page.
- System page: the probe key row points to where the key is managed.

### Fixed
- Network probe: discovered devices no longer come and go between page loads. The list was
  kept in memory by whichever worker received it; it is now stored in the data folder and
  shared by all workers, and survives a restart.
- Network probe: importing can no longer pick the wrong devices when the probe sends a new
  list while the review page is open.

### Changed
- Existing installs: one column is added to the user table automatically on start. Everyone
  stays signed in.

### Added
- Network probe set-up for administrators under Devices > Discovered: the address, the API
  key (hidden until shown, with a copy button) and a button to create a new key. Before, the
  key could only be read from a file in the data volume.
- "Clear list" on the discovered devices page, and the time the list was received.
- The probe API answers with a readable JSON error and only keeps entries with a valid IP address.
- Integrations (Administration > Integrations, admins only): a common home for modules that
  connect PrivateGlue to other systems. Per integration: settings, test connection, sync now,
  an optional automatic schedule and a run history. Tokens are stored encrypted. Everything
  is off until you turn it on. See `documentation/integrations/README.md`.
- First five integrations, all off until you turn them on. Each has its own page under
  `documentation/integrations/`:
  - **NetBox**: imports devices and, optionally, virtual machines from NetBox 3.7 to 4.x
    (read-only, v1 and v2 tokens, status, site and tag filters).
  - **Proxmox VE**: imports cluster nodes, virtual machines and containers with a read-only
    API token.
  - **UniFi Network**: imports UniFi gateways, switches and access points, and optionally
    connected clients, using an API key.
  - **Microsoft Intune**: imports managed devices (name, serial, MAC, OS, version, type)
    through Microsoft Graph with a read-only app registration.
  - **GitHub notes sync**: pushes your notes to a GitHub repository as backup and history,
    or pulls them from one. One direction per run, nothing is ever deleted.
- `INTEGRATIONS_SCHEDULER=off` turns off automatic syncs.

---

## [0.6.8-BETA2] - 2025-05-20

### Added
- Automatic database upgrade logic for SQLite:
  - Adds missing columns (like `mac_address`) on container startup.
  - Ensures compatibility with SQLAlchemy model changes without manual migration.
- Improved startup flow in `app.py` to run `check_and_upgrade_database()` before `db.create_all()`.

### Fixed
- Startup crash due to missing `mac_address` column in `Device` model after upgrading container.

### Notes
- This is a temporary solution for SQLite users until full Alembic integration.
- Future schema changes should transition to Alembic migrations for production readiness.


---

## v0.6.8-beta – 2025-05-19

### Added

- Network Device Discovery Workflow:
    - CSV import with header mapping and encoding fallback
    - Search bar enabled with `/search` route
    - Standalone network probe (Python/Windows exe) for device discovery ([PrivateGlue-Probe](https://github.com/marcmylemans/PrivateGlue-Probe))
    - Backend API `/api/discovered-devices` for probe results, secured with API key
    - UI for reviewing/importing discovered devices (checkboxes, select all, selective import)
    - System info page improvements: API key display (with copy button), version from container tag or git
    - Documentation for probe usage, security, and build in PrivateGlue-Probe/README.md

### Changed

- Automated API key generation and persistent storage for probe API
- System info page now prefers container version (`APP_VERSION` env) over git tag

### Fixed

- Robust CSV import field mapping and error handling
- UI/UX for device import and discovered devices review

---

## [0.6.8-beta] – 2025-05-19

### Added

- Network Device Discovery Workflow:
  - CSV import with header mapping and encoding fallback
  - Search bar enabled with `/search` route
  - Standalone network probe (Python/Windows exe) for device discovery (see [PrivateGlue-Probe](https://github.com/marcmylemans/PrivateGlue-Probe))
  - Backend API `/api/discovered-devices` for probe results, secured with API key
  - UI for reviewing/importing discovered devices (checkboxes, select all, selective import)
  - System info page improvements: API key display (with copy button), version from container tag or git
- Documentation for probe usage, security, and build in PrivateGlue-Probe/README.md

### Changed

- Automated API key generation and persistent storage for probe API
- System info page now prefers container version (`APP_VERSION` env) over git tag

### Fixed

- Robust CSV import field mapping and error handling
- UI/UX for device import and discovered devices review

---

## [0.6.7-beta] – 2025-04-28

### Added

- Experimental Proxmox Auto-Fetch:
  - Detect Proxmox VE by OS field and prompt to link credentials
  - Pull host summary (CPU, memory, uptime), VM and LXC stats, storage pools via Proxmox API
  - Human-friendly units (GiB, “3 d 4 h 15 m”, etc.) with graceful fallbacks
- Import Devices wizard:
  - “Import Devices” button on the devices list
  - Downloadable CSV template matching device model fields
  - CSV upload form to bulk-create devices

### Changed

- Moved “Delete” action off the device list into the edit/detail views
- Enhanced credential form to prefill title, username, and pre-select linked devices

### Fixed

- Robust byte-formatting guard to handle non-numeric or nested memory fields

### Removed

- Direct “Download CSV Template” button (now part of the import wizard)

---

## [0.6.6-beta2] - 2025-04-25

### Fixed

- Disable /profile access for demo user

---

## [0.6.6-beta] - 2025-04-25

### Added

- New **About / System Info** page (admin-only) with:
  - App version, mode (Demo/Production), and current time
  - Database engine and counts for users, devices, notes, credentials
- Icon added for About page in the navbar (admin dropdown)

### Fixed

- Visibility issue for linked notes on device detail pages
- Resolved several Flask `NameError` and `BuildError` exceptions
- Corrected `datetime` usage in the system info page

---

## [v0.6.5-demo] - 2025-04-24

### Added

- Demo mode support (`DEMO_MODE=True`) via environment variable:
  - Displays a persistent banner warning that the instance resets hourly.
  - Adds a custom footer with a "Powered by DigitalOcean" badge and GitHub project link.
  - Pre-fills demo login credentials on the login screen (read-only/editor access).
- Footer now shows in all views with clean styling in both light/dark modes.

### Changed

- Restructured footer layout to be visually cleaner and more aligned with GitHub’s aesthetic.
- Improved context processor to cleanly inject `DEMO_MODE` for all templates.

### Notes

- This version is intended for preview and testing purposes only.
- Do **not** use this version in production.

---

## [0.6.5] - 2025-04-23

### Added

- Custom 404 and 403 error pages with clean layout
- Placeholder view for `/search` ("Coming soon")

### Improved

- UI/UX overhaul across the app to match GitHub’s aesthetic
  - Updated layout and spacing in devices, credentials, and notes views
  - Redesigned dashboard card layout
  - First-run setup and registration pages made more user-friendly
- Dark mode markdown preview in note editor
- Registration form now includes:
  - Live username availability check
  - Color-coded password strength feedback

### Fixed

- Form layout and spacing consistency
- Flash messages and live previews working across light/dark themes

---

## [v0.6.4] - 2025-04-23

### Added

  - Role-Based Access Control (RBAC):
  - `admin_required`, `editor_required`, and `readonly_required` decorators.
  - Credential create/edit/delete requires editor rights.
  - Admin panel (backup/restore) restricted to admins only.

- Session Expiration Handling:
  - Sessions now expire unless "Remember Me" is checked during login.
  - Default expiration is set to 1 hour (`app.permanent_session_lifetime`).
  - Graceful fallback for non-persistent sessions on restart or logout.

### Changed

  - Centralized SQLAlchemy `db` import across route modules using:
  `from backend.models.devices import db`

### Removed / Postponed

  - Macro-based role button visibility was removed due to template context issues (`current_user` undefined).
  - Logged for future UI/UX sprint.

### Verified

- All core RBAC protections tested with all roles.
- Admin-only backup and restore functionality revalidated.
- Session logic functions correctly with or without persistent login.

---

## [0.6.3] - 2025-04-22

### 🚀 Added

- **Backup Feature (Admin only)**:
  - Creates a ZIP archive containing:
    - `app.db` database
    - `secret.key` Fernet encryption key
    - All `.md` notes and `.meta.json` file
  - Files stored under `/app/backups/` (bindable via Docker)
  - Flash message now includes a **direct download link** to the ZIP file.

- **Restore Feature during First Run**:
  - Detects if users are missing and a backup is available.
  - Allows automatic or manual upload and restore of ZIP backups.
  - UI prompts restoration or skips to registration.
  - Friendly error handling and validation.
  - Admin-only route also supports manual upload and restore.

- **Optional graceful shutdown** after backup restore to reinitialize encryption and DB state.
  - Works in local development mode using `os.execv` or `werkzeug` shutdown logic.

- **Admin Panel Placeholder**: Framework ready for future admin-only tools (e.g., audit logs, system info, etc.)

- **Documentation Directory**: Created `/documentation/` folder structure inside private repo to prepare for:
  - Markdown-based internal documentation
  - Dev logs, architecture plans, and technical write-ups
  - Central location for changelog and system planning

### 🔧 Changed

- Backup now includes `.meta.json` for note metadata
- Routes and templates cleaned up for first-run wizard
- Improved Docker Compose setup for:
  - Optional health checks
  - Proper volume mounts for `/app/backups`, `/app/data`, `/app/notes`, `/app/secret`
- Changelog relocated to `documentation/changelog.md`

### 🐛 Fixed

- FileNotFound errors when backup folder was missing
- Restore logic not detecting uploaded file on first run
- Skip button triggering unwanted file validation
- User experience flow issues in first-time setup
- Legacy SQLAlchemy warning on `User.query.get()` (now adjusted)

---

## [0.6.2] — 2025-04-20

### ✨ Added

- Dashboard tile for "Credentials" with total count and quick access buttons
- "Recently Linked Credentials" section showing up to 5 most recent entries
- Flash message for "Password copied to clipboard"
- Fernet key fallback generation if `secret.key` is missing
- Improved clipboard and password reveal behavior

### 💄 Changed

- Aligned credential index layout with device/note style
- Polished credential filtering dropdown and routing logic
- Restored session-based filtering on device index page
- Unified UI spacing and button alignment on dashboard

### 🐛 Fixed

- Password decryption failures due to invalid encoding
- Prefilled title missing when adding credentials from a device
- Missing route for "Clear Filters" in credentials view
- Misc. inconsistencies in filter dropdown display

---

## [0.6.1] — 2025-04-20

### ✨ Added

- **Password Manager Module**: Create, edit, and manage encrypted credentials
- **Multi-device Linking**: Credentials can be linked to multiple devices
- **Password Visibility & Clipboard Copy**: Toggle and copy password on view
- **Password Generator**: Customizable password generator
- **Fernet Encryption**: All passwords are encrypted at rest
- **Auto Key Generation**: Automatically creates and persists `secret.key` in Docker volume
- **Dark Mode Enhancements**: Improved badge and flash message readability
- **Device Context Support**: Auto-prefill title when adding credential from a device
- **Flash Feedback**: Copy-to-clipboard actions now use flash messages

### 💄 Changed

- Refactored encryption logic and error handling
- UI refinements across credential-related forms and views

### 🐛 Fixed

- Proper handling of encrypted password bytes
- Fixed Fernet-related errors (duplicate encoding, padding issues)
- Corrected credential title prefill logic

---

## [0.6.0] — 2025-04-20

### ✨ Added

- Credential Manager:
  - Secure storage with encryption
  - Multi-device linking
  - Visibility toggle and copy functionality
  - Built-in password generator
- Credentials in navigation bar
- Device view now shows linked credentials

### 💄 Changed

- Refactored credential routes to support view/edit/delete
- Improved flash message consistency
- Better error handling for invalid credentials

### 🐛 Fixed

- Incorrect field reference (`name` → `title`)
- Errors when credentials lacked linked device data
- Dark mode filter and contrast issues

---

## [0.5.0] — 2025-04-19

### ✨ Added

- Device–Note linking with full roundtrip
- Live Markdown preview in note editor
- Device view shows linked notes
- Session-based filtering for notes and devices
- Dark/light mode toggle with auto-detect
- Authentication system (login/logout UI)
- Device cloning functionality

### 💄 Changed

- Complete Bootstrap 5 UI overhaul
- Improved layout and navigation
- GitHub-style Markdown display
- Custom dark mode CSS

### 🐛 Fixed

- Persistent Docker volumes
- Visibility issues in dark mode
- Metadata filename cleanup (`.md.md`)
- Broken route references

---

## [0.3.0] — 2025-04-19

### ✨ Added

- Global search from navbar
- Enhanced navbar styling and navigation
- Multi-device support for notes
- Tag filtering with badge UI
- Device filter (type/location) with session persistence
- Linked devices displayed on notes
- Note viewer with full markdown styling

### 💄 Changed

- Notes metadata refactored for multi-device support
- Updated device form handling (add/edit/clone)
- Improved visual consistency across modules

### 🐛 Fixed

- Filter clearing now works reliably
- Template route references corrected
