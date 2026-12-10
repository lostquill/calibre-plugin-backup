#!/usr/bin/env python
# Tests of the settings logic of the « Sauvegarder » plugin (main destination with two
# remembered folders). Run with Calibre's Python (needs Calibre and Qt to import config.py):
#   "C:\Program Files\Calibre2\calibre-debug.exe" -e tests\test_config.py
# The real settings file is never read or written: prefs is replaced by an in-memory copy.

import importlib.util
import os
import sys
import types
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
import logic  # noqa: E402

# config.py imports "calibre_plugins.calibre_backup.logic": provide it without installing the plugin
pkg = types.ModuleType('calibre_plugins.calibre_backup')
pkg.__path__ = [ROOT]
pkg.logic = logic
sys.modules.setdefault('calibre_plugins', types.ModuleType('calibre_plugins'))
sys.modules['calibre_plugins.calibre_backup'] = pkg
sys.modules['calibre_plugins.calibre_backup.logic'] = logic


class FakePrefs(dict):
    def __init__(self, defaults, values):
        dict.__init__(self, values)
        self.defaults = dict(defaults)

    def __getitem__(self, key):
        return dict.__getitem__(self, key) if key in self else self.defaults[key]


import calibre.gui2  # noqa: E402,F401 (imported first: it needs the real JSONConfig)
import calibre.utils.config as calibre_config  # noqa: E402
real_jsonconfig = calibre_config.JSONConfig
calibre_config.JSONConfig = lambda name: FakePrefs({}, {})   # nothing read from %APPDATA%
try:
    spec = importlib.util.spec_from_file_location('calibre_plugins.calibre_backup.config', os.path.join(ROOT, 'config.py'))
    C = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(C)
finally:
    calibre_config.JSONConfig = real_jsonconfig

V110 = {'deep_verification': False,
        'drive1': {'folder': 'H:\\Kindle', 'keep': 0, 'name': 'H: Data'},
        'drive2': {'enabled': True, 'folder': 'K:\\Kindle', 'keep': 2, 'name': 'K: Backup'}}


class TestMainDestination(unittest.TestCase):
    def setUp(self):
        self.old = C.prefs
        C.prefs = FakePrefs(self.old.defaults, {k: dict(v) if isinstance(v, dict) else v for k, v in V110.items()})
        self.addCleanup(setattr, C, 'prefs', self.old)
        os.environ['SystemDrive'] = 'C:'

    def test_settings_from_110(self):
        m = C.main_settings()
        self.assertEqual(m['active'], logic.EXTERNAL)
        self.assertEqual(m['places'][logic.EXTERNAL], {'name': 'H: Data', 'folder': 'H:\\Kindle'})
        self.assertEqual(m['places'][logic.LOCAL], {'name': 'Dossier local', 'folder': ''})
        self.assertEqual([d['folder'] for d in C.configured_drives()], ['H:\\Kindle', 'K:\\Kindle'])
        self.assertEqual(C.prefs['config_keep'], 20)
        self.assertEqual([d['key'] for d in C.configured_drives()], ['main', 'second'])

    def test_restore_places(self):
        m = C.main_settings()
        C.remember_folder(m, 'C:\\Sauvegardes')
        C.save_main_settings(m)
        C.prefs['last_oneoff_folder'] = 'C:\\Ponctuel'
        folders = [p['folder'] for p in C.restore_places()]
        for f in ('C:\\Sauvegardes', 'H:\\Kindle', 'K:\\Kindle', 'C:\\Ponctuel'):
            self.assertIn(f, folders)

    def test_switch_and_back(self):
        m = C.main_settings()
        self.assertEqual(C.remember_folder(m, 'C:\\Users\\moi\\Sauvegardes Calibre'), logic.LOCAL)
        C.save_main_settings(m)
        drives = C.configured_drives()
        self.assertEqual(drives[0], {'key': 'main', 'name': 'Dossier local',
                                     'folder': 'C:\\Users\\moi\\Sauvegardes Calibre', 'keep': 0})
        self.assertEqual(drives[1]['folder'], 'K:\\Kindle')               # the second drive does not switch
        self.assertEqual(C.prefs['drive1']['folder'], 'C:\\Users\\moi\\Sauvegardes Calibre')  # read by 1.1.0
        C.set_active_place(logic.EXTERNAL)                                # H: is still remembered
        self.assertEqual(C.configured_drives()[0]['folder'], 'H:\\Kindle')
        C.set_active_place(logic.LOCAL)
        self.assertEqual(C.configured_drives()[0]['folder'], 'C:\\Users\\moi\\Sauvegardes Calibre')

    def test_new_external_folder_replaces_external_only(self):
        m = C.main_settings()
        C.remember_folder(m, 'C:\\Sauvegardes')
        C.remember_folder(m, 'E:\\Kindle', 'E: Nouveau')
        C.save_main_settings(m)
        m = C.main_settings()
        self.assertEqual(m['active'], logic.EXTERNAL)
        self.assertEqual(m['places'][logic.EXTERNAL], {'name': 'E: Nouveau', 'folder': 'E:\\Kindle'})
        self.assertEqual(m['places'][logic.LOCAL]['folder'], 'C:\\Sauvegardes')

    def test_startup_choice(self):
        m = C.main_settings()
        C.remember_folder(m, os.environ['TEMP'])        # a local folder, now active
        C.save_main_settings(m)
        C.prefs['drive1']['places'][logic.EXTERNAL]['folder'] = os.environ['TEMP']   # "H:" plugged in
        self.assertEqual(C.select_startup_place(), logic.EXTERNAL)
        for letter in 'QRSTUVWXYZ':
            if not os.path.exists(letter + ':\\'):
                break
        m = C.main_settings()
        m['places'][logic.EXTERNAL]['folder'] = letter + ':\\Kindle'                  # "H:" unplugged
        C.save_main_settings(m)
        self.assertEqual(C.select_startup_place(), logic.LOCAL)
        self.assertEqual(C.configured_drives()[0]['folder'], os.environ['TEMP'])

    def test_local_folder_from_110(self):
        C.prefs['drive1'] = {'folder': 'C:\\Sauvegardes', 'keep': 3, 'name': 'Ici'}
        m = C.main_settings()
        self.assertEqual(m['active'], logic.LOCAL)
        self.assertEqual(m['places'][logic.LOCAL], {'name': 'Ici', 'folder': 'C:\\Sauvegardes'})
        self.assertEqual(m['keep'], 3)


suite = unittest.defaultTestLoader.loadTestsFromTestCase(TestMainDestination)
result = unittest.TextTestRunner(verbosity=1).run(suite)
if not result.wasSuccessful():
    raise SystemExit(1)
