# Sauvegarder: a backup plugin for Calibre

A Calibre plugin that adds a **Sauvegarder** ("Back up") toolbar button. One click exports your whole Calibre setup, or just its configuration, to one or two backup locations, files it by month, checks the result and rotates old backups.

Version 1.1.0. Written for and tested with Calibre 9.19.0 on Windows 11. Windows only. The interface is in French.

This is a personal tool, shared as is: it was built for my own backup routine and tested on a single computer. Feel free to use or adapt it, but expect no support.

## Why this plugin exists

My Calibre library lives in a OneDrive folder, so the books follow me from one computer to the next. The configuration does not: Calibre keeps it in `%APPDATA%\calibre`, outside the library. When I moved to a new computer, the library came back through OneDrive, but my plugins, their settings, my toolbars and my custom icons were gone.

A word of honesty about that setup: Calibre's own documentation advises against keeping a library in a cloud-synced folder. A sync tool that copies `metadata.db` while Calibre is writing to it can upload a damaged copy, or bring one back to another computer. I keep the library in OneDrive anyway, knowingly, and limit the risk with a companion plugin, [Garde OneDrive](https://github.com/lostquill/calibre-plugin-onedrive-guard), which pauses OneDrive while Calibre is open. It is one more reason to have real backups: if a bad sync ever damages the library, OneDrive will not be the copy to restore from.

Calibre's own "Export/import all calibre data" could bring them back, with three drawbacks:

- The export is one large data set (several gigabytes for my library), so it is not something to run after every small settings change.
- Importing it always replaces the entire configuration. You cannot take back only the plugins, or only the toolbars.
- It exports to a single folder that you pick by hand and that must be empty. Filing exports by date, keeping a second copy elsewhere and deleting old ones is all manual work.

I wanted the configuration saved on its own, in plain files, and a real backup routine around the full export.

## What it adds compared with Calibre's built-in export

| | Built-in export | This plugin |
|---|---|---|
| Destinations | One folder, chosen each time | One or two configured locations, in one click |
| Filing | Manual | One `backup_MM_YYYY` folder per month, created automatically |
| Old backups | Deleted by hand | Per-location rotation (for example: keep everything on one, keep the last 2 on the other) |
| Check after writing | None | Every backup is verified before it replaces the previous one |
| Configuration only | Not available | Light copy of `%APPDATA%\calibre` (a few megabytes, a few seconds) |
| Restoring configuration only | Not available | Pick a month and what to take back (plugins, toolbars, icons, other settings) |
| Missing destination | Error | Shown as "non monté" (not mounted); the other location still gets its backup |

The full export is still produced by Calibre itself (`part-0001.calibre-data`, `part-0002…`). It stays fully compatible with Calibre's own import.

Two locations make a simple backup scheme possible: for example a main drive that keeps every monthly backup, and a second drive that keeps only the most recent ones.

## The menu

- **Exporter toutes les données** (export all data): the same export as Calibre's "Export all calibre data": books, databases and the whole configuration, plugins included.
- **Exporter la configuration** (export configuration): a plain copy of `%APPDATA%\calibre` without its `caches` folder.
- With two locations configured, each entry offers "A + B", "A only" and "B only". With one location there is no submenu.
- A location whose base folder does not exist is greyed out and marked **non monté**. If you pick both and only one is available, the backup runs on that one and the summary says so.
- **Restaurer la configuration…** (restore configuration): see "Restoring" below.
- **Mode simulation (ne rien écrire)**: dry run. The next action only lists what would be written and deleted. The box unticks itself when Calibre restarts.
- **Réglages…**: opens the settings.

While a backup runs, a window shows progress and a **Annuler** (cancel) button. At the end, a summary lists for each location: success or failure, folder, size, duration, and each old backup that was removed. "Afficher les détails" shows the full log.

## Where backups go

Under the base folder of each location (for example `E:\Backups`):

    calibre_metadata_backups\backup_MM_YYYY\part-0001.calibre-data …   (full export)
    calibre_config_backups\backup_MM_YYYY\…                             (configuration)

- `backup_MM_YYYY` is the current month and year, for example `backup_12_2026`. One folder is one backup.
- A new backup in the same month **replaces** that month's backup.
- **Rotation**: each location has a "backups to keep" setting. Older backups are removed automatically after a successful backup and listed in the summary. Sorting is by year, then month, read from the folder name.

## Safety

- A new backup is first written to a temporary folder `.en_cours_backup_MM_YYYY` on the destination, then **verified**. Only then does it take its place. The previous backup of the month is removed only once the new one is in place.
- Full export check: all parts present, continuous numbering, readable index in the last part, sizes consistent with the index, expected libraries present. Optional (settings): re-read the whole export and check the hash of every file.
- Configuration check: same number of files and same sizes as the source.
- On failure, cancellation, full disk or a drive removed mid-copy, **nothing is deleted** and the other location carries on. A leftover temporary folder is cleaned up at the next backup.
- The plugin only ever deletes folders named exactly `backup_MM_YYYY`, inside `calibre_metadata_backups` and `calibre_config_backups`. The current month's backup is never removed by rotation.
- Free space is checked before starting, because the old and the new backup of the month coexist for a moment.

## Installing

**From this folder (for example after `git clone` on a new computer):** close Calibre and double-click `install.cmd`. It rebuilds `CalibreBackup.zip` from the sources and installs it into Calibre. Then go to step 3.

**By hand:**

1. Get `CalibreBackup.zip` from this repository. A copy is also inside every configuration backup made by the plugin (`calibre_config_backups\backup_MM_YYYY\plugins\Sauvegarder.zip`: Calibre stores installed plugins under the plugin's name, so the copy has a different file name but the same content).
2. In Calibre: **Preferences** → **Plugins** → **Load plugin from file** → choose the zip → accept the security warning.
3. Calibre asks where to put the button: tick the main toolbar, then restart Calibre.
4. If the button does not show up: **Preferences** → **Toolbars & menus** → "The main toolbar" → select **Sauvegarder** on the left → right arrow → **Apply**.

## Settings

Button → **Réglages…** (or **Preferences** → **Plugins** → Sauvegarder → **Customize plugin**).

For each location (the second one is optional; untick its box to disable it):

- **Nom du disque**: the name shown in the menu and in messages. When you pick a folder with "Parcourir…", the name is pre-filled with the Windows volume label unless you already changed it.
- **Dossier de base**: the base folder, for example `E:\Backups`. The plugin never creates this folder. If it does not exist, the location counts as not mounted.
- **Sauvegardes à garder**: "Tout garder" (keep everything) or a number.

No location is configured after a fresh install: the menu sends you to the settings first. Settings are stored in `%APPDATA%\calibre\plugins\Sauvegarder.json`.

## Restoring

**From a full export** (`calibre_metadata_backups\backup_MM_YYYY`): use Calibre's own import. Library button → "Export/import all calibre data" → "Import previously exported data" → choose the `backup_MM_YYYY` folder. This replaces the **entire** configuration with the exported one.

**From a configuration backup** (`calibre_config_backups\backup_MM_YYYY`): button → **Restaurer la configuration…**

1. Choose the backup (location and month) and tick what to take back: plugins and their settings, toolbars and layout, custom icons, other settings. "Réglages généraux (global.py.json)" is unticked by default: that file holds the library path and should not be carried over to another computer.
2. Confirm. Calibre closes, a small console window does the work, then Calibre reopens and shows a report.
3. Before anything changes, the current configuration is copied to `%APPDATA%\calibre_avant_restauration_YYYY-MM-DD_HHhMMmSS`, next to the `calibre` folder. If the copy fails midway, everything is put back automatically. The plugin never deletes these safety copies; remove them by hand once you no longer need them.
4. The plugin itself and its own settings are never overwritten. Files that exist today but are not in the backup are left alone; nothing is deleted.
5. With dry-run mode ticked, you only get the list of what would be copied.

On a new computer: install Calibre, install this plugin, set the base folder, then run "Restaurer la configuration…". Restored plugins are registered with that computer's paths.

By hand, without the plugin: close Calibre and copy the content of the backup folder into `%APPDATA%\calibre`.

## Known limits

- Windows only.
- The full export calls Calibre internals (`calibre.utils.exim.export`), which may change in a later version. If they do, the plugin says so and offers to open Calibre's own export screen. "Exporter la configuration" keeps working.
- The full export contains **every** library Calibre knows about, like the built-in screen with everything selected. The list is in the summary details.
- At the start of a full export, Calibre copies its databases (the full-text search database can be several gigabytes). During those minutes the progress bar has no percentage, and **Annuler** only takes effect once that copy is done.
- During a full export, Calibre's full-text search indexing is paused (the export goes through Calibre's own connection to the library) and resumes afterwards. Without this, the copy of the search database kept restarting for as long as indexing was running.
- Backups run while Calibre is open. Settings you change are written to disk at once, so they are in the backup. Calibre may record some layout state (window size, column widths) only when it closes; that part can be one session behind in the backup. This is the same with Calibre's built-in export, and it has no effect on the safety of the backup itself.
- One backup per month and per location.
- The progress window stays on top during a backup, so the library cannot be changed meanwhile. This is intended.
- A drive mounted by a program running as administrator may be invisible to Calibre. If a mounted drive shows as "non monté", unmount and remount it.

## Development

- `logic.py`: all the logic (names, sorting, rotation, safe replacement, checks, restore), with no dependency on Calibre or Qt.
- `calibre_export.py`: the call to Calibre's export. `ui.py`: button, menu, progress, summary. `config.py`: settings.
- `restore_dialog.py`: restore window. `restore_helper.py`: the small helper that waits for Calibre to close, restores, then restarts Calibre.
- Tests: `"C:\Program Files\Calibre2\calibre-debug.exe" -e tests\test_logic.py` (temporary folders only).
- Icon: `tools\make_icon.py`. Zip: `tools\build_zip.py`.

## License

GPL version 3 (see `LICENSE`), like Calibre.
