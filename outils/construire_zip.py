#!/usr/bin/env python
# Fabrique Sauvegarder.zip (le fichier à charger dans Calibre) à partir du dossier source.
#   "C:\Program Files\Calibre2\calibre-debug.exe" -e outils\construire_zip.py
import os
import zipfile

ici = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FICHIERS = ['__init__.py', 'ui.py', 'config.py', 'logique.py', 'export_calibre.py', 'restauration.py', 'restauration_externe.py',
            'plugin-import-name-sauvegarder.txt', 'images/icon.png', 'README.md']
dest = os.path.join(ici, 'Sauvegarder.zip')
with zipfile.ZipFile(dest, 'w', zipfile.ZIP_DEFLATED) as z:
    for f in FICHIERS:
        z.write(os.path.join(ici, f), f)
print('zip écrit :', dest)
