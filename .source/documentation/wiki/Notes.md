# Notes

Notes are where you write things down: how a system is set up, runbooks, checklists, decisions.

## Write a note

1. Open **Notes** and click **New note**.
2. Give it a name and write in Markdown. The **Preview** tab shows the result.
3. Optionally add tags and link the note to devices.

Markdown basics:

```markdown
# Heading
## Smaller heading

Normal text with **bold** and *italic*.

- a list item
- another one

1. a numbered step
2. the next step

`inline code` and a code block:

    ```bash
    ping 10.0.0.1
    ```

[A link](https://example.com)

| Column | Column |
|---|---|
| value | value |
```

Code blocks get syntax colouring and a copy button.

## Names

A note's name is also its file name, so spaces become underscores: "Backup runbook" is stored and shown as `Backup_runbook`. Pick names that read well that way.

## Find a note

The notes list shows 50 notes at a time, last changed first, one row per note. Choose **Name** to sort them
alphabetically, or another page size at the bottom of the list. The search box searches
folder names, note names, tags, the names of linked devices and the text inside notes. The tag chips and the device filter stay on while
you page through.

## Folders

Put notes in folders to keep them apart, for example one folder per client or per site:
`Clients/Acme`, `Clients/Beta`, `Homelab/Network`. Folders can go four levels deep.

- **Put a note in a folder**: type or pick the folder in the **Folder** box when you write or
  edit the note. A new folder is made as soon as a note is saved in it.
- **Move or rename a note**: change its **Folder** or **Title** on the edit page. Links to the
  note, its attachments and its activity history stay with it.
- **Browse**: the folder list next to the notes shows every folder with the number of notes in
  it and below it. A folder with many subfolders shows the first twelve and "N more folders";
  open the folder to page through all of them. A folder opens like a file browser: its subfolders on top, then its own
  notes. **Show the notes in this folder and its subfolders as one list** puts everything
  below it in one list instead. Searching or filtering by tag or device always looks in the
  subfolders too. On a phone, pick the folder from the dropdown above the list. **New note
  here** starts a note in the folder you are looking at.
- **Rename or move a folder**: open the folder and choose **Rename folder**. Type the new
  name, or a whole new path such as `Archive/Acme` to move it. Every note and subfolder goes
  with it and keeps its links, attachments and history.
- Two notes can have the same title when they are in different folders.
- A folder disappears when its last note is moved out or deleted.

Folders only organise notes. Everyone who can read notes can read every folder.

## Tags and devices

- **Tags** group notes. On the notes page, click a tag to see only those notes. With many tags (one per client, say) the twelve most used show as chips; type in **Find a tag** for the others. When you write a note, the tags used in the same folder are suggested first; start typing to find any other tag.
- **Linked devices** make a note appear on the device's page, and the other way round. The box lists the first 50 devices by name; type part of a name, IP address or type to find others. On the notes list, the device filter offers the devices that have notes. Once more than 50 devices have notes, the filter is left out: type the device name in the search box instead.

## Search

The search box at the top searches note names, tags and the text inside notes, together with devices and credentials. Press `/` to jump to it.

## Notes are files

Each note is a Markdown file in the `./notes` folder of your install, in the same subfolder you see in PrivateGlue, with its tags, device links and a fixed id in a small `.meta.json` file next to it. Keep the `.meta.json` file with the note when you move files by hand, so the note keeps its id. That makes notes easy to back up and read outside PrivateGlue. If you edit the files directly, set `PUID` and `PGID` to your own user id (see [Configuration](Configuration)) so the app and you can both write them.

To keep notes in a Git repository with history, see the GitHub notes sync under [Integrations](Integrations).

## Attachments

A note can hold files, in the **Attachments** panel next to the note. It works the same as on a device: 5 MB per file, 20 files per note, part of backups, removed with the note. See [Devices](Devices).

## Images

An image that is hosted elsewhere shows as a link to it. Loading it straight away would tell the other site who opens the note, and when. To show such images in the note anyway (from addresses that start with `https://`), set `NOTE_IMAGES=remote`, see [Configuration](Configuration).

Images cannot be shown from inside PrivateGlue: an attached image downloads, it does not appear in the note.
