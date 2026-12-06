#!/usr/bin/env python
# Appel de l'export complet de Calibre (le même que « Exporter/importer toutes les
# données de Calibre »). Les fichiers part-NNNN.calibre-data sont produits par Calibre
# lui-même : ici on ne choisit que le dossier de destination.
#
# Ces fonctions sont internes à Calibre (calibre.utils.exim). Vérifié sur Calibre 9.19.0 :
#   export(destdir, library_paths=None, dbmap=None, progress1=None, progress2=None, abort=None)
# L'appel reproduit celui de l'écran natif (calibre/gui2/dialogs/exim.py, run_export_action).

import os

from calibre_plugins.sauvegarder import logique


class ApiCalibreChangee(logique.ErreurSauvegarde):
    api_changee = True


def bibliotheques_connues():
    '''{chemin: nombre d'utilisations} de toutes les bibliothèques connues de Calibre.'''
    try:
        from calibre.utils.exim import all_known_libraries
    except Exception as e:
        raise ApiCalibreChangee(f'La fonction d\'export de Calibre a changé ({e}).')
    return all_known_libraries()


def taille_estimee(bibliotheques):
    from calibre.constants import config_dir
    total = 0
    for chemin in bibliotheques:
        total += logique.taille_dossier(chemin)[1]
    return total + logique.taille_dossier(config_dir)[1]


def exporter(destination, bibliotheques, db_ouverte, abort, progress1=None, progress2=None):
    '''Export complet dans `destination` (dossier vide). Lève Annulation si abort.'''
    try:
        from calibre.utils.exim import export
    except Exception as e:
        raise ApiCalibreChangee(f'La fonction d\'export de Calibre est introuvable ({e}).')
    # La bibliothèque ouverte doit être exportée à travers la connexion de Calibre lui-même
    # (dbmap) : l'export prend alors le verrou de la base, ce qui met en pause l'indexation
    # « recherche plein texte ». Sinon Calibre ouvre une 2e connexion, et tant que l'indexation
    # écrit dans full-text-search.db, la copie de ce fichier recommence sans fin (vu le 06/12/2026).
    # export() cherche dans dbmap avec la clé telle quelle : on la donne donc déjà normalisée.
    dbmap = {}
    if db_ouverte is not None:
        ouverte = os.path.normcase(os.path.abspath(db_ouverte.library_path))
        dbmap[ouverte] = db_ouverte.new_api
        bibliotheques = {(ouverte if os.path.normcase(os.path.abspath(p)) == ouverte else p): n
                         for p, n in dict(bibliotheques).items()}
    if os.listdir(destination):
        raise logique.ErreurSauvegarde('Le dossier temporaire d\'export n\'est pas vide.')
    try:
        export(destination, library_paths=dict(bibliotheques), dbmap=dbmap,
               progress1=progress1, progress2=progress2, abort=abort)
    except TypeError as e:
        raise ApiCalibreChangee(f'La fonction d\'export de Calibre ne s\'appelle plus de la même façon ({e}).')
    if abort is not None and abort.is_set():
        raise logique.Annulation()
    return {'bibliotheques': list(bibliotheques)}
