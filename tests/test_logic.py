#!/usr/bin/env python
# Automated tests for the « Sauvegarder » plugin logic.
# Run with Calibre's Python:
#   "C:\Program Files\Calibre2\calibre-debug.exe" -e tests\test_logic.py
# Everything happens in a temporary folder: no real backup folder is touched.

import datetime
import json
import os
import shutil
import sqlite3
import sys
import tempfile
import threading
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
import logic as L  # noqa: E402

NOW = datetime.datetime(2026, 12, 10, 17, 47, 47)
BOTH = (L.SETTINGS, L.DATABASE)


def write(path, content=b'x'):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, 'wb') as f:
        f.write(content)


def absent_drive():
    '''A drive letter with nothing mounted on it, for "lecteur absent" cases.'''
    for letter in 'QRSTUVWXYZJLMNOP':
        if not os.path.exists(letter + ':\\'):
            return letter + ':'
    raise unittest.SkipTest('aucune lettre de lecteur libre')


def at(minutes):
    return NOW + datetime.timedelta(minutes=minutes)


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix='test_sauvegarder_')
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.base = os.path.join(self.tmp, 'disque', 'Sauvegardes')
        os.makedirs(self.base)
        self.root = L.backup_root(self.base, L.CONFIG, BOTH)   # calibre_config\reglages+base

    def fake(self, *names, root=None):
        for n in names:
            write(os.path.join(root or self.root, n, 'reglages', 'fichier.txt'), n.encode())

    def listing(self, root=None):
        return sorted(os.listdir(root or self.root))

    @staticmethod
    def filler(marker=b'nouveau'):
        def f(tmp):
            write(os.path.join(tmp, 'reglages', 'fichier.txt'), marker)
            return {}
        return f

    def back_up(self, keep=0, fill=None, verify=None, base=None, contents=BOTH, **kw):
        kw.setdefault('now', NOW)
        return L.back_up(base or self.base, L.CONFIG, keep, fill or self.filler(),
                         verify or (lambda tmp, info: None), contents=contents, **kw)


class TestNames(unittest.TestCase):
    def test_snapshot_name(self):
        self.assertEqual(L.snapshot_name(NOW), '2026-12-10_174747')
        self.assertEqual(L.snapshot_date('2026-12-10_174747'), NOW)
        self.assertRegex(L.snapshot_name(), r'^\d{4}-\d{2}-\d{2}_\d{6}$')

    def test_strict_pattern(self):
        for bad in ('2026-13-10_174747', '2026-12-32_174747', '2026-12-10_246060', '2026-12-10 174747',
                    '2026-12-10_174747 ', '.en_cours_2026-12-10_174747', 'backup_12_2026', '2026-12-10',
                    '2026-12-10_174747_x', 'x2026-12-10_174747'):
            self.assertIsNone(L.snapshot_date(bad), bad)

    def test_sort_is_chronological(self):
        names = ['2026-01-02_000000', '2025-12-31_235959', '2026-12-10_174747', '2026-12-10_090000', 'autre']
        self.assertEqual(L.sort_newest_first(names),
                         ['2026-12-10_174747', '2026-12-10_090000', '2026-01-02_000000', '2025-12-31_235959'])

    def test_rotation(self):
        names = ['2026-12-01_000000', '2026-12-02_000000', '2026-12-03_000000', '2026-12-04_000000']
        self.assertEqual(L.to_delete(names, 2, '2026-12-04_000000'), ['2026-12-02_000000', '2026-12-01_000000'])
        self.assertEqual(L.to_delete(names, 0, '2026-12-04_000000'), [])
        # wrong clock: the backup just made is the oldest, it is kept anyway
        self.assertEqual(L.to_delete(names, 1, '2026-12-01_000000'), ['2026-12-03_000000', '2026-12-02_000000'])

    def test_contents(self):
        self.assertEqual(L.normalize_contents(['base', 'reglages']), BOTH)
        self.assertEqual(L.contents_title(['base']), 'base')
        self.assertEqual(L.contents_title(BOTH), 'réglages + base')
        with self.assertRaises(L.BackupError):
            L.normalize_contents([])
        b = os.path.join('X', 'S')
        self.assertEqual(L.backup_root(b, L.CONFIG, BOTH), os.path.join(b, 'calibre_config', 'reglages+base'))
        self.assertEqual(L.backup_root(b, L.CONFIG, ['base']), os.path.join(b, 'calibre_config', 'base'))
        self.assertEqual(L.backup_root(b, L.CONFIG, ['reglages']), os.path.join(b, 'calibre_config', 'reglages'))
        self.assertEqual(L.backup_root(b, L.COMPLETE), os.path.join(b, 'calibre_complete'))

    def test_legacy_names(self):
        self.assertEqual(L.legacy_date('backup_12_2026'), datetime.datetime(2026, 12, 1))
        self.assertIsNone(L.legacy_date('backup_13_2026'))

    def test_formats(self):
        self.assertEqual(L.format_size(7 * 1024 * 1024), '7,0 Mo')
        self.assertEqual(L.format_duration(75), '1 min 15 s')
        self.assertEqual(L.format_date(NOW), '10/12/2026 à 17:47')


class TestBackUp(Base):
    def test_creates_dated_folder_with_description(self):
        r = self.back_up(description={'library_path': 'C:\\Bib'})
        self.assertEqual(self.listing(), ['2026-12-10_174747'])
        self.assertEqual(r['folder'], os.path.join(self.root, '2026-12-10_174747'))
        with open(os.path.join(r['folder'], L.DESCRIPTION), encoding='utf-8') as f:
            d = json.load(f)
        self.assertEqual(d['kind'], 'config')
        self.assertEqual(d['contents'], ['reglages', 'base'])
        self.assertEqual(d['created'], '2026-12-10T17:47:47')
        self.assertEqual(d['library_path'], 'C:\\Bib')
        self.assertEqual(d['format'], 2)

    def test_never_replaces_another_backup(self):
        self.back_up(fill=self.filler(b'premiere'))
        self.back_up(fill=self.filler(b'deuxieme'), now=at(1))
        self.back_up(fill=self.filler(b'meme seconde'), now=at(1))   # same second: next free second
        self.assertEqual(self.listing(), ['2026-12-10_174747', '2026-12-10_174847', '2026-12-10_174848'])
        with open(os.path.join(self.root, '2026-12-10_174747', 'reglages', 'fichier.txt'), 'rb') as f:
            self.assertEqual(f.read(), b'premiere')

    def test_contents_go_to_their_own_folder(self):
        self.back_up(contents=['base'])
        self.back_up(contents=['reglages'])
        self.back_up()
        cfg = os.path.join(self.base, 'calibre_config')
        self.assertEqual(sorted(os.listdir(cfg)), ['base', 'reglages', 'reglages+base'])
        for sub in os.listdir(cfg):
            self.assertEqual(os.listdir(os.path.join(cfg, sub)), ['2026-12-10_174747'])

    def test_rotation_per_contents(self):
        self.fake('2026-12-01_000000', '2026-12-02_000000', '2026-12-03_000000')
        base_only = L.backup_root(self.base, L.CONFIG, ['base'])
        self.fake('2026-11-01_000000', root=base_only)
        os.makedirs(os.path.join(self.root, 'autre dossier'))
        write(os.path.join(self.root, '2020-01-01_000000'))        # a FILE, not a folder: ignored
        r = self.back_up(keep=2)
        self.assertEqual(r['deleted'], ['2026-12-02_000000', '2026-12-01_000000'])
        self.assertEqual(self.listing(), ['2020-01-01_000000', '2026-12-03_000000', '2026-12-10_174747', 'autre dossier'])
        self.assertEqual(os.listdir(base_only), ['2026-11-01_000000'])   # another kind: untouched

    def test_write_failure_deletes_nothing(self):
        self.fake('2026-12-01_000000', '2026-12-02_000000', '2026-12-03_000000')

        def broken(tmp):
            write(os.path.join(tmp, 'moitie.txt'))
            raise OSError(28, 'No space left on device')
        with self.assertRaises(OSError):
            self.back_up(keep=1, fill=broken)
        self.assertEqual(self.listing(), ['2026-12-01_000000', '2026-12-02_000000', '2026-12-03_000000'])

    def test_verification_failure_deletes_nothing(self):
        self.fake('2026-12-01_000000', '2026-12-02_000000')

        def reject(tmp, info):
            raise L.BackupError('mauvaise')
        with self.assertRaises(L.BackupError):
            self.back_up(keep=1, verify=reject)
        self.assertEqual(self.listing(), ['2026-12-01_000000', '2026-12-02_000000'])

    def test_cancel_deletes_nothing(self):
        self.fake('2026-12-01_000000')

        def cancel(tmp):
            raise L.Cancelled()
        with self.assertRaises(L.Cancelled):
            self.back_up(keep=1, fill=cancel)
        self.assertEqual(self.listing(), ['2026-12-01_000000'])

    def test_dry_run_writes_nothing(self):
        self.fake('2026-12-01_000000', '2026-12-02_000000', '2026-12-03_000000')
        lines = []

        def forbidden(*a):
            raise AssertionError('la simulation ne doit rien écrire')
        r = self.back_up(keep=2, fill=forbidden, verify=forbidden, dry_run=True, log=lines.append)
        self.assertEqual(r['deleted'], ['2026-12-02_000000', '2026-12-01_000000'])
        self.assertEqual(self.listing(), ['2026-12-01_000000', '2026-12-02_000000', '2026-12-03_000000'])
        self.assertTrue(any('supprimerait' in x and '2026-12-01_000000' in x for x in lines))

    def test_dry_run_without_folder_creates_nothing(self):
        self.back_up(dry_run=True)
        self.assertFalse(os.path.exists(os.path.join(self.base, 'calibre_config')))

    def test_not_enough_space(self):
        with self.assertRaises(L.BackupError) as cm:
            self.back_up(needed_bytes=10 ** 18)
        self.assertIn('Pas assez de place', str(cm.exception))
        self.assertEqual(self.listing(), [])

    def test_repair_removes_interrupted_backup(self):
        self.fake('.en_cours_2026-12-09_100000', '2026-12-01_000000', '.autre')
        L.repair(self.root)
        self.assertEqual(self.listing(), ['.autre', '2026-12-01_000000'])

    def test_guard_rejects_other_folders(self):
        elsewhere = os.path.join(self.tmp, 'ailleurs')
        self.fake('2026-12-01_000000', root=elsewhere)
        with self.assertRaises(L.BackupError):
            L.delete_backup(elsewhere, '2026-12-01_000000')     # not one of the plugin's folders
        fake_config = os.path.join(self.tmp, 'calibre_config', 'photos')
        self.fake('2026-12-01_000000', root=fake_config)
        with self.assertRaises(L.BackupError):
            L.delete_backup(fake_config, '2026-12-01_000000')   # calibre_config\photos: not a kind
        self.fake('photos', 'backup_12_2026')
        for name in ('photos', '..', '2026-12-01_000000\\..', '.en_cours_photos', 'backup_12_2026'):
            with self.assertRaises(L.BackupError):
                L.delete_backup(self.root, name)
        legacy = os.path.join(self.base, L.LEGACY_CONFIG_SUBDIR)
        self.fake('backup_12_2026', root=legacy)
        with self.assertRaises(L.BackupError):
            L.delete_backup(legacy, 'backup_12_2026')            # version 1.x backups: never touched
        self.assertTrue(os.path.isdir(os.path.join(legacy, 'backup_12_2026')))
        self.assertTrue(os.path.isdir(os.path.join(elsewhere, '2026-12-01_000000')))
        self.assertTrue(os.path.isdir(os.path.join(self.root, 'photos')))

    def test_complete_backup_layout(self):
        def fill(tmp):
            write(os.path.join(tmp, L.CALIBRE_DATA_DIR, 'part-0001.calibre-data'))
            return {}
        r = L.back_up(self.base, L.COMPLETE, 0, fill, lambda t, i: None, now=NOW)
        self.assertEqual(r['folder'], os.path.join(self.base, 'calibre_complete', '2026-12-10_174747'))
        self.assertEqual(sorted(os.listdir(r['folder'])), [L.CALIBRE_DATA_DIR, L.DESCRIPTION])
        # the folder given to Calibre's import holds nothing but the parts
        self.assertEqual(os.listdir(os.path.join(r['folder'], L.CALIBRE_DATA_DIR)), ['part-0001.calibre-data'])


class TestSeveralDrives(Base):
    def drives(self):
        self.base2 = os.path.join(self.tmp, 'disque2', 'Sauvegardes')
        os.makedirs(self.base2)
        return [{'name': 'Data', 'folder': self.base, 'keep': 0},
                {'name': 'Backup', 'folder': self.base2, 'keep': 2}]

    def run_drives(self, drives, fill=None, **kw):
        kw.setdefault('now', NOW)
        return L.run_on_drives(drives, L.CONFIG, fill or (lambda tmp, d: self.filler()(tmp)),
                               lambda tmp, info: None, contents=BOTH, **kw)

    def test_two_drives_rotation_per_drive(self):
        d = self.drives()
        r2 = L.backup_root(self.base2, L.CONFIG, BOTH)
        self.fake('2026-12-01_000000', '2026-12-02_000000', '2026-12-03_000000')
        self.fake('2026-12-01_000000', '2026-12-02_000000', '2026-12-03_000000', root=r2)
        res = self.run_drives(d)
        self.assertEqual([r['status'] for r in res], ['ok', 'ok'])
        self.assertEqual(len(self.listing()), 4)                       # Data keeps everything
        self.assertEqual(self.listing(r2), ['2026-12-03_000000', '2026-12-10_174747'])
        level, title, lines = L.summary_text(res, L.CONFIG, BOTH)
        self.assertEqual(level, 'ok')
        self.assertEqual(title, 'Sauvegarde de la configuration (réglages + base) : terminé')
        self.assertIn('Backup : supprimée (rotation) : 2026-12-02_000000', lines)

    def test_one_drive_not_mounted_other_continues(self):
        d = self.drives()
        d[1]['folder'] = absent_drive() + '\\Kindle'   # K: unplugged
        res = self.run_drives(d)
        self.assertEqual([r['status'] for r in res], ['ok', 'not_mounted'])
        level, title, lines = L.summary_text(res, L.CONFIG, BOTH)
        self.assertEqual(level, 'warning')
        self.assertTrue(any(x.startswith('Backup : non monté') for x in lines))

    def test_error_on_one_drive_other_continues(self):
        d = self.drives()

        def fill(tmp, drive):
            if drive['name'] == 'Data':
                raise OSError(28, 'No space left on device')
            return self.filler()(tmp)
        res = self.run_drives(d, fill)
        self.assertEqual([r['status'] for r in res], ['error', 'ok'])
        self.assertIn('Disque plein', res[0]['message'])
        self.assertEqual(self.listing(), [])

    def test_drive_removed_during_copy(self):
        d = self.drives()

        def fill(tmp, drive):
            if drive['name'] == 'Data':
                os.rename(os.path.dirname(self.base), os.path.join(self.tmp, 'ejecte'))
                raise FileNotFoundError(2, 'chemin introuvable')
            return self.filler()(tmp)
        res = self.run_drives(d, fill)
        self.assertEqual([r['status'] for r in res], ['error', 'ok'])
        self.assertIn('plus accessible', res[0]['message'])

    def test_cancel_stops_everything(self):
        d = self.drives()
        abort = threading.Event()

        def fill(tmp, drive):
            abort.set()
            raise L.Cancelled()
        res = self.run_drives(d, fill, abort=abort)
        self.assertEqual([r['status'] for r in res], ['cancelled', 'cancelled'])
        self.assertEqual(os.listdir(self.base2), [])
        level, title, lines = L.summary_text(res, L.CONFIG, BOTH)
        self.assertEqual(level, 'warning')
        self.assertIn('annulé', title)

    def test_dry_run(self):
        res = self.run_drives(self.drives(), dry_run=True)
        self.assertEqual([r['status'] for r in res], ['dry_run', 'dry_run'])
        self.assertIn('SIMULATION', L.summary_text(res, L.CONFIG, BOTH, dry_run=True)[1])
        self.assertEqual(os.listdir(self.base), [])


class TestFolderStates(Base):
    def test_three_states(self):
        self.assertEqual(L.folder_state(self.base), L.FOUND)
        missing = os.path.join(self.tmp, 'pas_encore', 'Kindle')
        self.assertEqual(L.folder_state(missing), L.MISSING)
        self.assertEqual(L.folder_state(absent_drive() + '\\Kindle'), L.NO_DRIVE)
        self.assertEqual(L.folder_state(''), L.NOT_SET)
        self.assertEqual(L.folder_state('   '), L.NOT_SET)
        self.assertEqual(L.STATE_TEXT[L.MISSING], 'dossier absent, sera créé')
        self.assertEqual(L.STATE_TEXT[L.NO_DRIVE], 'lecteur absent')

    def test_drive_root(self):
        self.assertEqual(L.drive_root('H:\\Kindle'), 'H:\\')
        self.assertEqual(L.drive_root('\\\\serveur\\partage\\Kindle'), '\\\\serveur\\partage\\')

    def test_missing_folder_not_created_without_permission(self):
        missing = os.path.join(self.tmp, 'pas_encore', 'Kindle')
        with self.assertRaises(L.FolderMissing):
            self.back_up(base=missing)
        self.assertFalse(os.path.exists(os.path.join(self.tmp, 'pas_encore')))

    def test_missing_folder_created_when_allowed(self):
        missing = os.path.join(self.tmp, 'pas_encore', 'Kindle')
        r = self.back_up(base=missing, create_missing=True)
        self.assertTrue(r['created_base'])
        self.assertTrue(os.path.isdir(os.path.join(missing, 'calibre_config', 'reglages+base', '2026-12-10_174747')))

    def test_missing_folder_dry_run_creates_nothing(self):
        missing = os.path.join(self.tmp, 'pas_encore', 'Kindle')
        lines = []
        r = self.back_up(base=missing, create_missing=True, dry_run=True, log=lines.append)
        self.assertTrue(r['created_base'])
        self.assertFalse(os.path.exists(missing))
        self.assertTrue(any('créerait le dossier de base' in x for x in lines))

    def test_absent_drive_never_created(self):
        base = absent_drive() + '\\Kindle'
        with self.assertRaises(L.NotMounted) as cm:
            self.back_up(base=base, create_missing=True)
        self.assertNotIsInstance(cm.exception, L.FolderMissing)
        with self.assertRaises(L.NotMounted):
            L.create_base_folder(base)

    def test_create_base_folder(self):
        missing = os.path.join(self.tmp, 'a', 'b')
        self.assertTrue(L.create_base_folder(missing))
        self.assertTrue(os.path.isdir(missing))
        self.assertFalse(L.create_base_folder(missing))   # already there

    def test_run_on_drives_states_and_summary(self):
        missing = os.path.join(self.tmp, 'pas_encore', 'Kindle')
        drives = [{'name': 'H: Data', 'folder': absent_drive() + '\\Kindle', 'keep': 0},
                  {'name': 'Local', 'folder': missing, 'keep': 0},
                  {'name': 'Créé', 'folder': os.path.join(self.tmp, 'cree'), 'keep': 0, 'create': True}]
        res = L.run_on_drives(drives, L.CONFIG, lambda tmp, d: self.filler()(tmp), lambda t, i: None,
                              contents=['base'], now=NOW)
        self.assertEqual([r['status'] for r in res], ['not_mounted', 'folder_missing', 'ok'])
        level, title, lines = L.summary_text(res, L.CONFIG, ['base'])
        self.assertEqual(level, 'warning')
        self.assertEqual(title, 'Sauvegarde de la configuration (base) : terminé en partie')
        self.assertTrue(any(x.startswith('H: Data : non monté') and 'lecteur absent' in x for x in lines))
        self.assertTrue(any(x.startswith('Local : rien n\'a été fait') for x in lines))
        self.assertTrue(any(x.startswith('Créé : dossier de base créé') for x in lines))


class TestPlaces(Base):
    def test_place_kind(self):
        self.assertEqual(L.place_kind('C:\\Users\\moi\\Sauvegardes', 'C:'), L.LOCAL)
        self.assertEqual(L.place_kind('c:\\x', 'C:\\'), L.LOCAL)
        self.assertEqual(L.place_kind('H:\\Kindle', 'C:'), L.EXTERNAL)
        self.assertEqual(L.place_kind('K:\\Kindle', 'C:'), L.EXTERNAL)
        self.assertEqual(L.place_kind('\\\\serveur\\partage', 'C:'), L.EXTERNAL)
        self.assertEqual(L.place_kind('D:\\Sauvegardes', 'D:'), L.LOCAL)

    def test_startup_place(self):
        present = self.base                                   # this computer's drive: plugged in
        missing_on_present_drive = os.path.join(self.tmp, 'pas_encore')
        absent = absent_drive() + '\\Kindle'
        self.assertEqual(L.startup_place(present, 'C:\\Sauvegardes'), L.EXTERNAL)
        self.assertEqual(L.startup_place(missing_on_present_drive, 'C:\\Sauvegardes'), L.EXTERNAL)
        self.assertEqual(L.startup_place(absent, 'C:\\Sauvegardes'), L.LOCAL)
        self.assertIsNone(L.startup_place(absent, ''))       # no local folder yet: leave as is
        self.assertIsNone(L.startup_place('', ''))

    def test_onedrive(self):
        env = {'OneDrive': 'C:\\Users\\moi\\OneDrive', 'OneDriveConsumer': 'C:\\Users\\moi\\OneDrive\\',
               'OneDriveCommercial': 'D:\\Travail\\OneDrive - Société'}
        roots = L.onedrive_roots(env)
        self.assertEqual(len(roots), 2)
        for p in ('C:\\Users\\moi\\OneDrive', 'c:\\users\\MOI\\OneDrive\\Dossiers\\Kindle',
                  'D:\\Travail\\OneDrive - Société\\x'):
            self.assertTrue(L.in_onedrive(p, roots), p)
        for p in ('C:\\Users\\moi\\Documents\\Sauvegardes Calibre', 'C:\\Users\\moi\\OneDrive2', 'H:\\Kindle', ''):
            self.assertFalse(L.in_onedrive(p, roots), p)
        self.assertEqual(L.onedrive_roots({}), [])

    def test_backup_to_local_folder(self):
        # the temporary folder is on this computer's drive: a local destination works like a drive
        self.assertEqual(L.place_kind(self.base), L.LOCAL)
        res = L.run_on_drives([{'name': 'Dossier local', 'folder': self.base, 'keep': 0}], L.CONFIG,
                              lambda tmp, d: self.filler()(tmp), lambda t, i: None, contents=BOTH, now=NOW)
        self.assertEqual(res[0]['status'], 'ok', res[0]['detail'])
        self.assertEqual(self.listing(), ['2026-12-10_174747'])


class TestFindBackups(Base):
    def make(self):
        '''Backups of every kind, new and version 1.x formats, in self.base.'''
        cfg = os.path.join(self.base, 'calibre_config')
        write(os.path.join(cfg, 'reglages+base', '2026-12-10_174747', 'reglages', 'gui.json'))
        write(os.path.join(cfg, 'reglages+base', '2026-12-10_174747', 'base', 'metadata.db'))
        write(os.path.join(cfg, 'reglages+base', '2026-12-10_174747', L.DESCRIPTION),
              json.dumps({'library_path': 'C:\\Bib'}).encode())
        write(os.path.join(cfg, 'base', '2026-12-11_080000', 'base', 'metadata.db'))
        write(os.path.join(cfg, 'reglages', '2026-12-09_100000', 'reglages', 'gui.json'))
        os.makedirs(os.path.join(cfg, 'reglages', '.en_cours_2026-12-12_000000', 'reglages'))  # unfinished: ignored
        os.makedirs(os.path.join(cfg, 'base', '2026-12-08_000000'))                           # empty: ignored
        write(os.path.join(self.base, 'calibre_complete', '2026-12-01_200000', 'calibre-data', 'part-0001.calibre-data'))
        write(os.path.join(self.base, L.LEGACY_CONFIG_SUBDIR, 'backup_11_2026', 'gui.json'))
        write(os.path.join(self.base, L.LEGACY_CONFIG_SUBDIR, 'backup_12_2026', 'gui.json'))
        write(os.path.join(self.base, L.LEGACY_CONFIG_SUBDIR, 'backup_12_2026', 'library_database', 'metadata.db'))
        write(os.path.join(self.base, L.LEGACY_EXPORT_SUBDIR, 'backup_10_2026', 'part-0001.calibre-data'))
        write(os.path.join(self.base, L.LEGACY_CONFIG_SUBDIR, 'backup_09_2026', 'gui.json'))      # 1.2: exact time
        write(os.path.join(self.base, L.LEGACY_CONFIG_SUBDIR, 'backup_09_2026', 'library_database', 'metadata.db'))
        write(os.path.join(self.base, L.LEGACY_CONFIG_SUBDIR, 'backup_09_2026', 'library_database', 'library.json'),
              json.dumps({'library_path': 'C:\\Bib', 'saved_at': '2026-09-15T21:05:00'}).encode())

    def test_everything_from_base_folder(self):
        self.make()
        found = L.find_backups(self.base)
        self.assertEqual([e['label'] for e in found], [
            '11/12/2026 à 08:00 : base',
            '10/12/2026 à 17:47 : réglages + base',
            '09/12/2026 à 10:00 : réglages',
            '01/12/2026 à 20:00 : sauvegarde complète',
            'décembre 2026 : réglages + base (ancien format)',   # 1.x: dated the first of the month
            'novembre 2026 : réglages (ancien format)',
            'octobre 2026 : sauvegarde complète (ancien format)',
            '15/09/2026 à 21:05 : réglages + base (ancien format)'])
        self.assertEqual(found[-1]['library_path'], 'C:\\Bib')
        both = found[1]
        self.assertEqual(both['library_path'], 'C:\\Bib')
        self.assertTrue(both['settings_dir'].endswith(os.path.join('2026-12-10_174747', 'reglages')))
        self.assertTrue(both['db_path'].endswith(os.path.join('2026-12-10_174747', 'base', 'metadata.db')))
        complete = found[3]
        self.assertTrue(complete['calibre_data'].endswith(os.path.join('2026-12-01_200000', 'calibre-data')))
        legacy = found[4]
        self.assertEqual(legacy['settings_dir'], os.path.join(self.base, L.LEGACY_CONFIG_SUBDIR, 'backup_12_2026'))

    def test_from_any_level(self):
        self.make()
        cfg = os.path.join(self.base, 'calibre_config')
        self.assertEqual(len(L.find_backups(cfg)), 3)
        self.assertEqual(len(L.find_backups(os.path.join(cfg, 'base'))), 1)
        one = os.path.join(cfg, 'reglages+base', '2026-12-10_174747')
        self.assertEqual([e['path'] for e in L.find_backups(one)], [one])
        self.assertEqual(len(L.find_backups(os.path.join(self.base, 'calibre_complete'))), 1)
        self.assertEqual(len(L.find_backups(os.path.join(self.base, L.LEGACY_CONFIG_SUBDIR))), 3)
        self.assertEqual(L.find_backups(self.tmp), [])
        self.assertEqual(L.find_backups(os.path.join(self.tmp, 'absent')), [])

    def test_available_by_need(self):
        self.make()
        places = [{'name': 'Dossier local', 'folder': self.base},
                  {'name': 'Dossier choisi', 'folder': self.base + os.sep},          # same folder: counted once
                  {'name': 'K: Backup', 'folder': absent_drive() + '\\Kindle'}]
        db = L.available_backups(places, 'database')
        self.assertEqual([e['label'] for e in db], ['11/12/2026 à 08:00 : base', '10/12/2026 à 17:47 : réglages + base',
                                                     'décembre 2026 : réglages + base (ancien format)',
                                                     '15/09/2026 à 21:05 : réglages + base (ancien format)'])
        self.assertEqual({e['destination'] for e in db}, {'Dossier local'})
        self.assertEqual(len(L.available_backups(places, 'settings')), 5)
        self.assertEqual(len(L.available_backups(places, 'complete')), 2)


class DbBase(Base):
    '''Tools for configuration backups with a small library database.'''

    def source(self):
        src = os.path.join(self.tmp, 'calibre')
        write(os.path.join(src, 'gui.json'), b'{}' * 10)
        write(os.path.join(src, 'plugins', 'Count Pages.zip'), b'z' * 1000)
        write(os.path.join(src, 'plugins', 'caches', 'garde.txt'), b'ok')   # not at top level: kept
        write(os.path.join(src, 'caches', 'gros.bin'), b'c' * 5000)
        write(os.path.join(src, 'Caches2', 'a.txt'), b'a')
        os.makedirs(os.path.join(src, 'vide'))
        return src

    def make_db(self):
        self.library = os.path.join(self.tmp, 'bibliotheque')
        os.makedirs(self.library)
        self.db_path = os.path.join(self.library, 'metadata.db')
        con = sqlite3.connect(self.db_path)
        con.execute('CREATE TABLE tags (id INTEGER PRIMARY KEY, name TEXT)')
        con.executemany('INSERT INTO tags (name) VALUES (?)', [(f'tag {i}',) for i in range(500)])
        con.commit()
        con.close()

    def sqlite_backup(self, dest):
        src, out = sqlite3.connect(self.db_path), sqlite3.connect(dest)
        try:
            src.backup(out)
        finally:
            src.close(), out.close()

    def tags(self, path):
        con = sqlite3.connect(path)
        try:
            return con.execute('SELECT count(*) FROM tags').fetchone()[0]
        finally:
            con.close()

    def run_config(self, contents, src=None, **kw):
        src = src or self.source()

        def fill(tmp, d):
            info = {}
            if L.SETTINGS in contents:
                info['settings'] = L.copy_config(src, os.path.join(tmp, L.SETTINGS_DIR))
            if L.DATABASE in contents:
                info['database'] = L.copy_library_db(os.path.join(tmp, L.DATABASE_DIR), self.sqlite_backup)
            return info
        kw.setdefault('now', NOW)
        return L.run_on_drives([{'name': 'Dossier local', 'folder': self.base, 'keep': 0}], L.CONFIG,
                               fill, L.verify_config_backup, contents=contents,
                               description={'library_path': getattr(self, 'library', '')}, **kw)



class TestConfigBackup(DbBase):
    '''Configuration backups as the plugin makes them: settings copy, database copy, or both.'''

    def test_copy_without_caches_and_verify(self):
        src, dest = self.source(), os.path.join(self.tmp, 'dest')
        info = L.copy_config(src, dest)
        self.assertEqual(sorted(os.listdir(dest)), ['Caches2', 'gui.json', 'plugins', 'vide'])
        self.assertEqual(L.verify_copy(dest, info), {'file_count': 4, 'bytes': 20 + 1000 + 2 + 1})

    def test_verification_detects_problems(self):
        src, dest = self.source(), os.path.join(self.tmp, 'dest')
        info = L.copy_config(src, dest)
        write(os.path.join(dest, 'gui.json'), b'{}')
        with self.assertRaises(L.BackupError):
            L.verify_copy(dest, info)
        os.remove(os.path.join(dest, 'gui.json'))
        with self.assertRaises(L.BackupError):
            L.verify_copy(dest, info)

    def test_cancel(self):
        src, dest = self.source(), os.path.join(self.tmp, 'dest')
        abort = threading.Event()
        abort.set()
        with self.assertRaises(L.Cancelled):
            L.copy_config(src, dest, abort=abort)

    def test_settings_and_database(self):
        self.make_db()
        res = self.run_config(BOTH)
        self.assertEqual(res[0]['status'], 'ok', res[0]['detail'])
        self.assertEqual(res[0]['file_count'], 5)
        folder = res[0]['folder']
        self.assertEqual(folder, os.path.join(self.base, 'calibre_config', 'reglages+base', '2026-12-10_174747'))
        self.assertEqual(sorted(os.listdir(folder)), ['base', 'reglages', L.DESCRIPTION])
        self.assertEqual(self.tags(os.path.join(folder, 'base', 'metadata.db')), 500)
        e = L.find_backups(folder)[0]
        self.assertEqual(e['library_path'], self.library)
        # the database never goes back with the settings
        plan = L.restore_plan(e['settings_dir'], [c for c, _ in L.CATEGORIES])
        self.assertEqual(sorted(x.replace('\\', '/') for v in plan.values() for x in v),
                         ['Caches2/a.txt', 'gui.json', 'plugins/Count Pages.zip', 'plugins/caches/garde.txt'])

    def test_database_only(self):
        self.make_db()
        res = self.run_config(['base'])
        self.assertEqual(res[0]['status'], 'ok', res[0]['detail'])
        folder = res[0]['folder']
        self.assertEqual(folder, os.path.join(self.base, 'calibre_config', 'base', '2026-12-10_174747'))
        self.assertEqual(sorted(os.listdir(folder)), ['base', L.DESCRIPTION])
        with open(os.path.join(folder, L.DESCRIPTION), encoding='utf-8') as f:
            self.assertEqual(json.load(f)['contents'], ['base'])

    def test_settings_only(self):
        res = self.run_config(['reglages'])
        self.assertEqual(res[0]['status'], 'ok', res[0]['detail'])
        self.assertEqual(sorted(os.listdir(res[0]['folder'])), ['reglages', L.DESCRIPTION])

    def test_damaged_database_copy_refused(self):
        self.make_db()

        def broken(path):
            with open(self.db_path, 'rb') as f:
                raw = f.read()
            with open(path, 'wb') as f:
                f.write(raw[:len(raw) // 2])   # half a database
        with self.assertRaises(L.BackupError):
            L.copy_library_db(os.path.join(self.tmp, 'dest'), broken)
        write(os.path.join(self.tmp, 'pas_une_base.db'), b'ceci n\'est pas une base SQLite' * 200)
        with self.assertRaises(L.BackupError):
            L.check_database(os.path.join(self.tmp, 'pas_une_base.db'))

    def test_with_calibre_backup_database(self):
        try:
            from calibre.library import db as open_library
        except ImportError:
            self.skipTest('Calibre absent : lancer avec calibre-debug -e')
        # Calibre wants a library path under 89 characters: Calibre's own temporary folder is too deep
        library = tempfile.mkdtemp(prefix='sv_', dir=os.environ.get('TEMP') or None)
        self.addCleanup(shutil.rmtree, library, True)
        cache = open_library(library).new_api
        dest = os.path.join(self.tmp, 'dest')

        def backup(path):
            with cache.write_lock:
                cache.backend.backup_database(path)
        try:
            r = L.copy_library_db(dest, backup)
        finally:
            cache.close()
        self.assertGreater(r['bytes'], 0)
        self.assertEqual(os.listdir(dest), ['metadata.db'])


class TestRestoreDatabase(DbBase):
    def saved_copy(self):
        '''A backup holding the 500-tag database; then the live library gets 10 more tags.'''
        self.make_db()
        res = self.run_config(['base'])
        con = sqlite3.connect(self.db_path)
        con.executemany('INSERT INTO tags (name) VALUES (?)', [(f'nouveau {i}',) for i in range(10)])
        con.commit()
        con.close()
        self.safety = os.path.join(self.tmp, 'calibre_avant_restauration_x')
        return L.find_backups(res[0]['folder'])[0]['db_path']

    def test_restore_library_db(self):
        source = self.saved_copy()
        write(self.db_path + '-journal', b'vieux journal')
        lines = []
        L.restore_library_db(source, self.library, self.safety, lines.append)
        keep = os.path.join(self.safety, L.DATABASE_DIR)
        # the journal goes with the database it belongs to (checked first: opening it with SQLite consumes it)
        self.assertFalse(os.path.exists(self.db_path + '-journal'))
        self.assertTrue(os.path.exists(os.path.join(keep, 'metadata.db-journal')))
        self.assertFalse(os.path.exists(self.db_path + '.restauration'))
        self.assertEqual(self.tags(self.db_path), 500)                      # back to the backup
        os.remove(os.path.join(keep, 'metadata.db-journal'))                # (fake journal: not a real one)
        self.assertEqual(self.tags(os.path.join(keep, 'metadata.db')), 510)  # the current one is kept

    def test_restore_after_config_in_same_safety_dir(self):
        source = self.saved_copy()
        os.makedirs(self.safety)                 # already created by restore_config
        write(os.path.join(self.safety, 'gui.json'), b'{}')
        L.restore_library_db(source, self.library, self.safety)
        self.assertEqual(self.tags(self.db_path), 500)
        self.assertTrue(os.path.exists(os.path.join(self.safety, 'gui.json')))

    def test_damaged_backup_changes_nothing(self):
        source = self.saved_copy()
        with open(source, 'r+b') as f:
            f.truncate(os.path.getsize(source) // 2)
        with self.assertRaises(L.BackupError):
            L.restore_library_db(source, self.library, self.safety)
        self.assertEqual(self.tags(self.db_path), 510)
        self.assertFalse(os.path.exists(self.safety))

    def test_failure_midway_puts_current_back(self):
        source = self.saved_copy()
        real_replace = os.replace

        def broken(src, dst):
            raise PermissionError(13, 'fichier verrouillé')
        L.os.replace = broken
        try:
            with self.assertRaises(L.BackupError) as cm:
                L.restore_library_db(source, self.library, self.safety)
        finally:
            L.os.replace = real_replace
        self.assertIn('remise comme avant', str(cm.exception))
        self.assertEqual(self.tags(self.db_path), 510)
        self.assertFalse(os.path.exists(self.db_path + '.restauration'))

    def test_missing_library_folder(self):
        source = self.saved_copy()
        with self.assertRaises(L.BackupError):
            L.restore_library_db(source, os.path.join(self.tmp, 'absente'), self.safety)


class TestVerifyExport(Base):
    '''Builds real exports with Calibre's Exporter class (small parts).'''

    def export(self, part_size=4096):
        try:
            from calibre.utils.exim import Exporter
        except ImportError:
            self.skipTest('Calibre absent : lancer avec calibre-debug -e')
        import io
        d = os.path.join(self.tmp, 'export')
        os.makedirs(d)
        e = Exporter(d, part_size=part_size)
        for i in range(12):
            e.add_file(io.BytesIO(bytes([65 + i]) * (1500 + 100 * i)), f'fichier{i}')
        e.add_file(io.BytesIO(b''), 'vide')
        e.metadata['libraries'] = {os.path.normcase(os.path.abspath('C:/biblio')): 1}
        e.metadata['config_dir'] = [['x', 'gui.json']]
        e.commit()
        return d

    def test_valid_export(self):
        d = self.export()
        v = L.verify_export(d, deep=True, expected_libraries=['C:/biblio'])
        self.assertGreater(v['file_count'], 3)
        self.assertEqual(v['index_file_count'], 13)
        self.assertEqual(v['bytes'], sum(os.path.getsize(os.path.join(d, f)) for f in os.listdir(d)))
        # Calibre's importer accepts this export too
        from calibre.utils.exim import Importer
        self.assertEqual(len(Importer(d).file_metadata), 13)

    def test_single_data_part(self):
        L.verify_export(self.export(part_size=1 << 30), deep=True)

    def test_missing_part(self):
        d = self.export()
        os.remove(os.path.join(d, 'part-0002.calibre-data'))
        with self.assertRaises(L.BackupError):
            L.verify_export(d)

    def test_missing_last_part(self):
        d = self.export()
        os.remove(os.path.join(d, sorted(os.listdir(d))[-1]))
        with self.assertRaises(L.BackupError):
            L.verify_export(d)

    def test_interrupted_export_without_index(self):
        d = self.export()
        last = os.path.join(d, sorted(os.listdir(d))[-1])
        with open(last, 'r+b') as f:
            f.truncate(os.path.getsize(last) - 40)
        with self.assertRaises(L.BackupError):
            L.verify_export(d)

    def test_truncated_part(self):
        d = self.export()
        p = os.path.join(d, 'part-0003.calibre-data')
        with open(p, 'rb') as f:
            raw = f.read()
        with open(p, 'wb') as f:
            f.write(raw[:1000] + raw[-L.TRAILER_SIZE:])   # data lost, part trailer intact
        with self.assertRaises(L.BackupError):
            L.verify_export(d)

    def test_foreign_file(self):
        d = self.export()
        write(os.path.join(d, 'part-0001 (1).calibre-data'))
        with self.assertRaises(L.BackupError):
            L.verify_export(d)

    def test_wrong_libraries(self):
        with self.assertRaises(L.BackupError):
            L.verify_export(self.export(), expected_libraries=['C:/autre'])

    def test_damaged_byte_seen_by_deep_check(self):
        d = self.export()
        p = os.path.join(d, 'part-0002.calibre-data')
        with open(p, 'r+b') as f:
            f.seek(100)
            f.write(b'\x00')
        L.verify_export(d)                  # the quick check does not read everything
        with self.assertRaises(L.BackupError):
            L.verify_export(d, deep=True)   # the deep check catches it


class TestRestore(Base):
    def prepare(self):
        import json
        self.cfg = os.path.join(self.tmp, 'calibre')               # "current" configuration
        self.backup = os.path.join(self.root, '2026-11-01_120000', 'reglages')   # settings to restore
        zips = os.path.join(self.cfg, 'plugins')
        current = {'plugins': {'Sauvegarder': os.path.join(zips, 'Sauvegarder.zip'),
                               'Count Pages': os.path.join(zips, 'Count Pages.zip')},
                   'disabled_plugins': {'__class__': 'set', '__value__': []}}
        write(os.path.join(self.cfg, 'customize.py.json'), json.dumps(current).encode())
        write(os.path.join(self.cfg, 'gui.json'), b'{"actuel": 1}')
        write(os.path.join(self.cfg, 'global.py.json'), b'{"library_path": "ICI"}')
        write(os.path.join(zips, 'Sauvegarder.zip'), b'module actuel')
        write(os.path.join(zips, 'Sauvegarder.json'), b'reglages actuels')
        write(os.path.join(zips, 'Count Pages.zip'), b'CP actuel')
        write(os.path.join(self.cfg, 'caches', 'c.bin'), b'cache')
        old = {'plugins': {'Count Pages': 'D:\\AutrePC\\calibre\\plugins\\Count Pages.zip',
                           'FanFicFare': 'D:\\AutrePC\\calibre\\plugins\\FanFicFare.zip'},
               'disabled_plugins': {'__class__': 'set', '__value__': ['Sauvegarder']}}
        write(os.path.join(self.backup, 'customize.py.json'), json.dumps(old).encode())
        write(os.path.join(self.backup, 'gui.json'), b'{"ancien": 1, "barres": []}')
        write(os.path.join(self.backup, 'global.py.json'), b'{"library_path": "AILLEURS"}')
        write(os.path.join(self.backup, 'tweaks.json'), b'{}')
        write(os.path.join(self.backup, 'tb_icons', 'pov.png'), b'png')
        write(os.path.join(self.backup, 'plugins', 'Sauvegarder.zip'), b'vieux module')
        write(os.path.join(self.backup, 'plugins', 'Sauvegarder.json'), b'vieux reglages')
        write(os.path.join(self.backup, 'plugins', 'Count Pages.zip'), b'CP ancien')
        write(os.path.join(self.backup, 'plugins', 'FanFicFare.zip'), b'FFF')
        self.safety = os.path.join(self.tmp, 'calibre_avant_restauration_x')

    def read(self, *rel):
        with open(os.path.join(self.cfg, *rel), 'rb') as f:
            return f.read()

    def test_categories(self):
        for rel, cat in (('plugins\\FanFicFare.zip', 'plugins'), ('customize.py.json', 'plugins'),
                         ('gui.json', 'layout'), ('tb_icons\\pov.png', 'icons'),
                         ('global.py.json', 'global'), ('tweaks.json', 'other'),
                         ('conversion\\page_setup.py', 'other'), ('viewer\\x.json', 'other')):
            self.assertEqual(L.config_category(rel), cat, rel)
        self.assertNotIn('global', L.DEFAULT_CATEGORIES)

    def test_plan_protects_plugin_and_global(self):
        self.prepare()
        plan = L.restore_plan(self.backup, L.DEFAULT_CATEGORIES)
        everything = sorted(x.replace('\\', '/') for v in plan.values() for x in v)
        self.assertEqual(everything, ['customize.py.json', 'gui.json', 'plugins/Count Pages.zip',
                                      'plugins/FanFicFare.zip', 'tb_icons/pov.png', 'tweaks.json'])
        self.assertEqual(L.restore_plan(self.backup, ['global']), {'global': ['global.py.json']})

    def test_restore(self):
        import json
        self.prepare()
        files = [x for v in L.restore_plan(self.backup, L.DEFAULT_CATEGORIES).values() for x in v]
        r = L.restore_config(self.backup, self.cfg, files, self.safety)
        self.assertEqual(r['file_count'], 6)
        self.assertEqual(self.read('gui.json'), b'{"ancien": 1, "barres": []}')
        self.assertEqual(self.read('plugins', 'Count Pages.zip'), b'CP ancien')
        self.assertEqual(self.read('plugins', 'FanFicFare.zip'), b'FFF')
        # never overwritten: the plugin, its settings, global.py.json (not selected)
        self.assertEqual(self.read('plugins', 'Sauvegarder.zip'), b'module actuel')
        self.assertEqual(self.read('plugins', 'Sauvegarder.json'), b'reglages actuels')
        self.assertEqual(self.read('global.py.json'), b'{"library_path": "ICI"}')
        # customize.py.json: the plugin stays registered and enabled, paths point here
        c = json.loads(self.read('customize.py.json'))
        zips = os.path.join(self.cfg, 'plugins')
        self.assertEqual(c['plugins'], {'Sauvegarder': os.path.join(zips, 'Sauvegarder.zip'),
                                        'Count Pages': os.path.join(zips, 'Count Pages.zip'),
                                        'FanFicFare': os.path.join(zips, 'FanFicFare.zip')})
        self.assertEqual(c['disabled_plugins']['__value__'], [])
        # the safety copy holds the previous state, without caches
        with open(os.path.join(self.safety, 'gui.json'), 'rb') as f:
            self.assertEqual(f.read(), b'{"actuel": 1}')
        self.assertFalse(os.path.exists(os.path.join(self.safety, 'caches')))

    def test_missing_file_nothing_changed(self):
        self.prepare()
        with self.assertRaises(L.BackupError):
            L.restore_config(self.backup, self.cfg, ['gui.json', 'absent.json'], self.safety)
        self.assertEqual(self.read('gui.json'), b'{"actuel": 1}')
        self.assertFalse(os.path.exists(self.safety))

    def test_error_midway_puts_everything_back(self):
        self.prepare()
        customize_before = self.read('customize.py.json')
        # unreadable customize.py.json in the backup: the error happens after gui.json and an icon are copied
        write(os.path.join(self.backup, 'customize.py.json'), b'{ pas du json')
        with self.assertRaises(L.BackupError) as cm:
            L.restore_config(self.backup, self.cfg, ['gui.json', 'tb_icons\\pov.png', 'customize.py.json'], self.safety)
        self.assertIn('remise comme avant', str(cm.exception))
        self.assertEqual(self.read('gui.json'), b'{"actuel": 1}')
        self.assertEqual(self.read('customize.py.json'), customize_before)
        self.assertFalse(os.path.exists(os.path.join(self.cfg, 'tb_icons', 'pov.png')))  # did not exist before


# calibre-debug -e runs this file without __name__ necessarily being '__main__'
suite = unittest.TestSuite(
    unittest.defaultTestLoader.loadTestsFromTestCase(c) for c in list(globals().values())
    if isinstance(c, type) and issubclass(c, unittest.TestCase) and c not in (Base, DbBase))
result = unittest.TextTestRunner(verbosity=1).run(suite)
if not result.wasSuccessful():
    raise SystemExit(1)
