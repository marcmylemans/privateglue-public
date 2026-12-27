# Devices

The device list is your inventory: servers, virtual machines, network gear, laptops and anything else you want to document.

## Ways to add devices

| Way | Good for | Where |
|---|---|---|
| By hand | One device | **Devices > Add device** |
| CSV file | A list from a spreadsheet or another tool | **Devices > Import > From a CSV file** |
| Network scan | Finding what is on your network | **Devices > Import > Scan your network**. See [Network scan](Network-scan). |
| Integration | Keeping in step with NetBox, Proxmox, UniFi or Intune | **Integrations**. See [Integrations](Integrations). |

## Add one by hand

Only the hostname and the type are required. Everything else can be added later: IP address, MAC address, operating system and version, location, serial number, licence key or asset tag.

Locations you have used before are suggested as you type, so the same room or rack is spelled the same way everywhere.

## Import a CSV file

1. Open **Devices > Import > From a CSV file**.
2. Download the template, or use your own file with a header row.
3. Upload it. If your column names differ from the template, you match them to PrivateGlue's fields in the next step.

The known columns are `hostname`, `ip_address`, `mac_address`, `device_type`, `operating_system`, `os_version`, `serial_number`, `license_key` and `location`. Only `hostname` is required. The file can be UTF-8, UTF-16 or Latin-1 and at most 5 MB.

The columns may be separated by commas, semicolons or tabs, so a CSV file saved from Excel works. Rows without a hostname are skipped, and the message afterwards says how many.

A row whose hostname is already in the list is skipped too, so uploading the same file again adds nothing. The message names the skipped hostnames. Capitals make no difference, and a hostname that appears twice in one file is added once. The import does not change existing devices. If two devices really do share a hostname (a `printer` at two sites, for example), tick **Also add hostnames that already exist** before you import.

## Working with the list

- **Search**: type in the search box and press Enter. It looks in the name, IP and MAC address, type, operating system and location of every device, not only the ones on the page. Capitals and accents make no difference. Pick a type or location to narrow the list further. With more than 50 locations (one per client, for example) the location filter is a box: type part of the name and pick it from the suggestions.
- **Pages**: the list shows 50 devices at a time. The links under the list go to other pages, and the menu next to them shows 25, 100 or 200 at a time.
- **Sort**: click a column header. Click again to reverse. Sorting covers the whole list, so page 1 is always the start of that order. Numbers count as numbers: 10.0.0.2 comes before 10.0.0.10.
- **Open**: click a row.
- **Edit, duplicate, delete**: the menu at the end of each row. Duplicate copies type, operating system and location, which helps with a batch of similar machines.
- **Delete several at once** (administrators): tick the boxes, then **Delete selected**. The box in the header selects every row on the current page.
- **Edit together**: if a colleague saves the same device while you are editing it, PrivateGlue tells you instead of overwriting their change. What you typed stays on the form. The same goes for credentials and notes.

## The device page

A device page shows its details, the credentials and notes linked to it, and for some devices live information:

- **Proxmox VE hosts**: with a linked credential, editors and administrators can **Fetch details**: nodes, virtual machines and storage, read from the host. Set the operating system to "Proxmox VE" to get this. It signs in to the address of the device with the credential you choose, and checks the certificate first. A standard Proxmox install has a self-signed certificate: tick **Accept a self-signed certificate** if you trust the network in between.
- **Switches, routers, access points and firewalls**: if the device answers SNMP, editors and administrators can view its interfaces and VLANs. PrivateGlue asks with SNMP v1/v2c and the community `public`, unless you set `SNMP_COMMUNITY` (see [Configuration](Configuration)).

A device that came from an integration shows **Synced from** with a link to its record in the other system.

### Open and connect

- **Open web interface** appears when a credential linked to the device has a web address. It opens that address in a new tab. See [Credentials](Credentials).
- **Copy SSH command** appears when the device has an IP address. It copies `ssh <username>@<ip>`, with the username of the first linked credential.

### Dates to watch

Warranties, support contracts, licences and certificates run out. Record their end dates under **Dates to watch** when you edit a device: a kind, an optional label, the date and an optional note.

- The device page lists them, soonest first. Red means the date has passed, amber means today or within 60 days.
- Those red and amber ones also show in **Running out soon** on the dashboard, the five most urgent first.
- A device can have 12 dates. Clearing a date removes that row when you save.
- Duplicating a device does not copy its dates.
- PrivateGlue can send a message before a date runs out. See [Notifications](Notifications).

### Attachments

Keep files with a device: a config export, the warranty PDF, a rack photo.

- Editors and administrators upload under **Attachments** on the device page. Everyone who can see the device can download. Only administrators delete.
- A file can be 5 MB and a device can have 20 files.
- A file always downloads. Nothing opens inside PrivateGlue, not even a PDF or an image.
- Files are part of backups, and they are deleted together with the device.
- Files are stored as they are, not encrypted, like notes. Put passwords and keys in a credential.

## Linking

Credentials and notes can be linked to devices, from either side. A linked credential or note shows on the device page, so everything about one machine is in one place.
