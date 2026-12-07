#!/usr/bin/env python
# Appel de l'export complet de Calibre (le même que « Exporter/importer toutes les
# données de Calibre »). Les fichiers part-NNNN.calibre-data sont produits par Calibre
# lui-même : ici on ne choisit que le dossier de destination.
#
# Ces fonctions sont internes à Calibre (calibre.utils.exim). Vérifié sur Calibre 9.19.0 :
#   export(destdir, library_paths=None, dbmap=None, progress1=None, progress2=None, abort=None)
# L'appel reproduit celui de l'écran natif (calibre/gui2/dialogs/exim.py, run_export_action).

import os

from calibre_plugins.calibre_backup import logic


class CalibreApiChanged(logic.BackupError):
    api_changed = True


def known_libraries():
    '''{chemin: nombre d'utilisations} de toutes les bibliothèques connues de Calibre.'''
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
    '''Export complet dans `destination` (dossier vide). Lève Cancelled si abort.'''
    try:
        from calibre.utils.exim import export as calibre_export
    except Exception as e:
        raise CalibreApiChanged(f'La fonction d\'export de Calibre est introuvable ({e}).')
    # La bibliothèque ouverte doit être exportée à travers la connexion de Calibre lui-même
    # (dbmap) : l'export prend alors le verrou de la base, ce qui met en pause l'indexation
    # « recherche plein texte ». Sinon Calibre ouvre une 2e connexion, et tant que l'indexation
    # écrit dans full-text-search.db, la copie de ce fichier recommence sans fin (vu le 06/12/2026).
    # export() cherche dans dbmap avec la clé telle quelle : on la donne donc déjà normalisée.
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
