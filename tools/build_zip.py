#!/usr/bin/env python
# Builds CalibreBackup.zip (the file to load into Calibre) from the source folder.
#   "C:\Program Files\Calibre2\calibre-debug.exe" -e tools\build_zip.py
import os
import zipfile

here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FILES = ['__init__.py', 'ui.py', 'config.py', 'logic.py', 'calibre_export.py', 'backup_dialog.py', 'restore_dialog.py', 'restore_helper.py',
         'plugin-import-name-calibre_backup.txt', 'images/icon.png', 'README.md']
dest = os.path.join(here, 'CalibreBackup.zip')
with zipfile.ZipFile(dest, 'w', zipfile.ZIP_DEFLATED) as z:
    for f in FILES:
        z.write(os.path.join(here, f), f)
print('zip écrit :', dest)
