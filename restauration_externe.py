#!/usr/bin/env python
# Petit programme lancé par le module « Sauvegarder » pour restaurer la configuration.
# Il attend que Calibre soit fermé (Calibre réécrit sa configuration en se fermant),
# fait une copie de sécurité, recopie les fichiers choisis, puis relance Calibre.
# Usage : calibre-debug.exe -e restauration_externe.py travail.json
import ctypes
import json
import os
import subprocess
import sys
import time
import traceback

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import logique  # noqa: E402


def attendre_fin(pid, delai_ms):
    SYNCHRONIZE = 0x00100000
    k = ctypes.windll.kernel32
    k.OpenProcess.restype = ctypes.c_void_p
    h = k.OpenProcess(SYNCHRONIZE, False, int(pid))
    if not h:
        return True  # déjà fermé
    try:
        return k.WaitForSingleObject(ctypes.c_void_p(h), int(delai_ms)) == 0
    finally:
        k.CloseHandle(ctypes.c_void_p(h))


def main():
    with open(sys.argv[-1], encoding='utf-8') as f:
        travail = json.load(f)
    journal = []

    def noter(s):
        journal.append(s)
        print(s, flush=True)

    rapport = {'ok': False, 'message': '', 'journal': journal, 'source': travail['source']}
    relancer = True
    print('=== Restauration de la configuration de Calibre ===')
    print('Ne fermez pas cette fenêtre : elle se fermera toute seule.\n')
    try:
        noter('Attente de la fermeture de Calibre…')
        if not attendre_fin(travail['pid'], travail.get('delai_ms', 120000)):
            relancer = False
            raise logique.ErreurSauvegarde('Calibre ne s\'est pas fermé : rien n\'a été modifié. '
                                           'Fermez les tâches en cours puis recommencez.')
        time.sleep(1.5)
        r = logique.restaurer_config(travail['source'], travail['config_dir'], travail['fichiers'],
                                     travail['securite'], noter)
        rapport.update(ok=True, nb_fichiers=r['nb_fichiers'], securite=r['securite'],
                       message=f'{r["nb_fichiers"]} fichier(s) restauré(s).')
    except Exception as e:
        rapport['message'] = str(e) if isinstance(e, logique.ErreurSauvegarde) else f'{type(e).__name__} : {e}'
        rapport['detail'] = traceback.format_exc()
        noter(rapport['message'])
    try:
        with open(travail['rapport'], 'w', encoding='utf-8') as f:
            json.dump(rapport, f, indent=1, ensure_ascii=False)
    except OSError:
        traceback.print_exc()
    if relancer:
        noter('Redémarrage de Calibre…')
        subprocess.Popen([travail['calibre_exe']], close_fds=True,
                         creationflags=subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP)
    else:
        time.sleep(8)


main()
