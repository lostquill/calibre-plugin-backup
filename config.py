#!/usr/bin/env python
# Settings of the « Sauvegarder » plugin (Preferences → Plugins → Sauvegarder → Customize plugin).

import ctypes
import os

from calibre.gui2 import choose_dir, error_dialog, question_dialog
from calibre.utils.config import JSONConfig
from qt.core import QCheckBox, QFormLayout, QGroupBox, QHBoxLayout, QLabel, QLineEdit, QPushButton, QRadioButton, QSpinBox, QVBoxLayout, QWidget

from calibre_plugins.calibre_backup import logic

# Stored in %APPDATA%\calibre\plugins\Sauvegarder.json
prefs = JSONConfig('plugins/Sauvegarder')
# drive1 is the main destination. It remembers two folders ("places"): the last one on an
# external drive and the last one on this computer's drive; 'active' says which is used.
# 'name' and 'folder' always mirror the active place (read by version 1.1.0 and earlier).
prefs.defaults['drive1'] = {'name': 'Disque externe', 'folder': '', 'keep': 0}
prefs.defaults['drive2'] = {'enabled': False, 'name': 'Second disque', 'folder': '', 'keep': 2}
prefs.defaults['deep_verification'] = False
prefs.defaults['last_oneoff_folder'] = ''
# configuration backups to keep, in each of calibre_config\reglages+base, \base and \reglages
prefs.defaults['config_keep'] = 20
# last choices in the backup window
prefs.defaults['last_contents'] = ['reglages', 'base']
prefs.defaults['last_targets'] = {}

PLACE_TITLES = {logic.EXTERNAL: 'Disque externe', logic.LOCAL: 'Dossier local'}
DEFAULT_PLACE_NAMES = {logic.EXTERNAL: 'Disque externe', logic.LOCAL: 'Dossier local'}
SECOND_DEFAULT_NAME = 'Second disque'
# names that may be replaced by the volume label when a folder is picked
DEFAULT_NAMES = ('Disque 1', 'Disque 2', 'Disque externe', 'Second disque', 'Dossier local')

# Settings keys saved by version 1.1.0 and earlier
_OLD_KEYS = {'nom': 'name', 'dossier': 'folder', 'garder': 'keep', 'actif': 'enabled'}


def _migrate_old_prefs():
    '''One-time migration of settings saved with the old French keys.'''
    for old, new in (('disque1', 'drive1'), ('disque2', 'drive2')):
        if old in prefs:
            if new not in prefs:
                prefs[new] = {_OLD_KEYS.get(k, k): v for k, v in prefs[old].items()}
            del prefs[old]
    if 'verification_approfondie' in prefs:
        if 'deep_verification' not in prefs:
            prefs['deep_verification'] = prefs['verification_approfondie']
        del prefs['verification_approfondie']
    if 'include_library_db' in prefs:   # 1.2 setting: a configuration backup now says what it holds
        del prefs['include_library_db']


_migrate_old_prefs()


def main_settings():
    '''Main destination settings, with both places filled in (from 1.1.0 settings if needed).'''
    d1 = dict(prefs.defaults['drive1'], **prefs['drive1'])
    places = d1.get('places')
    if not isinstance(places, dict):
        folder = d1['folder'].strip()
        kind = logic.place_kind(folder) if folder else logic.EXTERNAL
        places = {kind: {'name': d1['name'].strip() or DEFAULT_PLACE_NAMES[kind], 'folder': folder}}
    places = {k: dict({'name': DEFAULT_PLACE_NAMES[k], 'folder': ''}, **places.get(k, {}))
              for k in (logic.EXTERNAL, logic.LOCAL)}
    active = d1.get('active')
    if active not in places:
        folder = d1['folder'].strip()
        active = logic.place_kind(folder) if folder else logic.EXTERNAL
    return {'keep': int(d1['keep']), 'places': places, 'active': active}


def save_main_settings(m):
    p = m['places'][m['active']]
    prefs['drive1'] = {'name': p['name'], 'folder': p['folder'], 'keep': int(m['keep']),
                       'active': m['active'], 'places': m['places']}


def select_startup_place():
    '''At Calibre startup: H: (the external folder) if its drive is plugged in, otherwise the local folder.'''
    m = main_settings()
    kind = logic.startup_place(m['places'][logic.EXTERNAL]['folder'], m['places'][logic.LOCAL]['folder'])
    if kind and kind != m['active']:
        m['active'] = kind
        save_main_settings(m)
    return m['active']


def set_active_place(kind):
    m = main_settings()
    m['active'] = kind
    save_main_settings(m)


def remember_folder(m, folder, name=None):
    '''Stores folder as the remembered place of its kind (local or external) and makes it active.'''
    folder = os.path.normpath(folder)
    kind = logic.place_kind(folder)
    place = m['places'][kind]
    place['folder'] = folder
    if name:
        place['name'] = name
    m['active'] = kind
    return kind


def configured_drives():
    '''Configured destinations: [{'key', 'name', 'folder', 'keep'}] (one or two).
    The first ('main') is the active place of the main destination; 'keep' is for full backups.'''
    ans = []
    m = main_settings()
    p = m['places'][m['active']]
    if p['folder'].strip():
        ans.append({'key': 'main', 'name': p['name'].strip() or DEFAULT_PLACE_NAMES[m['active']],
                    'folder': p['folder'].strip(), 'keep': m['keep']})
    d2 = dict(prefs.defaults['drive2'], **prefs['drive2'])
    if d2.get('enabled') and d2['folder'].strip():
        ans.append({'key': 'second', 'name': d2['name'].strip() or SECOND_DEFAULT_NAME,
                    'folder': d2['folder'].strip(), 'keep': int(d2['keep'])})
    return ans


def restore_places():
    '''Every folder where backups may be: destinations, both remembered main folders, last chosen folder.'''
    ans = list(configured_drives())
    m = main_settings()
    for kind in (logic.EXTERNAL, logic.LOCAL):
        p = m['places'][kind]
        if p['folder']:
            ans.append({'name': p['name'] or DEFAULT_PLACE_NAMES[kind], 'folder': p['folder']})
    if prefs['last_oneoff_folder']:
        ans.append({'name': 'Dossier choisi', 'folder': prefs['last_oneoff_folder']})
    return ans


def state_text(folder):
    state = logic.folder_state(folder)
    text = logic.STATE_TEXT[state]
    if logic.in_onedrive(folder):
        text += '<br><span style="color:#d32f2f">Attention : dossier dans OneDrive,<br>déconseillé.</span>'
    return text


def volume_label(path):
    '''Windows label of the volume that holds path (e.g. "Sauvegardes"), or ''.'''
    try:
        root = os.path.splitdrive(os.path.abspath(path))[0] + '\\'
        buf = ctypes.create_unicode_buffer(261)
        if ctypes.windll.kernel32.GetVolumeInformationW(root, buf, 261, None, None, None, None, 0):
            return buf.value.strip()
    except Exception:
        pass
    return ''


class DriveBox(QGroupBox):
    '''One destination. The main one (with places) can switch between a local folder and
    a folder on an external drive, both remembered.'''

    def __init__(self, title, values, number, optional=False, places=None, active=None, parent=None):
        QGroupBox.__init__(self, title, parent)
        self.number = number
        self.loading = False
        self.places = places
        self.active = active
        if optional:
            self.setCheckable(True)
            self.setChecked(bool(values.get('enabled')))
        f = QFormLayout(self)

        if places is not None:
            self.radios = {}
            h = QVBoxLayout()
            for kind in (logic.EXTERNAL, logic.LOCAL):
                r = QRadioButton(self)
                r.setChecked(kind == active)
                r.toggled.connect(lambda checked, kind=kind: checked and self.switch_place(kind))
                h.addWidget(r)
                self.radios[kind] = r
            f.addRow('Utiliser :', h)
            auto = QLabel('Au démarrage de Calibre : le disque externe s\'il est branché, sinon le dossier local.', self)
            auto.setWordWrap(True)
            auto.setEnabled(False)
            f.addRow('', auto)
            values = places[active]

        self.name = QLineEdit(values['name'], self)
        self.name.setToolTip('Nom affiché dans le menu et dans les messages.')
        f.addRow('Nom de la destination :', self.name)

        self.folder = QLineEdit(self)
        self.show_folder(values['folder'])
        self.folder.setToolTip('Dossier de base : sur un disque externe (par exemple H:\\Kindle) ou sur le disque\n'
                               'de cet ordinateur (par exemple C:\\Users\\…\\Sauvegardes Calibre).\n'
                               f'Le module y utilise les sous-dossiers {logic.CONFIG_ROOT} et {logic.COMPLETE_ROOT}.')
        b = QPushButton('Parcourir…', self)
        b.clicked.connect(self.choose_folder)
        h = QHBoxLayout()
        h.addWidget(self.folder, 1), h.addWidget(b)
        f.addRow('Dossier de base :', h)
        if places is None:
            hint = QLabel('Un disque externe ou un dossier de cet ordinateur.', self)
            hint.setWordWrap(True)
            hint.setEnabled(False)
            f.addRow('', hint)

        self.keep = QSpinBox(self)
        self.keep.setRange(0, 99)
        self.keep.setSpecialValueText('Tout garder')
        self.keep.setSuffix(' dernière(s)')
        self.keep.setValue(int(values.get('keep', 0)) if places is None else 0)
        self.keep.setToolTip('Nombre de sauvegardes complètes à garder dans cette destination\n'
                             '(plusieurs Go chacune). « Tout garder » : aucune n\'est jamais supprimée.')
        f.addRow('Sauvegardes complètes à garder :', self.keep)

        self.status = QLabel(self)
        f.addRow('État :', self.status)
        self.folder.textChanged.connect(self.update_status)
        self.name.textChanged.connect(self.update_radios)
        self.update_status()

    def show_folder(self, path):
        '''Puts path in the field, showing its start (C:\\Users\\…) rather than its end.'''
        self.folder.setText(path)
        self.folder.setCursorPosition(0)

    # main destination only
    def store_fields(self):
        if self.places is not None and not self.loading:
            self.places[self.active] = {'name': self.name.text().strip(), 'folder': self.folder.text().strip()}

    def switch_place(self, kind):
        if kind == self.active:
            return
        self.store_fields()
        self.active = kind
        p = self.places[kind]
        self.loading = True
        try:
            self.name.setText(p['name'])
            self.show_folder(p['folder'])
        finally:
            self.loading = False
        self.update_status()

    def update_radios(self, *a):
        if self.places is None:
            return
        self.store_fields()
        for kind, r in self.radios.items():
            p = self.places[kind]
            name = p['name'] or DEFAULT_PLACE_NAMES[kind]
            if not p['folder']:
                r.setText(f'{PLACE_TITLES[kind]} (pas encore choisi)')
            elif name == PLACE_TITLES[kind]:
                r.setText(PLACE_TITLES[kind])
            else:
                r.setText(f'{PLACE_TITLES[kind]} : {name}')
            r.setToolTip(p['folder'] or 'Choisissez un dossier avec Parcourir…')

    def update_status(self, *a):
        self.status.setText(state_text(self.folder.text().strip()))
        self.update_radios()

    def choose_folder(self):
        d = choose_dir(self, f'sauvegarder-dossier-disque-{self.number}',
                       'Choisir le dossier de base des sauvegardes (disque externe ou dossier de cet ordinateur)')
        if not d:
            return
        d = os.path.normpath(d)
        if logic.in_onedrive(d) and not question_dialog(
                self, 'Dossier dans OneDrive', '<p>' + logic.ONEDRIVE_WARNING + '</p><p>Utiliser ce dossier quand même ?</p>'):
            return
        kind = logic.place_kind(d)
        if self.places is not None and kind != self.active:
            # the folder goes into the remembered place of its kind, which becomes the one used
            self.radios[kind].setChecked(True)
        self.show_folder(d)
        label = volume_label(d) if kind == logic.EXTERNAL else ''
        if label and self.name.text().strip() in ('',) + DEFAULT_NAMES:
            self.name.setText(label)
        elif not self.name.text().strip():
            self.name.setText(DEFAULT_PLACE_NAMES[kind] if self.places is not None else SECOND_DEFAULT_NAME)

    def values(self):
        return {'name': self.name.text().strip(), 'folder': self.folder.text().strip(), 'keep': self.keep.value()}

    def main_values(self):
        '''{'keep', 'places', 'active'}; a folder typed by hand goes into the place of its kind.'''
        self.store_fields()
        m = {'keep': self.keep.value(), 'places': {k: dict(v) for k, v in self.places.items()}, 'active': self.active}
        typed = m['places'][self.active]
        if typed['folder']:
            kind = logic.place_kind(typed['folder'])
            if kind != self.active:
                # the slot being edited keeps its saved folder; the other slot gets the new one
                # under its own name
                m['places'][self.active] = dict(self.places_before[self.active])
                remember_folder(m, typed['folder'])
        for k, p in m['places'].items():
            p['name'] = p['name'] or DEFAULT_PLACE_NAMES[k]
        return m


class ConfigWidget(QWidget):
    def __init__(self):
        QWidget.__init__(self)
        l = QVBoxLayout(self)
        intro = QLabel(
            'Une destination est un <b>dossier</b> : sur un disque externe ou sur le disque de cet ordinateur.<br>'
            'Chaque sauvegarde a son propre dossier daté (<b>AAAA-MM-JJ_HHMMSS</b>) sous le dossier de base :<br>'
            f'• <b>{logic.CONFIG_ROOT}</b> pour les sauvegardes de la configuration (réglages, base),<br>'
            f'• <b>{logic.COMPLETE_ROOT}</b> pour les sauvegardes complètes.<br>'
            'Aucune sauvegarde n\'en remplace une autre : les plus anciennes sont retirées selon les nombres '
            'ci-dessous. Si le dossier de base manque sur un lecteur présent, le module propose de le créer.')
        intro.setWordWrap(True)
        l.addWidget(intro)
        m = main_settings()
        d2 = dict(prefs.defaults['drive2'], **prefs['drive2'])
        self.drive1 = DriveBox('Destination principale', {}, 1, places={k: dict(v) for k, v in m['places'].items()},
                               active=m['active'], parent=self)
        self.drive1.places_before = {k: dict(v) for k, v in m['places'].items()}
        self.drive1.keep.setValue(m['keep'])
        self.drive2 = DriveBox('Utiliser une seconde destination (facultatif)', d2, 2, optional=True, parent=self)
        l.addWidget(self.drive1)
        l.addWidget(self.drive2)
        h = QHBoxLayout()
        h.addWidget(QLabel('Sauvegardes de la configuration à garder :', self))
        self.config_keep = QSpinBox(self)
        self.config_keep.setRange(0, 999)
        self.config_keep.setSpecialValueText('Tout garder')
        self.config_keep.setSuffix(' dernière(s)')
        self.config_keep.setValue(int(prefs['config_keep']))
        h.addWidget(self.config_keep), h.addStretch(1)
        l.addLayout(h)
        l.addWidget(self.note('Dans chaque destination, pour chaque type (réglages + base, base, réglages). '
                              'Quelques Mo chacune.'))
        self.deep = QCheckBox('Relire tout l\'export complet pour le contrôler', self)
        self.deep.setChecked(bool(prefs['deep_verification']))
        self.deep.setToolTip('Sans cette option, le module vérifie les parties, leur numérotation, l\'index et les tailles.\n'
                             'Avec, il relit en plus chaque fichier de l\'export et contrôle son empreinte.')
        l.addWidget(self.deep)
        l.addWidget(self.note('Après une sauvegarde complète. Plus sûr, plus long.'))
        l.addStretch(1)

    def note(self, text):
        n = QLabel(text, self)
        n.setWordWrap(True)
        n.setEnabled(False)
        n.setContentsMargins(22, 0, 0, 4)
        return n

    def validate(self):
        m = self.drive1.main_values()
        v1 = m['places'][m['active']]
        v2 = self.drive2.values()
        both = self.drive2.isChecked()
        problem = None
        if not v1['folder']:
            problem = 'Choisissez le dossier de base de la destination principale.'
        elif both and not v2['folder']:
            problem = ('Choisissez le dossier de base de la seconde destination, '
                       'ou décochez « Utiliser une seconde destination ».')
        elif both and os.path.normcase(os.path.normpath(v1['folder'])) == os.path.normcase(os.path.normpath(v2['folder'])):
            problem = 'Les deux destinations ont le même dossier de base.'
        elif both and v1['name'].lower() == (v2['name'] or SECOND_DEFAULT_NAME).lower():
            problem = 'Les deux destinations doivent avoir des noms différents.'
        if problem:
            error_dialog(self, 'Réglages incomplets', problem, show=True)
            return False
        return True

    def save_settings(self):
        save_main_settings(self.drive1.main_values())
        v2 = self.drive2.values()
        v2['name'] = v2['name'] or SECOND_DEFAULT_NAME
        v2['enabled'] = self.drive2.isChecked()
        prefs['drive2'] = v2
        prefs['config_keep'] = self.config_keep.value()
        prefs['deep_verification'] = self.deep.isChecked()
