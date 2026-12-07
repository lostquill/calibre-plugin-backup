#!/usr/bin/env python
# Call to Calibre's full export (the same as "Export/import all calibre data").
# The part-NNNN.calibre-data files are produced by Calibre itself: this module only
# picks the destination folder.
#
# These functions are Calibre internals (calibre.utils.exim). Checked on Calibre 9.19.0:
#   export(destdir, library_paths=None, dbmap=None, progress1=None, progress2=None, abort=None)
# The call mirrors the one made by the built-in screen (calibre/gui2/dialogs/exim.py, run_export_action).

import os

from calibre_plugins.calibre_backup import logic


class CalibreApiChanged(logic.BackupError):
    api_changed = True


def known_libraries():
    '''{path: use count} of every library Calibre knows about.'''
    try:
        from calibre.utils.exim import all_known_libraries
    except Exception as e:
        raise CalibreApiChanged(f'La fonction d\'export de Calibre a changé ({e}).')
    return all_known_libraries()


def estimated_size(libraries):
    from calibre.constants import config_dir
    total = 0
    for path in libraries:
        total += logic.folder_size(path)[1]
    return total + logic.folder_size(config_dir)[1]


def export(destination, libraries, open_db, abort, progress1=None, progress2=None):
    '''Full export into `destination` (an empty folder). Raises Cancelled if aborted.'''
    try:
        from calibre.utils.exim import export as calibre_export
    except Exception as e:
        raise CalibreApiChanged(f'La fonction d\'export de Calibre est introuvable ({e}).')
    # The open library must be exported through Calibre's own connection (dbmap): the export
    # then takes the database lock, which pauses full-text search indexing. Otherwise Calibre
    # opens a second connection, and while indexing writes to full-text-search.db, the copy of
    # that file restarts endlessly (seen on 2026-12-06).
    # export() looks up dbmap with the key as given, so the key is passed already normalized.
    dbmap = {}
    if open_db is not None:
        open_path = os.path.normcase(os.path.abspath(open_db.library_path))
        dbmap[open_path] = open_db.new_api
        libraries = {(open_path if os.path.normcase(os.path.abspath(p)) == open_path else p): n
                     for p, n in dict(libraries).items()}
    if os.listdir(destination):
        raise logic.BackupError('Le dossier temporaire d\'export n\'est pas vide.')
    try:
        calibre_export(destination, library_paths=dict(libraries), dbmap=dbmap,
                       progress1=progress1, progress2=progress2, abort=abort)
    except TypeError as e:
        raise CalibreApiChanged(f'La fonction d\'export de Calibre ne s\'appelle plus de la même façon ({e}).')
    if abort is not None and abort.is_set():
        raise logic.Cancelled()
    return {'libraries': list(libraries)}
