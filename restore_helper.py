#!/usr/bin/env python
# Small program started by the « Sauvegarder » plugin to restore the configuration.
# It waits for Calibre to close (Calibre rewrites its configuration when closing),
# makes a safety copy, copies the selected files back, then restarts Calibre.
# Usage: calibre-debug.exe -e restore_helper.py job.json
import ctypes
import json
import os
import subprocess
import sys
import time
import traceback

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import logic  # noqa: E402


def wait_for_exit(pid, timeout_ms):
    SYNCHRONIZE = 0x00100000
    k = ctypes.windll.kernel32
    k.OpenProcess.restype = ctypes.c_void_p
    h = k.OpenProcess(SYNCHRONIZE, False, int(pid))
    if not h:
        return True  # already closed
    try:
        return k.WaitForSingleObject(ctypes.c_void_p(h), int(timeout_ms)) == 0
    finally:
        k.CloseHandle(ctypes.c_void_p(h))


def main():
    with open(sys.argv[-1], encoding='utf-8') as f:
        job = json.load(f)
    log_lines = []

    def log(s):
        log_lines.append(s)
        print(s, flush=True)

    report = {'ok': False, 'message': '', 'log': log_lines, 'source': job['source']}
    restart = True
    print('=== Restauration de la configuration de Calibre ===')
    print('Ne fermez pas cette fenêtre : elle se fermera toute seule.\n')
    try:
        log('Attente de la fermeture de Calibre…')
        if not wait_for_exit(job['pid'], job.get('timeout_ms', 120000)):
            restart = False
            raise logic.BackupError('Calibre ne s\'est pas fermé : rien n\'a été modifié. '
                                    'Fermez les tâches en cours puis recommencez.')
        time.sleep(1.5)
        db = job.get('library_db')
        if db:
            logic.check_database(db['source'])   # before touching anything
        messages = []
        report['safety_dir'] = job['safety_dir']
        if job['files']:
            r = logic.restore_config(job['source'], job['config_dir'], job['files'],
                                     job['safety_dir'], log)
            messages.append(f'{r["file_count"]} fichier(s) de configuration restauré(s).')
            report['file_count'] = r['file_count']
        if db:
            try:
                logic.restore_library_db(db['source'], db['library_path'], job['safety_dir'], log)
            except logic.BackupError as e:
                if messages:
                    raise logic.BackupError(messages[0] + ' Mais ' + str(e)[0].lower() + str(e)[1:]) from e
                raise
            messages.append('Base de la bibliothèque remise (tags, séries, catégories… de la sauvegarde).')
            report['library_db'] = True
        report.update(ok=True, message=' '.join(messages))
    except Exception as e:
        report['message'] = str(e) if isinstance(e, logic.BackupError) else f'{type(e).__name__} : {e}'
        report['detail'] = traceback.format_exc()
        log(report['message'])
    try:
        with open(job['report'], 'w', encoding='utf-8') as f:
            json.dump(report, f, indent=1, ensure_ascii=False)
    except OSError:
        traceback.print_exc()
    if restart:
        log('Redémarrage de Calibre…')
        subprocess.Popen([job['calibre_exe']], close_fds=True,
                         creationflags=subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP)
    else:
        time.sleep(8)


main()
