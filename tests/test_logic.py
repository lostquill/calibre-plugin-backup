#!/usr/bin/env python
# Tests automatiques de la logique du module « Sauvegarder ».
# À lancer avec le Python de Calibre :
#   "C:\Program Files\Calibre2\calibre-debug.exe" -e tests\test_logic.py
# Tout se passe dans un dossier temporaire : aucun vrai dossier de sauvegarde n'est touché.

import datetime
import os
import shutil
import sys
import tempfile
import threading
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
import logic as L  # noqa: E402

DEC_2026 = datetime.date(2026, 12, 6)


def write(path, content=b'x'):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, 'wb') as f:
        f.write(content)


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix='test_sauvegarder_')
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.base = os.path.join(self.tmp, 'disque', 'Sauvegardes')
        os.makedirs(self.base)
        self.root = os.path.join(self.base, L.CONFIG_SUBDIR)

    def fake(self, *names, root=None):
        for n in names:
            write(os.path.join(root or self.root, n, 'fichier.txt'), n.encode())

    def listing(self, root=None):
        return sorted(os.listdir(root or self.root))

    @staticmethod
    def filler(marker=b'nouveau'):
        def f(tmp):
            write(os.path.join(tmp, 'fichier.txt'), marker)
            return {}
        return f

    def back_up(self, keep=0, fill=None, verify=None, **kw):
        kw.setdefault('date', DEC_2026)
        return L.back_up(self.base, 'config', keep, fill or self.filler(),
                         verify or (lambda tmp, info: None), **kw)


class TestNamesAndSorting(unittest.TestCase):
    def test_name(self):
        self.assertEqual(L.backup_name(datetime.date(2026, 12, 6)), 'backup_12_2026')
        self.assertEqual(L.backup_name(datetime.date(2027, 1, 31)), 'backup_01_2027')
        self.assertRegex(L.backup_name(), r'^backup_\d{2}_\d{4}$')

    def test_strict_pattern(self):
        for good in ('backup_02_2025', 'backup_12_2026'):
            self.assertIsNotNone(L.sort_key(good), good)
        for bad in ('backup_13_2026', 'backup_00_2026', 'backup_1_2026', 'backup_01_26',
                    'backup-06-12', 'backup_01_2026 ', 'Backup_01_2026', 'backup_01_2026.old',
                    'xbackup_01_2026', '.en_cours_backup_01_2026', 'backup_2026_01'):
            self.assertIsNone(L.sort_key(bad), bad)

    def test_sort_year_then_month(self):
        names = ['backup_02_2025', 'backup_11_2025', 'backup_03_2026', 'backup_08_2026']
        self.assertEqual(L.sort_newest_first(names),
                         ['backup_08_2026', 'backup_03_2026', 'backup_11_2025', 'backup_02_2025'])

    def test_sort_across_two_years(self):
        # par ordre alphabétique, backup_12_2025 passerait devant backup_01_2026 : ce serait faux
        names = ['backup_12_2025', 'backup_01_2026', 'backup_11_2025', 'backup_02_2026']
        self.assertEqual(L.sort_newest_first(names),
                         ['backup_02_2026', 'backup_01_2026', 'backup_12_2025', 'backup_11_2025'])

    def test_rotation_keep_two(self):
        names = ['backup_12_2025', 'backup_01_2026', 'backup_11_2025', 'backup_02_2026']
        self.assertEqual(L.to_delete(names, 2, 'backup_02_2026'), ['backup_12_2025', 'backup_11_2025'])

    def test_rotation_keep_all(self):
        names = ['backup_12_2025', 'backup_01_2026', 'backup_11_2025']
        self.assertEqual(L.to_delete(names, 0, 'backup_01_2026'), [])

    def test_rotation_never_deletes_current_month(self):
        # horloge fausse : le « mois courant » est le plus ancien, il reste quand même
        names = ['backup_01_2027', 'backup_02_2027', 'backup_12_2026']
        self.assertEqual(L.to_delete(names, 2, 'backup_12_2026'), [])
        self.assertEqual(L.to_delete(names, 1, 'backup_12_2026'), ['backup_01_2027'])

    def test_rotation_ignores_other_names(self):
        names = ['backup_12_2026', 'backup-06-12', 'photos', 'backup_11_2026', 'backup_10_2026']
        self.assertEqual(L.to_delete(names, 1, 'backup_12_2026'), ['backup_11_2026', 'backup_10_2026'])

    def test_formats(self):
        self.assertEqual(L.format_size(7 * 1024 * 1024), '7,0 Mo')
        self.assertEqual(L.format_duration(75), '1 min 15 s')


class TestBackUp(Base):
    def test_creates_month_folder(self):
        r = self.back_up()
        self.assertEqual(self.listing(), ['backup_12_2026'])
        self.assertFalse(r['replaced'])
        self.assertEqual(r['folder'], os.path.join(self.root, 'backup_12_2026'))

    def test_replaces_current_month(self):
        self.fake('backup_12_2026', 'backup_11_2026')
        write(os.path.join(self.root, 'backup_12_2026', 'vieux_seulement.txt'))
        r = self.back_up()
        self.assertTrue(r['replaced'])
        self.assertEqual(self.listing(), ['backup_11_2026', 'backup_12_2026'])
        self.assertEqual(os.listdir(os.path.join(self.root, 'backup_12_2026')), ['fichier.txt'])
        with open(os.path.join(self.root, 'backup_12_2026', 'fichier.txt'), 'rb') as f:
            self.assertEqual(f.read(), b'nouveau')

    def test_write_failure_deletes_nothing(self):
        self.fake('backup_12_2026', 'backup_11_2026', 'backup_10_2026', 'backup_09_2026')

        def broken(tmp):
            write(os.path.join(tmp, 'moitie.txt'))
            raise OSError(28, 'No space left on device')
        with self.assertRaises(OSError):
            self.back_up(keep=2, fill=broken)
        self.assertEqual(self.listing(), ['backup_09_2026', 'backup_10_2026', 'backup_11_2026', 'backup_12_2026'])
        with open(os.path.join(self.root, 'backup_12_2026', 'fichier.txt'), 'rb') as f:
            self.assertEqual(f.read(), b'backup_12_2026')  # l'ancienne du mois est intacte

    def test_verification_failure_deletes_nothing(self):
        self.fake('backup_12_2026', 'backup_10_2026', 'backup_09_2026')

        def reject(tmp, info):
            raise L.BackupError('mauvaise')
        with self.assertRaises(L.BackupError):
            self.back_up(keep=1, verify=reject)
        self.assertEqual(self.listing(), ['backup_09_2026', 'backup_10_2026', 'backup_12_2026'])

    def test_cancel_deletes_nothing(self):
        self.fake('backup_12_2026', 'backup_10_2026')

        def cancel(tmp):
            raise L.Cancelled()
        with self.assertRaises(L.Cancelled):
            self.back_up(keep=1, fill=cancel)
        self.assertEqual(self.listing(), ['backup_10_2026', 'backup_12_2026'])

    def test_rotation_after_success(self):
        self.fake('backup_12_2025', 'backup_01_2026', 'backup_11_2025', 'backup_08_2026')
        os.makedirs(os.path.join(self.root, 'backup-06-12'))
        os.makedirs(os.path.join(self.root, 'autre dossier'))
        write(os.path.join(self.root, 'backup_01_2020'))  # un FICHIER, pas un dossier : ignoré
        r = self.back_up(keep=2)
        self.assertEqual(r['deleted'], ['backup_01_2026', 'backup_12_2025', 'backup_11_2025'])
        self.assertEqual(self.listing(),
                         ['autre dossier', 'backup-06-12', 'backup_01_2020', 'backup_08_2026', 'backup_12_2026'])

    def test_keep_all(self):
        self.fake('backup_12_2025', 'backup_01_2026', 'backup_11_2025')
        r = self.back_up(keep=0)
        self.assertEqual(r['deleted'], [])
        self.assertEqual(len(self.listing()), 4)

    def test_drive_not_mounted(self):
        with self.assertRaises(L.NotMounted):
            L.back_up(os.path.join(self.tmp, 'absent'), 'config', 0, self.filler(), lambda t, i: None)
        self.assertFalse(os.path.exists(os.path.join(self.tmp, 'absent')))  # rien n'est créé

    def test_dry_run_writes_nothing(self):
        self.fake('backup_12_2026', 'backup_11_2026', 'backup_10_2026')
        lines = []

        def forbidden(*a):
            raise AssertionError('la simulation ne doit rien écrire')
        r = self.back_up(keep=2, fill=forbidden, verify=forbidden, dry_run=True, log=lines.append)
        self.assertEqual(r['deleted'], ['backup_10_2026'])
        self.assertTrue(r['replaced'])
        self.assertEqual(self.listing(), ['backup_10_2026', 'backup_11_2026', 'backup_12_2026'])
        self.assertTrue(any('supprimerait' in x and 'backup_10_2026' in x for x in lines))

    def test_dry_run_without_folder_creates_nothing(self):
        self.back_up(dry_run=True)
        self.assertFalse(os.path.exists(self.root))

    def test_not_enough_space(self):
        self.fake('backup_11_2026')
        with self.assertRaises(L.BackupError) as cm:
            self.back_up(keep=1, needed_bytes=10 ** 18)
        self.assertIn('Pas assez de place', str(cm.exception))
        self.assertEqual(self.listing(), ['backup_11_2026'])

    def test_repair_old_without_final(self):
        # plantage entre les deux renommages : l'ancienne du mois est remise en place
        self.fake('.ancienne_backup_11_2026', '.en_cours_backup_11_2026')
        L.repair(self.root)
        self.assertEqual(self.listing(), ['backup_11_2026'])
        with open(os.path.join(self.root, 'backup_11_2026', 'fichier.txt'), 'rb') as f:
            self.assertEqual(f.read(), b'.ancienne_backup_11_2026')

    def test_repair_old_with_final(self):
        self.fake('.ancienne_backup_11_2026', 'backup_11_2026', '.en_cours_backup_12_2026', '.autre')
        L.repair(self.root)
        self.assertEqual(self.listing(), ['.autre', 'backup_11_2026'])

    def test_guard_rejects_other_folders(self):
        elsewhere = os.path.join(self.tmp, 'ailleurs')
        self.fake('backup_11_2026', root=elsewhere)
        with self.assertRaises(L.BackupError):
            L.delete_backup(elsewhere, 'backup_11_2026')  # pas un dossier de sauvegarde du module
        self.fake('photos')
        for name in ('photos', '..', 'backup_11_2026\\..', '.en_cours_photos'):
            with self.assertRaises(L.BackupError):
                L.delete_backup(self.root, name)
        self.assertTrue(os.path.isdir(os.path.join(elsewhere, 'backup_11_2026')))
        self.assertTrue(os.path.isdir(os.path.join(self.root, 'photos')))


class TestSeveralDrives(Base):
    def drives(self):
        self.base2 = os.path.join(self.tmp, 'disque2', 'Sauvegardes')
        os.makedirs(self.base2)
        return [{'name': 'Data', 'folder': self.base, 'keep': 0},
                {'name': 'Backup', 'folder': self.base2, 'keep': 2}]

    def run_drives(self, drives, fill=None, **kw):
        kw.setdefault('date', DEC_2026)
        return L.run_on_drives(drives, 'config', fill or (lambda tmp, d: self.filler()(tmp)),
                               lambda tmp, info: None, **kw)

    def test_two_drives_rotation_only_on_backup(self):
        d = self.drives()
        r2 = os.path.join(self.base2, L.CONFIG_SUBDIR)
        self.fake('backup_10_2026', 'backup_09_2026', 'backup_08_2026')
        self.fake('backup_10_2026', 'backup_09_2026', 'backup_08_2026', root=r2)
        res = self.run_drives(d)
        self.assertEqual([r['status'] for r in res], ['ok', 'ok'])
        self.assertEqual(len(self.listing()), 4)                       # Data garde tout
        self.assertEqual(self.listing(r2), ['backup_10_2026', 'backup_12_2026'])
        self.assertEqual(res[1]['deleted'], ['backup_09_2026', 'backup_08_2026'])
        level, title, lines = L.summary_text(res, 'config')
        self.assertEqual(level, 'ok')
        self.assertIn('Backup : supprimée : backup_09_2026', lines)

    def test_one_drive_not_mounted_other_continues(self):
        d = self.drives()
        d[1]['folder'] = os.path.join(self.tmp, 'K', 'Sauvegardes')
        res = self.run_drives(d)
        self.assertEqual([r['status'] for r in res], ['ok', 'not_mounted'])
        level, title, lines = L.summary_text(res, 'config')
        self.assertEqual(level, 'warning')
        self.assertTrue(any(x.startswith('Backup : non monté') for x in lines))

    def test_error_on_one_drive_other_continues(self):
        d = self.drives()
        self.fake('backup_11_2026', 'backup_10_2026')

        def fill(tmp, drive):
            if drive['name'] == 'Data':
                raise OSError(28, 'No space left on device')
            return self.filler()(tmp)
        res = self.run_drives(d, fill)
        self.assertEqual([r['status'] for r in res], ['error', 'ok'])
        self.assertIn('Disque plein', res[0]['message'])
        self.assertEqual(self.listing(), ['backup_10_2026', 'backup_11_2026'])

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
        self.assertEqual(self.listing(os.path.join(self.base2)), [])
        level, title, lines = L.summary_text(res, 'config')
        self.assertEqual(level, 'warning')
        self.assertIn('annulé', title)

    def test_dry_run(self):
        res = self.run_drives(self.drives(), dry_run=True)
        self.assertEqual([r['status'] for r in res], ['dry_run', 'dry_run'])
        self.assertIn('SIMULATION', L.summary_text(res, 'config', dry_run=True)[1])
        self.assertEqual(self.listing(self.base), [])


class TestCopyConfig(Base):
    def source(self):
        src = os.path.join(self.tmp, 'calibre')
        write(os.path.join(src, 'gui.json'), b'{}' * 10)
        write(os.path.join(src, 'plugins', 'Count Pages.zip'), b'z' * 1000)
        write(os.path.join(src, 'plugins', 'caches', 'garde.txt'), b'ok')   # pas au premier niveau : gardé
        write(os.path.join(src, 'caches', 'gros.bin'), b'c' * 5000)
        write(os.path.join(src, 'Caches2', 'a.txt'), b'a')
        os.makedirs(os.path.join(src, 'vide'))
        return src

    def test_copy_without_caches_and_verify(self):
        src, dest = self.source(), os.path.join(self.tmp, 'dest')
        os.makedirs(dest)
        info = L.copy_config(src, dest)
        self.assertEqual(sorted(os.listdir(dest)), ['Caches2', 'gui.json', 'plugins', 'vide'])
        v = L.verify_copy(dest, info)
        self.assertEqual(v, {'file_count': 4, 'bytes': 20 + 1000 + 2 + 1})

    def test_verification_detects_problems(self):
        src, dest = self.source(), os.path.join(self.tmp, 'dest')
        os.makedirs(dest)
        info = L.copy_config(src, dest)
        write(os.path.join(dest, 'gui.json'), b'{}')
        with self.assertRaises(L.BackupError):
            L.verify_copy(dest, info)
        os.remove(os.path.join(dest, 'gui.json'))
        with self.assertRaises(L.BackupError):
            L.verify_copy(dest, info)

    def test_cancel(self):
        src, dest = self.source(), os.path.join(self.tmp, 'dest')
        os.makedirs(dest)
        abort = threading.Event()
        abort.set()
        with self.assertRaises(L.Cancelled):
            L.copy_config(src, dest, abort=abort)

    def test_end_to_end(self):
        src = self.source()
        self.fake('backup_12_2026')
        res = L.run_on_drives(
            [{'name': 'Data', 'folder': self.base, 'keep': 0}], 'config',
            lambda tmp, d: L.copy_config(src, tmp), L.verify_copy, date=DEC_2026)
        self.assertEqual(res[0]['status'], 'ok', res[0]['detail'])
        self.assertEqual(res[0]['file_count'], 4)
        self.assertTrue(res[0]['replaced'])
        self.assertEqual(sorted(os.listdir(os.path.join(self.root, 'backup_12_2026'))),
                         ['Caches2', 'gui.json', 'plugins', 'vide'])


class TestVerifyExport(Base):
    '''Fabrique de vrais exports avec la classe Exporter de Calibre (petites parties).'''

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
        # l'importeur de Calibre accepte aussi cet export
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
            f.write(raw[:1000] + raw[-L.TRAILER_SIZE:])   # données perdues, fin de partie intacte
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
        L.verify_export(d)                  # la vérification rapide ne lit pas tout
        with self.assertRaises(L.BackupError):
            L.verify_export(d, deep=True)   # la relecture complète le voit


class TestRestore(Base):
    def prepare(self):
        import json
        self.cfg = os.path.join(self.tmp, 'calibre')               # configuration « actuelle »
        self.backup = os.path.join(self.root, 'backup_11_2026')    # sauvegarde à restaurer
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

    def test_available_backups(self):
        self.prepare()
        self.fake('backup_12_2025', 'backup_01_2026')
        available = L.available_config_backups([{'name': 'Data', 'folder': self.base},
                                                {'name': 'Backup', 'folder': os.path.join(self.tmp, 'absent')}])
        self.assertEqual([(a, b) for a, b, c in available],
                         [('Data', 'backup_11_2026'), ('Data', 'backup_01_2026'), ('Data', 'backup_12_2025')])

    def test_restore(self):
        import json
        self.prepare()
        files = [x for v in L.restore_plan(self.backup, L.DEFAULT_CATEGORIES).values() for x in v]
        r = L.restore_config(self.backup, self.cfg, files, self.safety)
        self.assertEqual(r['file_count'], 6)
        self.assertEqual(self.read('gui.json'), b'{"ancien": 1, "barres": []}')
        self.assertEqual(self.read('plugins', 'Count Pages.zip'), b'CP ancien')
        self.assertEqual(self.read('plugins', 'FanFicFare.zip'), b'FFF')
        # jamais remplacés : le module, ses réglages, global.py.json (non coché)
        self.assertEqual(self.read('plugins', 'Sauvegarder.zip'), b'module actuel')
        self.assertEqual(self.read('plugins', 'Sauvegarder.json'), b'reglages actuels')
        self.assertEqual(self.read('global.py.json'), b'{"library_path": "ICI"}')
        # customize.py.json : le module reste inscrit et activé, les chemins pointent ici
        c = json.loads(self.read('customize.py.json'))
        zips = os.path.join(self.cfg, 'plugins')
        self.assertEqual(c['plugins'], {'Sauvegarder': os.path.join(zips, 'Sauvegarder.zip'),
                                        'Count Pages': os.path.join(zips, 'Count Pages.zip'),
                                        'FanFicFare': os.path.join(zips, 'FanFicFare.zip')})
        self.assertEqual(c['disabled_plugins']['__value__'], [])
        # la copie de sécurité contient l'état d'avant, sans caches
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
        # customize.py.json illisible dans la sauvegarde : l'erreur arrive après la copie de gui.json et d'une icône
        write(os.path.join(self.backup, 'customize.py.json'), b'{ pas du json')
        with self.assertRaises(L.BackupError) as cm:
            L.restore_config(self.backup, self.cfg, ['gui.json', 'tb_icons\\pov.png', 'customize.py.json'], self.safety)
        self.assertIn('remise comme avant', str(cm.exception))
        self.assertEqual(self.read('gui.json'), b'{"actuel": 1}')
        self.assertEqual(self.read('customize.py.json'), customize_before)
        self.assertFalse(os.path.exists(os.path.join(self.cfg, 'tb_icons', 'pov.png')))  # n'existait pas avant


# calibre-debug -e exécute ce fichier sans que __name__ vaille forcément '__main__'
suite = unittest.TestSuite(
    unittest.defaultTestLoader.loadTestsFromTestCase(c) for c in list(globals().values())
    if isinstance(c, type) and issubclass(c, unittest.TestCase) and c is not Base)
result = unittest.TextTestRunner(verbosity=1).run(suite)
if not result.wasSuccessful():
    raise SystemExit(1)
