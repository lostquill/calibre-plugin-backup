#!/usr/bin/env python
# Calibre plugin « Sauvegarder »: backup logic.
#
# This file depends on neither Calibre nor Qt: it can be tested on its own
# (see tests/test_logic.py). Safety rules enforced here:
#   - a backup is first written to a temporary folder ".en_cours_backup_MM_YYYY"
#     on the target drive, verified, and only then moved into place;
#   - nothing is deleted until the new backup has been verified;
#   - only folders named exactly backup_MM_YYYY are ever touched, and
#     only inside calibre_metadata_backups and calibre_config_backups;
#   - the backup that was just created is never deleted.

import datetime
import errno
import hashlib
import json
import os
import re
import shutil
import stat
import struct
import time
import traceback

EXPORT_SUBDIR = 'calibre_metadata_backups'
CONFIG_SUBDIR = 'calibre_config_backups'
SUBDIRS = {'export': EXPORT_SUBDIR, 'config': CONFIG_SUBDIR}

BACKUP_NAME_RE = re.compile(r'^backup_(\d{2})_(\d{4})$')
# Prefixes written to the drives: do not change them, or repair() would no longer recognize
# leftovers from a previous version.
IN_PROGRESS_PREFIX = '.en_cours_'
OLD_PREFIX = '.ancienne_'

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
    '''The drive's base folder does not exist (drive not mounted).'''


# ------------------------------------------------------------ names and sorting

def backup_name(date=None):
    date = date or datetime.date.today()
    return f'backup_{date.month:02d}_{date.year:04d}'


def sort_key(name):
    '''(year, month) for a valid backup_MM_YYYY name, otherwise None.'''
    m = BACKUP_NAME_RE.match(name)
    if not m:
        return None
    month, year = int(m.group(1)), int(m.group(2))
    if not 1 <= month <= 12:
        return None
    return year, month


def sort_newest_first(names):
    return sorted((n for n in names if sort_key(n)), key=sort_key, reverse=True)


def list_backups(root):
    '''backup_MM_YYYY folders in root, newest first.'''
    try:
        names = [n for n in os.listdir(root) if os.path.isdir(os.path.join(root, n))]
    except FileNotFoundError:
        return []
    return sort_newest_first(names)


def to_delete(names, keep, current):
    '''Backups to delete so that only `keep` remain (0 = keep everything).
    `current` (the one just created) is never in the result.'''
    if not keep or keep < 1:
        return []
    ordered = sort_newest_first(names)
    return [n for n in ordered[keep:] if n != current]


def is_mounted(base_dir):
    return bool(base_dir) and os.path.isdir(base_dir)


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

def _guard(root, name):
    '''Refuses any deletion or rename outside the backup folders.'''
    base = os.path.basename(os.path.normpath(root))
    if base not in SUBDIRS.values():
        raise BackupError(f'Sécurité : « {root} » n\'est pas un dossier de sauvegarde du module.')
    rest = name
    for prefix in (IN_PROGRESS_PREFIX, OLD_PREFIX):
        if name.startswith(prefix):
            rest = name[len(prefix):]
            break
    if sort_key(rest) is None or os.path.basename(name) != name:
        raise BackupError(f'Sécurité : « {name} » n\'est pas un nom de sauvegarde backup_MM_YYYY.')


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
    '''Cleans up leftovers of an interrupted backup (power cut, crash).'''
    try:
        names = os.listdir(root)
    except FileNotFoundError:
        return
    for name in names:
        if name.startswith(OLD_PREFIX) and sort_key(name[len(OLD_PREFIX):]):
            final = name[len(OLD_PREFIX):]
            if os.path.exists(os.path.join(root, final)):
                delete_backup(root, name)
                log(f'Reste d\'une ancienne opération supprimé : {name}')
            else:
                _rename(root, name, final)
                log(f'Sauvegarde {final} remise en place après une opération interrompue.')
    for name in names:
        if name.startswith(IN_PROGRESS_PREFIX) and sort_key(name[len(IN_PROGRESS_PREFIX):]):
            delete_backup(root, name)
            log(f'Dossier temporaire incomplet supprimé : {name}')


# ---------------------------------------------------------------- safe backup

def back_up(base_dir, kind, keep, fill, verify, *, date=None,
            dry_run=False, needed_bytes=0, log=lambda s: None):
    '''Creates (or replaces) backup_MM_YYYY in base_dir/<subfolder for kind>.

    fill(tmp)          writes the backup into the temporary folder, returns info;
    verify(tmp, info)  raises an exception if the backup is not good.
    Returns a result dict. On failure, nothing is deleted.'''
    if not is_mounted(base_dir):
        raise NotMounted(f'Dossier introuvable : {base_dir} (disque non monté ?)')
    root = os.path.join(base_dir, SUBDIRS[kind])
    name = backup_name(date)
    final = os.path.join(root, name)
    tmp_name, old_name = IN_PROGRESS_PREFIX + name, OLD_PREFIX + name
    tmp = os.path.join(root, tmp_name)
    exists = os.path.isdir(final)
    res = {'folder': final, 'name': name, 'replaced': exists, 'deleted': [],
           'warnings': [], 'file_count': 0, 'bytes': 0}

    if dry_run:
        log(f'[simulation] écrirait d\'abord dans : {tmp}')
        log(f'[simulation] puis {"remplacerait" if exists else "créerait"} : {final}')
        future = set(list_backups(root)) | {name}
        res['deleted'] = to_delete(future, keep, name)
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
    except BaseException:
        # failure or cancellation: remove the temporary folder, touch nothing else
        try:
            delete_backup(root, tmp_name)
        except OSError:
            pass
        raise
    res.update(check)

    # swap in: the month's old backup is deleted only once the new one is in place
    if exists:
        _rename(root, name, old_name)
    try:
        _rename(root, tmp_name, name)
    except BaseException:
        if exists:
            _rename(root, old_name, name)
        raise
    log(f'Sauvegarde en place : {final}')
    if exists:
        try:
            delete_backup(root, old_name)
            log(f'Ancienne sauvegarde du mois remplacée : {name}')
        except OSError as e:
            res['warnings'].append(f'L\'ancienne version de {name} n\'a pas pu être retirée ({e}) ; '
                                   f'elle le sera à la prochaine sauvegarde.')

    # rotation: only after a success, never the current month's backup
    for n in to_delete(list_backups(root), keep, name):
        try:
            delete_backup(root, n)
            res['deleted'].append(n)
            log(f'Rotation : supprimée {n}')
        except OSError as e:
            res['warnings'].append(f'{n} n\'a pas pu être supprimée ({e}).')
    if not res['bytes']:
        res['file_count'], res['bytes'] = folder_size(final)
    return res


def explain_error(e, base_dir):
    if isinstance(e, BackupError):
        return str(e)
    if isinstance(e, OSError) and (e.errno == errno.ENOSPC or getattr(e, 'winerror', None) in (39, 112)):
        return 'Disque plein : la sauvegarde n\'a pas pu être écrite. Rien n\'a été supprimé.'
    if not is_mounted(base_dir):
        return 'Le disque n\'est plus accessible (retiré ou démonté pendant la copie ?). Rien n\'a été supprimé.'
    return f'{type(e).__name__} : {e}'


def run_on_drives(drives, kind, fill, verify, *, needed_bytes=0, date=None,
                  dry_run=False, abort=None, progress=None, log=lambda s: None):
    '''Runs the backup on each drive; an error on one does not stop the other.
    drives: list of dicts {'name', 'folder', 'keep'}.
    fill(tmp, drive) and verify(tmp, info): see back_up().'''
    results = []
    cancelled = False
    for i, d in enumerate(drives):
        r = {'drive': d['name'], 'base': d['folder'], 'status': 'ok', 'message': '', 'detail': '',
             'deleted': [], 'warnings': [], 'bytes': 0, 'file_count': 0, 'duration': 0,
             'replaced': False, 'folder': ''}
        results.append(r)
        if cancelled or (abort is not None and abort.is_set()):
            cancelled = True
            r['status'], r['message'] = 'cancelled', 'Annulée avant de commencer.'
            continue
        if progress:
            progress(f'Disque {d["name"]}', i, len(drives))
        log(f'=== Disque {d["name"]} ({d["folder"]}) ===')
        start = time.monotonic()
        try:
            r.update(back_up(d['folder'], kind, d.get('keep', 0),
                             lambda tmp: fill(tmp, d), verify, date=date,
                             dry_run=dry_run, needed_bytes=needed_bytes, log=log))
            if dry_run:
                r['status'] = 'dry_run'
        except NotMounted as e:
            r['status'], r['message'] = 'not_mounted', str(e)
        except Cancelled:
            cancelled = True
            r['status'], r['message'] = 'cancelled', 'Annulée : rien n\'a été modifié sur ce disque.'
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


def summary_text(results, kind, dry_run=False):
    '''(level, title, lines); level is 'ok', 'warning' or 'error'.'''
    what = 'Export de toutes les données' if kind == 'export' else 'Export de la configuration'
    lines = []
    ok_count = 0
    for r in results:
        name = r['drive']
        if r['status'] == 'ok':
            ok_count += 1
            unit = 'partie(s)' if kind == 'export' else 'fichier(s)'
            lines.append(f'{name} : sauvegarde réussie et vérifiée ({format_size(r["bytes"])}, '
                         f'{r["file_count"]} {unit}, {format_duration(r["duration"])}) dans {r["folder"]}')
            if r['replaced']:
                lines.append(f'{name} : la sauvegarde précédente du même mois a été remplacée.')
        elif r['status'] == 'dry_run':
            lines.append(f'{name} : {"remplacerait" if r["replaced"] else "créerait"} {r["folder"]} '
                         f'(environ {format_size(r["bytes"])}).')
        elif r['status'] == 'not_mounted':
            lines.append(f'{name} : non monté, rien n\'a été fait sur ce disque ({r["base"]} introuvable).')
        elif r['status'] == 'cancelled':
            lines.append(f'{name} : {r["message"]}')
        else:
            lines.append(f'{name} : ÉCHEC. {r["message"]}')
        verb = 'supprimerait' if r['status'] == 'dry_run' else 'supprimée'
        for n in r['deleted']:
            lines.append(f'{name} : {verb} : {n}')
        for w in r['warnings']:
            lines.append(f'{name} : attention : {w}')
    if dry_run:
        return 'ok', f'SIMULATION ({what.lower()}) : rien n\'a été écrit ni supprimé', lines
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


def available_config_backups(drives):
    '''[(drive name, backup_MM_YYYY name, path)] on mounted drives, newest first.'''
    ans = []
    for d in drives:
        if not is_mounted(d['folder']):
            continue
        root = os.path.join(d['folder'], CONFIG_SUBDIR)
        for name in list_backups(root):
            ans.append((d['name'], name, os.path.join(root, name)))
    ans.sort(key=lambda x: sort_key(x[1]), reverse=True)
    return ans


def restore_plan(backup_dir, categories):
    '''Files (relative paths) that would be copied back, per selected category.'''
    if not os.path.isdir(backup_dir):
        raise BackupError(f'Sauvegarde introuvable : {backup_dir}')
    _, files = list_files(backup_dir)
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
