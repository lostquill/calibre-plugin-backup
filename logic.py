#!/usr/bin/env python
# Calibre plugin « Sauvegarder »: backup logic.
#
# This file depends on neither Calibre nor Qt: it can be tested on its own
# (see tests/test_logic.py).
#
# Layout under a destination's base folder (format 2, version 2.0.0):
#   calibre_config\reglages+base\YYYY-MM-DD_HHMMSS\   sauvegarde.json, reglages\…, base\metadata.db
#   calibre_config\base\YYYY-MM-DD_HHMMSS\            sauvegarde.json, base\metadata.db
#   calibre_config\reglages\YYYY-MM-DD_HHMMSS\        sauvegarde.json, reglages\…
#   calibre_complete\YYYY-MM-DD_HHMMSS\               sauvegarde.json, calibre-data\part-NNNN.calibre-data
# Older backups (version 1.x: calibre_config_backups\backup_MM_YYYY and
# calibre_metadata_backups\backup_MM_YYYY) are read for restoring, never modified.
#
# Safety rules enforced here:
#   - a backup is first written to a temporary folder ".en_cours_YYYY-MM-DD_HHMMSS"
#     on the target drive, verified, and only then renamed into place;
#   - a backup never replaces another one: each has its own folder, dated to the second;
#   - only dated folders (YYYY-MM-DD_HHMMSS) inside the plugin's own folders are ever
#     deleted, by rotation, after a verified success, and never the one just created.

import datetime
import errno
import hashlib
import json
import os
import re
import shutil
import sqlite3
import stat
import struct
import time
import traceback

# kinds of backup
CONFIG, COMPLETE = 'config', 'complete'
# contents of a configuration backup
SETTINGS, DATABASE = 'reglages', 'base'
CONTENT_ORDER = (SETTINGS, DATABASE)
CONTENT_TITLES = {SETTINGS: 'réglages', DATABASE: 'base'}

# folder names written to the drives: do not change them
CONFIG_ROOT = 'calibre_config'
COMPLETE_ROOT = 'calibre_complete'
CONFIG_SUBDIRS = {(SETTINGS, DATABASE): 'reglages+base', (DATABASE,): 'base', (SETTINGS,): 'reglages'}
DESCRIPTION = 'sauvegarde.json'
SETTINGS_DIR = 'reglages'
DATABASE_DIR = 'base'
CALIBRE_DATA_DIR = 'calibre-data'
LIBRARY_DB_NAME = 'metadata.db'
FORMAT_VERSION = 2
SNAPSHOT_RE = re.compile(r'^(\d{4})-(\d{2})-(\d{2})_(\d{2})(\d{2})(\d{2})$')
IN_PROGRESS_PREFIX = '.en_cours_'

# version 1.x layout, read only
LEGACY_CONFIG_SUBDIR = 'calibre_config_backups'
LEGACY_EXPORT_SUBDIR = 'calibre_metadata_backups'
LEGACY_DB_SUBDIR = 'library_database'
LEGACY_DB_INFO = 'library.json'
LEGACY_NAME_RE = re.compile(r'^backup_(\d{2})_(\d{4})$')
MONTHS = ('janvier', 'février', 'mars', 'avril', 'mai', 'juin', 'juillet', 'août',
          'septembre', 'octobre', 'novembre', 'décembre')

# Format of the part-NNNN.calibre-data files (same as calibre.utils.exim.Exporter)
PART_NAME_RE = re.compile(r'^part-(\d{4,})\.calibre-data$')
PART_TRAILER_FMT = '!II?'   # part number, version, "is last part"
INDEX_SIZE_FMT = '!Q'
TRAILER_SIZE = struct.calcsize(PART_TRAILER_FMT)
INDEX_SIZE_SIZE = struct.calcsize(INDEX_SIZE_FMT)


class BackupError(Exception):
    '''Error explained in French, shown to the user as is.'''


class Cancelled(Exception):
    '''The user clicked Cancel.'''


class NotMounted(BackupError):
    '''The drive that holds the base folder is not there (drive not mounted).'''


class FolderMissing(NotMounted):
    '''The drive is there, but the base folder does not exist and was not to be created.'''


# ------------------------------------------------------------ names and sorting

def normalize_contents(contents):
    '''Contents of a configuration backup in canonical order, e.g. ('reglages', 'base').'''
    wanted = set(contents or ())
    ans = tuple(c for c in CONTENT_ORDER if c in wanted)
    if not ans:
        raise BackupError('Choisissez au moins les réglages ou la base.')
    return ans


def contents_title(contents):
    '''"réglages + base", "base" or "réglages".'''
    return ' + '.join(CONTENT_TITLES[c] for c in normalize_contents(contents))


def backup_root(base_dir, kind, contents=()):
    '''Folder that holds the dated backups of one kind (and contents) under base_dir.'''
    if kind == COMPLETE:
        return os.path.join(base_dir, COMPLETE_ROOT)
    return os.path.join(base_dir, CONFIG_ROOT, CONFIG_SUBDIRS[normalize_contents(contents)])


def snapshot_name(now=None):
    return (now or datetime.datetime.now()).strftime('%Y-%m-%d_%H%M%S')


def snapshot_date(name):
    '''datetime of a valid YYYY-MM-DD_HHMMSS name, otherwise None.'''
    m = SNAPSHOT_RE.match(name)
    if not m:
        return None
    try:
        return datetime.datetime(*(int(x) for x in m.groups()))
    except ValueError:
        return None


def sort_newest_first(names):
    return sorted((n for n in names if snapshot_date(n)), reverse=True)


def list_snapshots(root):
    '''YYYY-MM-DD_HHMMSS folders in root, newest first.'''
    try:
        names = [n for n in os.listdir(root) if os.path.isdir(os.path.join(root, n))]
    except (FileNotFoundError, NotADirectoryError):
        return []
    return sort_newest_first(names)


def to_delete(names, keep, current):
    '''Backups to delete so that only `keep` remain (0 = keep everything).
    `current` (the one just created) is never in the result.'''
    if not keep or keep < 1:
        return []
    ordered = sort_newest_first(names)
    return [n for n in ordered[keep:] if n != current]


def legacy_date(name):
    '''datetime (first of the month) of a version 1.x backup_MM_YYYY name, otherwise None.'''
    m = LEGACY_NAME_RE.match(name)
    if not m:
        return None
    month, year = int(m.group(1)), int(m.group(2))
    if not 1 <= month <= 12:
        return None
    return datetime.datetime(year, month, 1)


def is_mounted(base_dir):
    '''True if the base folder exists.'''
    return bool(base_dir) and os.path.isdir(base_dir)


def drive_root(path):
    '''Root of the drive that holds path: "H:\\" or "\\\\server\\share\\", '' if unknown.'''
    drive = os.path.splitdrive(os.path.abspath(path))[0] if path else ''
    return drive + os.sep if drive else ''


# states of a destination's base folder
FOUND, MISSING, NO_DRIVE, NOT_SET = 'found', 'missing', 'no_drive', 'not_set'
STATE_TEXT = {
    FOUND: 'dossier trouvé',
    MISSING: 'dossier absent, sera créé',
    NO_DRIVE: 'lecteur absent',
    NOT_SET: 'aucun dossier choisi',
}


def folder_state(base_dir):
    '''FOUND (folder exists), MISSING (drive there, folder not), NO_DRIVE or NOT_SET.'''
    if not base_dir or not base_dir.strip():
        return NOT_SET
    if os.path.isdir(base_dir):
        return FOUND
    root = drive_root(base_dir)
    if root and os.path.isdir(root):
        return MISSING
    return NO_DRIVE


def create_base_folder(base_dir):
    '''Creates a missing base folder, only if its drive is there.'''
    state = folder_state(base_dir)
    if state == FOUND:
        return False
    if state != MISSING:
        raise NotMounted(f'Lecteur absent : {base_dir} (disque non monté ?)')
    os.makedirs(base_dir, exist_ok=True)
    return True


LOCAL, EXTERNAL = 'local', 'external'


def startup_place(external_folder, local_folder):
    '''Place to use when Calibre starts: the external folder if its drive is plugged in,
    otherwise the local folder if one was chosen; None to leave the setting as it is.'''
    if folder_state(external_folder) in (FOUND, MISSING):
        return EXTERNAL
    if local_folder and local_folder.strip():
        return LOCAL
    return None


def onedrive_roots(environ=None):
    '''OneDrive folders of this Windows account (personal and work), from the environment.'''
    environ = os.environ if environ is None else environ
    roots = []
    for key in ('OneDrive', 'OneDriveConsumer', 'OneDriveCommercial'):
        v = (environ.get(key) or '').strip()
        if v and os.path.normcase(os.path.normpath(v)) not in roots:
            roots.append(os.path.normcase(os.path.normpath(v)))
    return roots


def in_onedrive(path, roots=None):
    '''True if path is inside a OneDrive folder (synced to the cloud).'''
    if not path or not path.strip():
        return False
    p = os.path.normcase(os.path.normpath(os.path.abspath(path)))
    for root in onedrive_roots() if roots is None else roots:
        root = os.path.normcase(os.path.normpath(root))
        if p == root or p.startswith(root.rstrip(os.sep) + os.sep):
            return True
    return False


ONEDRIVE_WARNING = ('Ce dossier est dans OneDrive : les sauvegardes y seraient synchronisées comme la '
                    'bibliothèque. Si OneDrive abîme ou perd la bibliothèque, il peut en faire autant des '
                    'sauvegardes. Choisissez plutôt un dossier hors de OneDrive (par exemple dans Documents).')


def place_kind(path, system_drive=None):
    '''LOCAL if path is on the Windows drive (usually C:), otherwise EXTERNAL.'''
    system_drive = system_drive or os.environ.get('SystemDrive') or 'C:'
    drive = os.path.splitdrive(os.path.abspath(path))[0] if path else ''
    return LOCAL if drive and drive.rstrip('\\/').lower() == system_drive.rstrip('\\/').lower() else EXTERNAL


# -------------------------------------------------------------------- display

def format_size(num_bytes):
    num_bytes = float(num_bytes or 0)
    for unit in ('octets', 'Ko', 'Mo', 'Go'):
        if num_bytes < 1024 or unit == 'Go':
            if unit == 'octets':
                return f'{int(num_bytes)} octets'
            return f'{num_bytes:.1f} {unit}'.replace('.', ',')
        num_bytes /= 1024


def format_duration(seconds):
    seconds = int(round(seconds or 0))
    if seconds < 60:
        return f'{seconds} s'
    m, s = divmod(seconds, 60)
    if m < 60:
        return f'{m} min {s:02d} s'
    h, m = divmod(m, 60)
    return f'{h} h {m:02d} min'


def folder_size(path, exclude_top_level=()):
    '''(file count, bytes) of a folder.'''
    exclude = {e.lower() for e in exclude_top_level}
    count = total = 0
    for dirpath, dirnames, filenames in os.walk(path):
        if exclude and os.path.normcase(dirpath) == os.path.normcase(path):
            dirnames[:] = [d for d in dirnames if d.lower() not in exclude]
        for f in filenames:
            try:
                total += os.path.getsize(os.path.join(dirpath, f))
                count += 1
            except OSError:
                pass
    return count, total


# ------------------------------------------------------------ guarded deletion

def _is_plugin_root(root):
    root = os.path.normpath(root)
    name, parent = os.path.basename(root), os.path.basename(os.path.dirname(root))
    if name == COMPLETE_ROOT:
        return True
    return parent == CONFIG_ROOT and name in CONFIG_SUBDIRS.values()


def _guard(root, name):
    '''Refuses any deletion or rename outside the plugin's dated backup folders.'''
    if not _is_plugin_root(root):
        raise BackupError(f'Sécurité : « {root} » n\'est pas un dossier de sauvegarde du module.')
    rest = name[len(IN_PROGRESS_PREFIX):] if name.startswith(IN_PROGRESS_PREFIX) else name
    if snapshot_date(rest) is None or os.path.basename(name) != name:
        raise BackupError(f'Sécurité : « {name} » n\'est pas un nom de sauvegarde AAAA-MM-JJ_HHMMSS.')


def _rmtree(path):
    def retry(func, p, exc):
        os.chmod(p, stat.S_IWRITE)
        func(p)
    shutil.rmtree(path, onexc=retry)


def delete_backup(root, name):
    _guard(root, name)
    _rmtree(os.path.join(root, name))


def _rename(root, old, new, attempts=5):
    _guard(root, old)
    _guard(root, new)
    for i in range(attempts):
        try:
            os.rename(os.path.join(root, old), os.path.join(root, new))
            return
        except PermissionError:
            # an antivirus or Explorer sometimes holds the folder for a second
            if i == attempts - 1:
                raise
            time.sleep(1)


def repair(root, log=lambda s: None):
    '''Removes leftovers of an interrupted backup (power cut, crash).'''
    try:
        names = os.listdir(root)
    except FileNotFoundError:
        return
    for name in names:
        if name.startswith(IN_PROGRESS_PREFIX) and snapshot_date(name[len(IN_PROGRESS_PREFIX):]):
            delete_backup(root, name)
            log(f'Dossier temporaire incomplet supprimé : {name}')


# ---------------------------------------------------------------- safe backup

def back_up(base_dir, kind, keep, fill, verify, *, contents=(), description=None, now=None,
            create_missing=False, dry_run=False, needed_bytes=0, log=lambda s: None):
    '''Creates a new dated backup in base_dir/<folder for kind and contents>.

    fill(tmp)          writes the backup into the temporary folder, returns info;
    verify(tmp, info)  raises an exception if the backup is not good.
    description        extra fields for sauvegarde.json (library path, versions…).
    create_missing     creates base_dir if its drive is there but the folder is not.
    Returns a result dict. On failure, nothing is deleted.'''
    created = False
    state = folder_state(base_dir)
    if state == NO_DRIVE or state == NOT_SET:
        raise NotMounted(f'Lecteur absent : {base_dir} (disque non monté ?)')
    if kind == CONFIG:
        contents = normalize_contents(contents)
    if state == MISSING:
        if not create_missing:
            raise FolderMissing(f'Le dossier {base_dir} n\'existe pas (le lecteur est présent) ; il n\'a pas été créé.')
        if dry_run:
            log(f'[simulation] créerait le dossier de base : {base_dir}')
        else:
            os.makedirs(base_dir, exist_ok=True)
            log(f'Dossier de base créé : {base_dir}')
        created = True
    root = backup_root(base_dir, kind, contents)
    now = now or datetime.datetime.now()
    name = snapshot_name(now)
    for _ in range(60):   # two backups within the same second: take the next free second
        if not os.path.exists(os.path.join(root, name)) and not os.path.exists(os.path.join(root, IN_PROGRESS_PREFIX + name)):
            break
        now += datetime.timedelta(seconds=1)
        name = snapshot_name(now)
    final = os.path.join(root, name)
    tmp_name = IN_PROGRESS_PREFIX + name
    tmp = os.path.join(root, tmp_name)
    res = {'folder': final, 'name': name, 'deleted': [], 'warnings': [], 'file_count': 0, 'bytes': 0,
           'created_base': created}

    if dry_run:
        log(f'[simulation] écrirait d\'abord dans : {tmp}')
        log(f'[simulation] puis créerait : {final}')
        res['deleted'] = to_delete(list_snapshots(root) + [name], keep, name)
        for n in res['deleted']:
            log(f'[simulation] supprimerait : {os.path.join(root, n)}')
        res['bytes'] = needed_bytes
        return res

    os.makedirs(root, exist_ok=True)
    repair(root, log)
    if needed_bytes:
        free = shutil.disk_usage(root).free
        if free < needed_bytes * 1.02 + 50 * 1024 * 1024:
            raise BackupError(
                f'Pas assez de place sur le disque : il faut environ {format_size(needed_bytes)}, '
                f'il reste {format_size(free)}.')

    os.mkdir(tmp)
    try:
        log(f'Écriture dans le dossier temporaire {tmp}')
        info = fill(tmp)
        log('Vérification de la nouvelle sauvegarde…')
        check = verify(tmp, info) or {}
        res.update(check)
        if not res['bytes']:
            res['file_count'], res['bytes'] = folder_size(tmp)
        desc = dict(description or {})
        desc.update({'format': FORMAT_VERSION, 'kind': kind, 'created': now.isoformat(timespec='seconds'),
                     'file_count': res['file_count'], 'bytes': res['bytes']})
        if kind == CONFIG:
            desc['contents'] = list(contents)
        with open(os.path.join(tmp, DESCRIPTION), 'w', encoding='utf-8') as f:
            json.dump(desc, f, indent=1, ensure_ascii=False)
        _rename(root, tmp_name, name)
    except BaseException:
        # failure or cancellation: remove the temporary folder, touch nothing else
        try:
            if os.path.exists(tmp):
                delete_backup(root, tmp_name)
        except OSError:
            pass
        raise
    log(f'Sauvegarde en place : {final}')

    # rotation: only after a success, never the backup just created
    for n in to_delete(list_snapshots(root), keep, name):
        try:
            delete_backup(root, n)
            res['deleted'].append(n)
            log(f'Rotation : supprimée {n}')
        except OSError as e:
            res['warnings'].append(f'{n} n\'a pas pu être supprimée ({e}).')
    return res


def explain_error(e, base_dir):
    if isinstance(e, BackupError):
        return str(e)
    if isinstance(e, OSError) and (e.errno == errno.ENOSPC or getattr(e, 'winerror', None) in (39, 112)):
        return 'Disque plein : la sauvegarde n\'a pas pu être écrite. Rien n\'a été supprimé.'
    if not is_mounted(base_dir):
        return 'Le disque n\'est plus accessible (retiré ou démonté pendant la copie ?). Rien n\'a été supprimé.'
    return f'{type(e).__name__} : {e}'


def run_on_drives(drives, kind, fill, verify, *, contents=(), description=None, needed_bytes=0, now=None,
                  dry_run=False, abort=None, progress=None, log=lambda s: None):
    '''Runs the backup on each destination; an error on one does not stop the others.
    drives: list of dicts {'name', 'folder', 'keep', 'create' (optional)}.
    fill(tmp, drive) and verify(tmp, info): see back_up().'''
    results = []
    cancelled = False
    for i, d in enumerate(drives):
        r = {'drive': d['name'], 'base': d['folder'], 'status': 'ok', 'message': '', 'detail': '',
             'deleted': [], 'warnings': [], 'bytes': 0, 'file_count': 0, 'duration': 0,
             'folder': '', 'created_base': False}
        results.append(r)
        if cancelled or (abort is not None and abort.is_set()):
            cancelled = True
            r['status'], r['message'] = 'cancelled', 'Annulée avant de commencer.'
            continue
        if progress:
            progress(f'Destination {d["name"]}', i, len(drives))
        log(f'=== {d["name"]} ({d["folder"]}) ===')
        start = time.monotonic()
        try:
            r.update(back_up(d['folder'], kind, d.get('keep', 0),
                             lambda tmp: fill(tmp, d), verify, contents=contents, description=description,
                             now=now, create_missing=bool(d.get('create')), dry_run=dry_run,
                             needed_bytes=needed_bytes, log=log))
            if dry_run:
                r['status'] = 'dry_run'
        except FolderMissing as e:
            r['status'], r['message'] = 'folder_missing', str(e)
        except NotMounted as e:
            r['status'], r['message'] = 'not_mounted', str(e)
        except Cancelled:
            cancelled = True
            r['status'], r['message'] = 'cancelled', 'Annulée : rien n\'a été modifié dans cette destination.'
        except Exception as e:
            r['status'], r['message'] = 'error', explain_error(e, d['folder'])
            r['detail'] = traceback.format_exc()
            r['api_changed'] = bool(getattr(e, 'api_changed', False))
        r['duration'] = time.monotonic() - start
        if r['message']:
            log(r['message'])
    if progress:
        progress('Terminé', len(drives), len(drives))
    return results


def kind_title(kind, contents=()):
    if kind == COMPLETE:
        return 'Sauvegarde complète'
    return f'Sauvegarde de la configuration ({contents_title(contents)})'


def summary_text(results, kind, contents=(), dry_run=False):
    '''(level, title, lines); level is 'ok', 'warning' or 'error'.'''
    what = kind_title(kind, contents)
    lines = []
    ok_count = 0
    for r in results:
        name = r['drive']
        if r.get('created_base'):
            verb = 'créerait' if r['status'] == 'dry_run' else 'créé'
            lines.append(f'{name} : dossier de base {verb} : {r["base"]}')
        if r['status'] == 'ok':
            ok_count += 1
            unit = 'fichier(s)' if kind == CONFIG else 'partie(s)'
            lines.append(f'{name} : sauvegarde réussie et vérifiée ({format_size(r["bytes"])}, '
                         f'{r["file_count"]} {unit}, {format_duration(r["duration"])}) dans {r["folder"]}')
        elif r['status'] == 'dry_run':
            lines.append(f'{name} : créerait {r["folder"]} (environ {format_size(r["bytes"])}).')
        elif r['status'] == 'not_mounted':
            lines.append(f'{name} : non monté, rien n\'a été fait ({r["base"]} : lecteur absent).')
        elif r['status'] == 'folder_missing':
            lines.append(f'{name} : rien n\'a été fait, le dossier {r["base"]} n\'existe pas et n\'a pas été créé.')
        elif r['status'] == 'cancelled':
            lines.append(f'{name} : {r["message"]}')
        else:
            lines.append(f'{name} : ÉCHEC. {r["message"]}')
        verb = 'supprimerait' if r['status'] == 'dry_run' else 'supprimée'
        for n in r['deleted']:
            lines.append(f'{name} : {verb} (rotation) : {n}')
        for w in r['warnings']:
            lines.append(f'{name} : attention : {w}')
    if dry_run:
        return 'ok', f'SIMULATION ({what[0].lower() + what[1:]}) : rien n\'a été écrit ni supprimé', lines
    if ok_count == len(results):
        return 'ok', f'{what} : terminé', lines
    if ok_count:
        return 'warning', f'{what} : terminé en partie', lines
    if all(r['status'] == 'cancelled' for r in results):
        return 'warning', f'{what} : annulé, rien n\'a été modifié', lines
    return 'error', f'{what} : aucune sauvegarde faite', lines


# ------------------------------------------------------------- config copy

def list_files(src, exclude=('caches',)):
    '''(dirs, files) as relative paths; `exclude` lists top-level folders to skip.'''
    exclude = {e.lower() for e in exclude}
    dirs, files = [], []
    for dirpath, dirnames, filenames in os.walk(src):
        if os.path.normcase(dirpath) == os.path.normcase(src):
            dirnames[:] = [d for d in dirnames if d.lower() not in exclude]
        rel = os.path.relpath(dirpath, src)
        if rel != '.':
            dirs.append(rel)
        for f in filenames:
            files.append(os.path.normpath(os.path.join(rel, f)))
    return dirs, files


def copy_config(src, dest, abort=None, progress=None, exclude=('caches',)):
    '''Copies src to dest (without `exclude`). Returns {'expected': {relative: size}, 'skipped': [...]}.'''
    dirs, files = list_files(src, exclude)
    for d in dirs:
        os.makedirs(os.path.join(dest, d), exist_ok=True)
    expected, skipped = {}, []
    for i, rel in enumerate(files):
        if abort is not None and abort.is_set():
            raise Cancelled()
        if progress:
            progress(rel, i, len(files))
        s, d = os.path.join(src, rel), os.path.join(dest, rel)
        os.makedirs(os.path.dirname(d), exist_ok=True)
        for attempt in range(3):
            try:
                shutil.copy2(s, d)
                size = os.path.getsize(s)
                if os.path.getsize(d) == size:
                    expected[rel] = size
                    break
                # the file changed during the copy (Calibre is open): try again
            except FileNotFoundError:
                if not os.path.isdir(dest):
                    raise  # the destination itself has disappeared
                skipped.append(rel)  # a Calibre temporary file vanished in the meantime
                break
            except PermissionError:
                if attempt == 2:
                    raise
            time.sleep(0.5)
        else:
            raise BackupError(f'Le fichier {rel} change sans arrêt, copie impossible.')
    if progress:
        progress('', len(files), len(files))
    return {'expected': expected, 'skipped': skipped}


def verify_copy(dest, info):
    '''Compares the copy (file count and sizes) with what was read from the source.'''
    expected = info['expected']
    _, present = list_files(dest, exclude=())
    present = set(present)
    missing = sorted(set(expected) - present)
    extra = sorted(present - set(expected))
    if missing or extra:
        raise BackupError(f'Vérification échouée : {len(missing)} fichier(s) manquant(s), '
                          f'{len(extra)} en trop (ex. {(missing + extra)[0]}).')
    total = 0
    for rel, size in expected.items():
        actual = os.path.getsize(os.path.join(dest, rel))
        if actual != size:
            raise BackupError(f'Vérification échouée : {rel} fait {actual} octets au lieu de {size}.')
        total += actual
    if not expected:
        raise BackupError('Vérification échouée : aucun fichier copié.')
    return {'file_count': len(expected), 'bytes': total}


# ------------------------------------------------- Calibre export verification

def verify_export(folder, deep=False, expected_libraries=None, abort=None, progress=None):
    '''Checks a "part-NNNN.calibre-data" export: all parts present, continuous
    numbering, readable JSON index in the last part, sizes consistent with the
    index. deep=True re-reads everything and checks every file's hash.'''
    def fail(msg):
        raise BackupError('Vérification de l\'export échouée : ' + msg)

    parts = {}
    for name in os.listdir(folder):
        m = PART_NAME_RE.match(name)
        if not m:
            fail(f'fichier inattendu « {name} ».')
        parts[int(m.group(1))] = os.path.join(folder, name)
    if not parts:
        fail('aucun fichier part-NNNN.calibre-data.')
    n = max(parts)
    if sorted(parts) != list(range(1, n + 1)):
        fail('la numérotation des parties n\'est pas continue (il en manque).')

    sizes, version0 = {}, None
    for num in range(1, n + 1):
        size = os.path.getsize(parts[num])
        if size < TRAILER_SIZE:
            fail(f'la partie {num} est trop petite.')
        with open(parts[num], 'rb') as f:
            f.seek(-TRAILER_SIZE, os.SEEK_END)
            number, version, is_last = struct.unpack(PART_TRAILER_FMT, f.read(TRAILER_SIZE))
        if number != num:
            fail(f'la partie {num} porte le numéro interne {number}.')
        version0 = version if version0 is None else version0
        if version != version0:
            fail('les parties n\'ont pas toutes la même version.')
        if is_last != (num == n):
            fail(f'la partie {num} est incomplète ou la dernière partie manque.')
        sizes[num] = size

    tail = TRAILER_SIZE + INDEX_SIZE_SIZE
    if sizes[n] < tail:
        fail('la dernière partie ne contient pas d\'index.')
    with open(parts[n], 'rb') as f:
        f.seek(-tail, os.SEEK_END)
        (index_size,) = struct.unpack(INDEX_SIZE_FMT, f.read(INDEX_SIZE_SIZE))
        if index_size + tail > sizes[n]:
            fail('la taille de l\'index est incohérente.')
        f.seek(-tail - index_size, os.SEEK_END)
        raw = f.read(index_size)
    try:
        index = json.loads(raw)
    except ValueError:
        fail('l\'index (JSON) de la dernière partie est illisible.')
    fm = index.get('file_metadata') if isinstance(index, dict) else None
    if not isinstance(fm, dict) or not fm:
        fail('l\'index ne décrit aucun fichier.')
    if not isinstance(index.get('libraries'), dict) or not index['libraries']:
        fail('l\'index ne contient aucune bibliothèque.')
    if not index.get('config_dir'):
        fail('l\'index ne contient pas la configuration de Calibre.')
    if expected_libraries is not None:
        expected = {os.path.normcase(os.path.abspath(p)) for p in expected_libraries}
        if set(index['libraries']) != expected:
            fail('les bibliothèques exportées ne sont pas celles attendues.')

    # sizes: every file in the index must fit within the data parts (1 to n-1)
    data = {num: sizes[num] - TRAILER_SIZE for num in range(1, n)}
    part_start, cumul = {}, 0
    for num in range(1, n):
        part_start[num] = cumul
        cumul += data[num]
    total_data = cumul
    total = 0
    entries = []
    for key, value in fm.items():
        try:
            part, pos, size, digest = value[0], value[1], value[2], value[3]
            ok = part in data and 0 <= pos <= data[part] and size >= 0
        except (TypeError, IndexError):
            ok = False
        if not ok:
            fail(f'l\'entrée « {key} » de l\'index est invalide.')
        start = part_start[part] + pos
        if start + size > total_data:
            fail(f'« {key} » dépasse la fin des données (export tronqué ?).')
        total += size
        entries.append((start, size, digest, key))
    if total > total_data:
        fail('l\'index annonce plus de données que les parties n\'en contiennent.')

    if deep:
        entries.sort()
        done = 0
        open_num, open_file = None, None
        try:
            for start, size, digest, key in entries:
                if abort is not None and abort.is_set():
                    raise Cancelled()
                h = hashlib.sha1()
                num = max(k for k in part_start if part_start[k] <= start) if size else None
                pos, remaining = (start - part_start[num], size) if size else (0, 0)
                while remaining > 0:
                    if pos >= data[num]:
                        num, pos = num + 1, 0
                        continue
                    if open_num != num:
                        if open_file:
                            open_file.close()
                        open_file, open_num = open(parts[num], 'rb'), num
                    open_file.seek(pos)
                    block = open_file.read(min(remaining, data[num] - pos, 4 * 1024 * 1024))
                    if not block:
                        fail(f'lecture impossible de « {key} ».')
                    h.update(block)
                    pos += len(block)
                    remaining -= len(block)
                    done += len(block)
                    if progress:
                        progress('Relecture complète de l\'export', done >> 20, max(1, total >> 20))
                if h.hexdigest() != digest:
                    fail(f'« {key} » est abîmé (empreinte différente).')
        finally:
            if open_file:
                open_file.close()

    return {'file_count': n, 'bytes': sum(sizes.values()), 'index_file_count': len(fm),
            'libraries': sorted(index['libraries'])}


# --------------------------------------------------------- config restore

CATEGORIES = (
    ('plugins', 'Modules d\'extension et leurs réglages'),
    ('layout', 'Barres d\'outils et disposition des fenêtres'),
    ('icons', 'Icônes personnalisées'),
    ('other', 'Autres réglages (conversion, visionneur, polices, e-mail…)'),
    ('global', 'Réglages généraux, dont le chemin de la bibliothèque (global.py.json)'),
)
DEFAULT_CATEGORIES = ('plugins', 'layout', 'icons', 'other')
# the plugin itself and its settings (drive paths) are never overwritten
PROTECTED = ('plugins/sauvegarder.zip', 'plugins/sauvegarder.json')
PLUGIN_NAME = 'Sauvegarder'


def config_category(rel):
    r = rel.replace('\\', '/').lower()
    first = r.split('/')[0]
    if first == 'plugins' or r == 'customize.py.json':
        return 'plugins'
    if r in ('gui.json', 'gui.py.json'):
        return 'layout'
    if first in ('tb_icons', 'cc_icons'):
        return 'icons'
    if r == 'global.py.json':
        return 'global'
    return 'other'


# --------------------------------------------------------- finding backups

def read_description(folder):
    try:
        with open(os.path.join(folder, DESCRIPTION), encoding='utf-8') as f:
            d = json.load(f)
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def format_date(dt):
    return dt.strftime('%d/%m/%Y à %H:%M')


def _entry(path, date, label, settings_dir=None, db_path=None, calibre_data=None, info=None, legacy=False):
    contents = tuple(c for c, p in ((SETTINGS, settings_dir), (DATABASE, db_path)) if p)
    return {'path': path, 'date': date, 'label': label, 'legacy': legacy, 'info': info or {},
            'kind': COMPLETE if calibre_data else CONFIG, 'contents': contents,
            'settings_dir': settings_dir, 'db_path': db_path, 'calibre_data': calibre_data,
            'library_path': (info or {}).get('library_path', '')}


def _snapshot_entry(path):
    '''Entry for a YYYY-MM-DD_HHMMSS folder, from what it holds; None if it holds nothing usable.'''
    date = snapshot_date(os.path.basename(path))
    settings = os.path.join(path, SETTINGS_DIR)
    db = os.path.join(path, DATABASE_DIR, LIBRARY_DB_NAME)
    data = os.path.join(path, CALIBRE_DATA_DIR)
    settings = settings if os.path.isdir(settings) else None
    db = db if os.path.isfile(db) else None
    data = data if os.path.isdir(data) else None
    if not (settings or db or data):
        return None
    if data:
        what = 'sauvegarde complète'
    else:
        what = ' + '.join(CONTENT_TITLES[c] for c, p in ((SETTINGS, settings), (DATABASE, db)) if p)
    return _entry(path, date, f'{format_date(date)} : {what}', settings, db, data, read_description(path))


def _legacy_entry(path, export):
    date = legacy_date(os.path.basename(path))
    month = f'{MONTHS[date.month - 1]} {date.year}'
    if export:
        return _entry(path, date, f'{month} : sauvegarde complète (ancien format)', calibre_data=path, legacy=True)
    db = os.path.join(path, LEGACY_DB_SUBDIR, LIBRARY_DB_NAME)
    info = {}
    if os.path.isfile(db):
        try:
            with open(os.path.join(path, LEGACY_DB_SUBDIR, LEGACY_DB_INFO), encoding='utf-8') as f:
                info = json.load(f)
        except (OSError, ValueError):
            pass
    else:
        db = None
    what = 'réglages + base' if db else 'réglages'
    try:   # version 1.2 recorded the exact time of the database copy
        saved = datetime.datetime.fromisoformat(info['saved_at'])
        date, month = saved, format_date(saved)
    except (KeyError, TypeError, ValueError):
        pass
    return _entry(path, date, f'{month} : {what} (ancien format)', settings_dir=path, db_path=db, info=info, legacy=True)


def find_backups(path):
    '''Every backup found from a folder: a destination's base folder, calibre_config, one of its
    subfolders, calibre_complete, one dated backup, or the version 1.x folders. Newest first.'''
    if not path or not os.path.isdir(path):
        return []
    path = os.path.normpath(path)
    name = os.path.basename(path)
    parent = os.path.basename(os.path.dirname(path))
    ans = []
    if snapshot_date(name):
        e = _snapshot_entry(path)
        ans = [e] if e else []
    elif legacy_date(name) and parent.lower() in (LEGACY_CONFIG_SUBDIR, LEGACY_EXPORT_SUBDIR):
        ans = [_legacy_entry(path, parent.lower() == LEGACY_EXPORT_SUBDIR)]
    elif name == CONFIG_ROOT:
        for sub in CONFIG_SUBDIRS.values():
            ans += find_backups(os.path.join(path, sub))
    elif (name in CONFIG_SUBDIRS.values() and parent == CONFIG_ROOT) or name == COMPLETE_ROOT:
        for n in list_snapshots(path):
            e = _snapshot_entry(os.path.join(path, n))
            if e:
                ans.append(e)
    elif name.lower() in (LEGACY_CONFIG_SUBDIR, LEGACY_EXPORT_SUBDIR):
        try:
            names = os.listdir(path)
        except OSError:
            names = []
        for n in names:
            if legacy_date(n) and os.path.isdir(os.path.join(path, n)):
                ans.append(_legacy_entry(os.path.join(path, n), name.lower() == LEGACY_EXPORT_SUBDIR))
    else:
        for sub in (CONFIG_ROOT, COMPLETE_ROOT, LEGACY_CONFIG_SUBDIR, LEGACY_EXPORT_SUBDIR):
            if os.path.isdir(os.path.join(path, sub)):
                ans += find_backups(os.path.join(path, sub))
    ans.sort(key=lambda e: e['date'], reverse=True)
    return ans


WANTS = {
    'settings': lambda e: bool(e['settings_dir']),
    'database': lambda e: bool(e['db_path']),
    'complete': lambda e: bool(e['calibre_data']),
}


def available_backups(places, want):
    '''Backups holding `want` ('settings', 'database' or 'complete') in the given places
    [{'name', 'folder'}], newest first; each entry gets 'destination'. A folder found twice counts once.'''
    ans, seen = [], set()
    for p in places:
        for e in find_backups(p['folder']):
            key = os.path.normcase(os.path.abspath(e['path']))
            if key in seen or not WANTS[want](e):
                continue
            seen.add(key)
            e['destination'] = p['name']
            ans.append(e)
    ans.sort(key=lambda e: e['date'], reverse=True)
    return ans


def restore_plan(backup_dir, categories):
    '''Files (relative paths) that would be copied back, per selected category.'''
    if not os.path.isdir(backup_dir):
        raise BackupError(f'Sauvegarde introuvable : {backup_dir}')
    _, files = list_files(backup_dir, exclude=('caches', LEGACY_DB_SUBDIR))
    plan = {c: [] for c in categories}
    for rel in files:
        if rel.replace('\\', '/').lower() in PROTECTED:
            continue
        c = config_category(rel)
        if c in plan:
            plan[c].append(rel)
    return plan


def _adapt_customize(path, config_dir, plugin_entry):
    '''After customize.py.json is restored: keeps the Sauvegarder plugin registered and
    points every plugin to the plugins folder of THIS computer.'''
    with open(path, encoding='utf-8') as f:
        data = json.load(f)
    plugins = data.setdefault('plugins', {})
    for name, p in list(plugins.items()):
        local = os.path.join(config_dir, 'plugins', os.path.basename(str(p).replace('\\', '/')))
        if os.path.exists(local):
            plugins[name] = local
    if plugin_entry:
        plugins[PLUGIN_NAME] = plugin_entry
        for key in ('disabled_plugins',):
            v = data.get(key)
            if isinstance(v, dict) and PLUGIN_NAME in v.get('__value__', []):
                v['__value__'].remove(PLUGIN_NAME)
    with open(path, 'w', encoding='utf-8') as f:
        json.dump(data, f, indent=2, sort_keys=True, ensure_ascii=False)


def restore_config(backup_dir, config_dir, files, safety_dir, log=lambda s: None):
    '''Copies `files` from the backup into config_dir (Calibre must be CLOSED).
    1. full, verified safety copy of the current configuration into safety_dir;
    2. copy of the files; on error, the configuration is put back as it was.'''
    if not files:
        raise BackupError('Rien à restaurer.')
    for rel in files:
        if not os.path.isfile(os.path.join(backup_dir, rel)):
            raise BackupError(f'Fichier absent de la sauvegarde : {rel}. Rien n\'a été modifié.')
    if os.path.exists(safety_dir):
        raise BackupError(f'Le dossier de sécurité existe déjà : {safety_dir}')
    os.makedirs(safety_dir)
    before = copy_config(config_dir, safety_dir)
    verify_copy(safety_dir, before)
    log(f'Copie de sécurité de la configuration actuelle : {safety_dir} ({len(before["expected"])} fichiers)')

    plugin_entry = None
    try:
        with open(os.path.join(config_dir, 'customize.py.json'), encoding='utf-8') as f:
            plugin_entry = json.load(f).get('plugins', {}).get(PLUGIN_NAME)
    except (OSError, ValueError):
        pass

    done = []
    try:
        for rel in files:
            s, d = os.path.join(backup_dir, rel), os.path.join(config_dir, rel)
            os.makedirs(os.path.dirname(d), exist_ok=True)
            done.append(rel)
            shutil.copy2(s, d)
            if os.path.getsize(d) != os.path.getsize(s):
                raise BackupError(f'{rel} : copie incomplète.')
        # once all plugins are copied: adapt plugin registration to this computer
        for rel in files:
            if rel.replace('\\', '/').lower() == 'customize.py.json':
                _adapt_customize(os.path.join(config_dir, rel), config_dir, plugin_entry)
    except BaseException as e:
        log(f'Erreur pendant la restauration ({e}) : remise en état…')
        for rel in done:
            d = os.path.join(config_dir, rel)
            try:
                if rel in before['expected']:
                    shutil.copy2(os.path.join(safety_dir, rel), d)
                elif os.path.exists(d):
                    os.remove(d)
            except OSError as e2:
                log(f'  {rel} n\'a pas pu être remis ({e2}) ; il est dans {safety_dir}')
        raise BackupError(f'La restauration a échoué ({explain_error(e, backup_dir)}). '
                          f'La configuration a été remise comme avant.') from e
    log(f'{len(files)} fichier(s) restauré(s) depuis {backup_dir}')
    return {'file_count': len(files), 'safety_dir': safety_dir}


# --------------------------------------------------------- library database

def check_database(path):
    '''Raises BackupError unless SQLite's integrity check of the file says "ok".'''
    try:
        con = sqlite3.connect(f'file:{path}?mode=ro', uri=True)
        try:
            rows = con.execute('PRAGMA integrity_check').fetchall()
        finally:
            con.close()
    except sqlite3.Error as e:
        raise BackupError(f'Copie de la base de la bibliothèque illisible ({e}).')
    if rows != [('ok',)]:
        raise BackupError('Copie de la base de la bibliothèque abîmée : '
                          + '; '.join(str(r[0]) for r in rows[:3]))


def copy_library_db(dest_dir, backup_func):
    '''Writes dest_dir/metadata.db with backup_func(path) (Calibre's db.backend.backup_database,
    safe while Calibre writes) and checks it. Returns {'expected': {name: size}, 'bytes'}.'''
    os.makedirs(dest_dir, exist_ok=True)
    db_path = os.path.join(dest_dir, LIBRARY_DB_NAME)
    backup_func(db_path)
    check_database(db_path)
    size = os.path.getsize(db_path)
    return {'expected': {LIBRARY_DB_NAME: size}, 'bytes': size}


def verify_config_backup(tmp, info):
    '''Checks a configuration backup written by fill(): settings copy and database copy.'''
    count = total = 0
    if 'settings' in info:
        v = verify_copy(os.path.join(tmp, SETTINGS_DIR), info['settings'])
        count, total = count + v['file_count'], total + v['bytes']
    if 'database' in info:
        db = os.path.join(tmp, DATABASE_DIR, LIBRARY_DB_NAME)
        if not os.path.isfile(db) or os.path.getsize(db) != info['database']['bytes']:
            raise BackupError('Vérification échouée : la copie de la base de la bibliothèque est incomplète.')
        check_database(db)
        count, total = count + 1, total + info['database']['bytes']
    if not count:
        raise BackupError('Vérification échouée : rien n\'a été copié.')
    return {'file_count': count, 'bytes': total}


# SQLite side files: a leftover journal next to an older database would damage it
DB_SIDE_FILES = ('-journal', '-wal', '-shm')


def restore_library_db(source_db, library_path, safety_dir, log=lambda s: None):
    '''Puts a backed-up metadata.db back into library_path (Calibre must be CLOSED).
    1. checks the backup copy with SQLite;
    2. moves the current metadata.db (and any journal) into safety_dir/library_database;
    3. copies the backup in, checks it; on error, the current database is put back.'''
    check_database(source_db)
    target = os.path.join(library_path, LIBRARY_DB_NAME)
    if not os.path.isdir(library_path):
        raise BackupError(f'Dossier de la bibliothèque introuvable : {library_path}. Rien n\'a été modifié.')
    keep_dir = os.path.join(safety_dir, DATABASE_DIR)
    os.makedirs(keep_dir, exist_ok=True)
    kept = []
    if os.path.exists(target):
        shutil.copy2(target, os.path.join(keep_dir, LIBRARY_DB_NAME))
        if os.path.getsize(os.path.join(keep_dir, LIBRARY_DB_NAME)) != os.path.getsize(target):
            raise BackupError('La copie de sécurité de la base actuelle est incomplète. Rien n\'a été modifié.')
        kept.append(LIBRARY_DB_NAME)
    for suffix in DB_SIDE_FILES:
        side = target + suffix
        if os.path.exists(side):
            shutil.move(side, os.path.join(keep_dir, LIBRARY_DB_NAME + suffix))
            kept.append(LIBRARY_DB_NAME + suffix)
    log(f'Copie de sécurité de la base actuelle : {keep_dir}')

    tmp = target + '.restauration'
    try:
        shutil.copy2(source_db, tmp)
        check_database(tmp)
        os.replace(tmp, target)
    except BaseException as e:
        log(f'Erreur pendant la restauration de la base ({e}) : remise en état…')
        try:
            if os.path.exists(tmp):
                os.remove(tmp)
            for name in kept:
                shutil.copy2(os.path.join(keep_dir, name), os.path.join(library_path, name))
        except OSError as e2:
            log(f'  la base actuelle n\'a pas pu être remise ({e2}) ; elle est dans {keep_dir}')
        raise BackupError(f'La restauration de la base a échoué ({explain_error(e, library_path)}). '
                          f'La base a été remise comme avant.') from e
    log(f'Base de la bibliothèque remise depuis {source_db}')
    return {'safety_dir': safety_dir}
