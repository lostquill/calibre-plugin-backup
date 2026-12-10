# Sauvegarder: a backup plugin for Calibre

A Calibre plugin that adds a **Sauvegarder** ("Back up") toolbar button. It backs up Calibre's settings, the library database (tags, series, categories…) or the whole Calibre setup, to one or two backup locations (external drives or a folder on this computer). Each backup gets its own dated folder, is checked, and old ones are rotated. It restores the library database or chosen settings on their own.

Version 2.0.0. Written for and tested with Calibre 9.19.0 on Windows 11. Windows only. The interface is in French.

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
| Destinations | One folder, chosen each time | One or two configured locations, plus "Autre dossier…" for a one-off backup anywhere |
| Drives unplugged | — | The main location remembers a local folder and an external one, and picks the external one at startup when it is plugged in |
| Filing | Manual | One dated folder per backup (`2026-12-10_174747`), never overwritten |
| Old backups | Deleted by hand | Rotation per kind and per location (for example: keep the last 20 configuration backups, the last 2 full ones) |
| Check after writing | None | Every backup is verified before it is put in place |
| Light backup | Not available | Calibre's settings (`%APPDATA%\calibre`, a few megabytes) and/or the library database (`metadata.db`: titles, authors, tags, series, categories), in a few seconds |
| Restoring part of it | Not available | The library database alone, or chosen settings (plugins, toolbars, icons, other settings) |
| Missing destination | Error | Drive unplugged: shown as "non monté", the other location still gets its backup. Drive there but folder missing: the plugin offers to create it |

The full export is still produced by Calibre itself (`part-0001.calibre-data`, `part-0002…`), in a folder that holds nothing else. It stays fully compatible with Calibre's own import.

## The menu

- **Sauvegarde de la configuration…** (configuration backup): a small window asks **what** (Calibre's settings, the library database, or both) and **where** (the configured locations, or "Autre dossier…" for a folder picked now). It remembers the last choices, so usually it is menu → **Sauvegarder**.
  - *Réglages de Calibre*: a plain copy of `%APPDATA%\calibre` without its `caches` folder: plugins and their settings, toolbars, icons, preferences.
  - *Base de la bibliothèque*: the open library's `metadata.db`, the book records: titles, authors, tags, series, user categories, custom columns, library preferences. Not the books' files, not the covers. Before a bulk metadata change (a plugin rewriting tags on the whole library), this is the copy to make.
- **Sauvegarde complète (avec les livres)…** (full backup): the same export as Calibre's "Export all calibre data": books, covers, databases and the whole configuration. Several gigabytes, several minutes. Same "where" window.
- **Restaurer** (restore) ▸ **La base de la bibliothèque (tags, séries…)…**, **Les réglages de Calibre…**, **Tout (import complet de Calibre)…**: see "Restoring" below.
- **Destination : …** shows the main location in use. Its submenu switches between the remembered external folder (for example `H:\Kindle`) and the remembered local folder in one click. "Choisir un autre dossier…" picks a new one; a folder on the Windows drive (`C:`) replaces the local one, any other replaces the external one. The second location never switches. When Calibre starts, the plugin picks the external folder if its drive is plugged in, otherwise the local folder.
- **Mode simulation (ne rien écrire)**: dry run. The next action only lists what would be written and deleted. The box unticks itself when Calibre restarts.
- **Réglages…**: opens the settings.

In the "where" window, a location whose drive is unplugged is greyed out (**non monté**). A location whose drive is there but whose base folder does not exist is marked **dossier absent, sera créé**: the plugin asks before creating it. A folder inside OneDrive triggers a warning: backups synced by OneDrive share the library's risk (see "Why this plugin exists").

While a backup runs, a window shows progress and a **Annuler** (cancel) button. At the end, a summary lists for each location: success or failure, folder, size, duration, and each old backup removed by rotation. "Afficher les détails" shows the full log.

## Where backups go

A location is a **folder**: on an external drive (for example `H:\Kindle`) or on this computer's drive (for example `C:\Users\me\Documents\Calibre backups`). Under its base folder:

    calibre_config\
        reglages+base\2026-12-10_174747\     sauvegarde.json, reglages\…, base\metadata.db
        base\2026-12-10_180210\              sauvegarde.json, base\metadata.db
        reglages\2026-12-11_093000\          sauvegarde.json, reglages\…
    calibre_complete\
        2026-12-01_200000\                   sauvegarde.json, calibre-data\part-0001.calibre-data …

- Each backup has its own folder, named after its date and time (`YYYY-MM-DD_HHMMSS`). These names sort by date everywhere, Explorer included. **A backup never replaces another one**, even on the same day.
- `calibre_config` has one subfolder per content: settings and database, database only, settings only.
- `sauvegarde.json` describes the backup: kind, contents, date, library it comes from, Calibre and plugin versions, file count and size.
- `reglages` is a plain copy of `%APPDATA%\calibre`. `base\metadata.db` is a copy made through Calibre's own call (`backup_database`, the one its export uses), so it is consistent even while Calibre writes, and checked with SQLite's `PRAGMA integrity_check`.
- `calibre-data` holds the full export and nothing else: it is the folder to give to Calibre's import.
- **Rotation**: "Sauvegardes de la configuration à garder" (default 20) applies to each `calibre_config` subfolder of each location; "Sauvegardes complètes à garder" is set per location. Older backups are removed after a successful backup and listed in the summary. A folder chosen with "Autre dossier…" never has anything removed.
- If the drive is there but the base folder is not, the plugin asks before creating it (in dry-run mode it only says it would). If the drive is not there, nothing is created.

**Backups made by version 1.x** (`calibre_config_backups\backup_MM_YYYY` and `calibre_metadata_backups\backup_MM_YYYY`) are still listed for restoring, marked "ancien format". The plugin never changes or deletes them: remove them by hand when you no longer need them.

## Safety

- A new backup is first written to a temporary folder `.en_cours_YYYY-MM-DD_HHMMSS` on the destination, then **verified**. Only then is it renamed into place.
- Full export check: all parts present, continuous numbering, readable index in the last part, sizes consistent with the index, expected libraries present. Optional (settings): re-read the whole export and check the hash of every file.
- Configuration check: same number of files and same sizes as the source; the database copy is checked by SQLite.
- On failure, cancellation, full disk or a drive removed mid-copy, **nothing is deleted** and the other location carries on. A leftover temporary folder is cleaned up at the next backup.
- The plugin only ever deletes folders named exactly `YYYY-MM-DD_HHMMSS`, inside `calibre_complete` or a `calibre_config` subfolder, by rotation, after a verified success. The backup just made is never removed.
- Free space is checked before starting.

## Installing

**From this folder (for example after `git clone` on a new computer):** close Calibre and double-click `install.cmd`. It rebuilds `CalibreBackup.zip` from the sources and installs it into Calibre. Then go to step 3.

**By hand:**

1. Get `CalibreBackup.zip` from this repository. A copy is also inside every settings backup made by the plugin (`calibre_config\…\reglages\plugins\Sauvegarder.zip`: Calibre stores installed plugins under the plugin's name, so the copy has a different file name but the same content).
2. In Calibre: **Preferences** → **Plugins** → **Load plugin from file** → choose the zip → accept the security warning.
3. Calibre asks where to put the button: tick the main toolbar, then restart Calibre.
4. If the button does not show up: **Preferences** → **Toolbars & menus** → "The main toolbar" → select **Sauvegarder** on the left → right arrow → **Apply**.

## Settings

Button → **Réglages…** (or **Preferences** → **Plugins** → Sauvegarder → **Customize plugin**).

For each location (the second one is optional; untick its box to disable it):

- **Utiliser** (main location only): "Disque externe" or "Dossier local". The main location remembers one folder of each kind, even while the drive is unplugged. Picking a folder with "Parcourir…" stores it in the matching kind (on `C:`: local, elsewhere: external) and selects it.
- **Nom de la destination**: the name shown in the menu and in messages. For a folder on an external drive, it is pre-filled with the Windows volume label unless you already changed it.
- **Dossier de base**: the base folder, on an external drive or on this computer.
- **Sauvegardes complètes à garder**: "Tout garder" (keep everything) or a number.
- **État**: "dossier trouvé", "dossier absent, sera créé" (the drive is there; the plugin will ask before creating it) or "lecteur absent" (drive unplugged). A folder inside OneDrive is flagged in red.

Below: **Sauvegardes de la configuration à garder** (default 20, for each content subfolder of each location) and the optional full re-read of full backups.

No location is configured after a fresh install: the menu sends you to the settings first. Settings are stored in `%APPDATA%\calibre\plugins\Sauvegarder.json`.

## Restoring

Every restore window lists the backups found in the locations (both remembered main folders included), newest first, and has **Autre dossier…** to pick one elsewhere: a base folder, `calibre_config`, `calibre_complete`, one dated backup, or a version 1.x folder.

**Restaurer ▸ La base de la bibliothèque (tags, séries…)…**: puts a copied `metadata.db` back. This is the one to use when a bulk metadata change went wrong.

- The book records (titles, authors, tags, series, user categories, custom columns, library preferences) go back to what they were at the time of the backup, in the library that is open now. Books' files and covers are not touched. The settings are not touched either.
- **Everything changed in the library since that backup is lost**: tags, series, books added. Files of books added since stay on disk but no longer show in Calibre (re-add them).
- Calibre closes; the copy is checked by SQLite before anything changes; the current `metadata.db` (and any journal file) goes to `base` inside the `calibre_avant_restauration_…` safety folder; the copy is put in place and checked; Calibre reopens and shows a report. On any error, the current database is put back.
- The window warns when the copy comes from another library path.

**Restaurer ▸ Les réglages de Calibre…**: copies settings back from a settings backup.

1. Choose the backup and tick what to take back: plugins and their settings, toolbars and layout, custom icons, other settings. "Réglages généraux (global.py.json)" is unticked by default: that file holds the library path and should not be carried over to another computer.
2. Confirm. Calibre closes, a small console window does the work, then Calibre reopens and shows a report.
3. Before anything changes, the current configuration is copied to `%APPDATA%\calibre_avant_restauration_YYYY-MM-DD_HHhMMmSS`, next to the `calibre` folder. If the copy fails midway, everything is put back automatically. The plugin never deletes these safety copies; remove them by hand once you no longer need them.
4. The plugin itself and its own settings are never overwritten. Files that exist today but are not in the backup are left alone; nothing is deleted.

**Restaurer ▸ Tout (import complet de Calibre)…**: opens Calibre's own import screen (the same as Library button → "Export/import all calibre data" → "Import previously exported data"). Choose the `calibre-data` folder of a full backup (`calibre_complete\YYYY-MM-DD_HHMMSS\calibre-data`); the plugin shows the most recent one first. This replaces the **entire** configuration and recreates the exported libraries.

With dry-run mode ticked, the restore windows only list what would be copied.

On a new computer: install Calibre, install this plugin, set the base folder, then run "Restaurer ▸ Les réglages de Calibre…". Restored plugins are registered with that computer's paths.

By hand, without the plugin: close Calibre and copy the content of a backup's `reglages` folder into `%APPDATA%\calibre`, or its `base\metadata.db` into the library folder.

## Known limits

- Windows only.
- The full export calls Calibre internals (`calibre.utils.exim.export`), which may change in a later version. If they do, the plugin says so and offers to open Calibre's own export screen. Configuration backups keep working.
- The full export contains **every** library Calibre knows about, like the built-in screen with everything selected. The list is in the summary details.
- At the start of a full export, Calibre copies its databases (the full-text search database can be several gigabytes). During those minutes the progress bar has no percentage, and **Annuler** only takes effect once that copy is done.
- During a full export, Calibre's full-text search indexing is paused (the export goes through Calibre's own connection to the library) and resumes afterwards. Without this, the copy of the search database kept restarting for as long as indexing was running.
- Backups run while Calibre is open. Settings you change are written to disk at once, so they are in the backup. Calibre may record some layout state (window size, column widths) only when it closes; that part can be one session behind in the backup. This is the same with Calibre's built-in export, and it has no effect on the safety of the backup itself.
- The library database backed up is the **open** library's only.
- "Local" means on the Windows drive (`C:`). A second internal drive (`D:`) counts as external.
- The progress window stays on top during a backup, so the library cannot be changed meanwhile. This is intended.
- A drive mounted by a program running as administrator may be invisible to Calibre. If a mounted drive shows as "non monté", unmount and remount it.
- A local folder protects against a bulk metadata change gone wrong, not against the loss of the computer. Back up to an external drive as well.

## Development

- `logic.py`: all the logic (names, rotation, safe writing, checks, finding backups, restore), with no dependency on Calibre or Qt.
- `calibre_export.py`: the call to Calibre's export. `ui.py`: button, menu, progress, summary. `config.py`: settings.
- `backup_dialog.py`: the "what and where" window. `restore_dialog.py`: restore windows. `restore_helper.py`: the small helper that waits for Calibre to close, restores, then restarts Calibre.
- Tests: `"C:\Program Files\Calibre2\calibre-debug.exe" -e tests\test_logic.py` and `… -e tests\test_config.py` (temporary folders and in-memory settings only).
- Icon: `tools\make_icon.py`. Zip: `tools\build_zip.py`.

## License

GPL version 3 (see `LICENSE`), like Calibre.
