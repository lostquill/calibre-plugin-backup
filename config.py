#!/usr/bin/env python
# Réglages du module « Sauvegarder » (Préférences → Modules d'extension → Sauvegarder → Personnaliser).

import ctypes
import os

from calibre.gui2 import choose_dir, error_dialog
from calibre.utils.config import JSONConfig
from qt.core import QCheckBox, QFormLayout, QGroupBox, QHBoxLayout, QLabel, QLineEdit, QPushButton, QSpinBox, QVBoxLayout, QWidget

from calibre_plugins.calibre_backup import logic

# Stocké dans %APPDATA%\calibre\plugins\Sauvegarder.json
prefs = JSONConfig('plugins/Sauvegarder')
prefs.defaults['drive1'] = {'name': 'Disque 1', 'folder': '', 'keep': 0}
prefs.defaults['drive2'] = {'enabled': False, 'name': 'Disque 2', 'folder': '', 'keep': 2}
prefs.defaults['deep_verification'] = False

DEFAULT_NAMES = ('Disque 1', 'Disque 2')

# Clés des réglages enregistrés par les versions 1.1.0 et antérieures
_OLD_KEYS = {'nom': 'name', 'dossier': 'folder', 'garder': 'keep', 'actif': 'enabled'}


def _migrate_old_prefs():
    '''Reprend une fois les réglages enregistrés avec les anciennes clés françaises.'''
    for old, new in (('disque1', 'drive1'), ('disque2', 'drive2')):
        if old in prefs:
            if new not in prefs:
                prefs[new] = {_OLD_KEYS.get(k, k): v for k, v in prefs[old].items()}
            del prefs[old]
    if 'verification_approfondie' in prefs:
        if 'deep_verification' not in prefs:
            prefs['deep_verification'] = prefs['verification_approfondie']
        del prefs['verification_approfondie']


_migrate_old_prefs()


def configured_drives():
    '''Liste des disques configurés : [{'name', 'folder', 'keep'}] (un ou deux).'''
    ans = []
    d1 = dict(prefs.defaults['drive1'], **prefs['drive1'])
    if d1['folder'].strip():
        ans.append({'name': d1['name'].strip() or 'Disque 1', 'folder': d1['folder'].strip(), 'keep': int(d1['keep'])})
    d2 = dict(prefs.defaults['drive2'], **prefs['drive2'])
    if d2.get('enabled') and d2['folder'].strip():
        ans.append({'name': d2['name'].strip() or 'Disque 2', 'folder': d2['folder'].strip(), 'keep': int(d2['keep'])})
    return ans


def volume_label(path):
    '''Étiquette Windows du volume qui contient path (ex. « Sauvegardes »), ou ''.'''
    try:
        root = os.path.splitdrive(os.path.abspath(path))[0] + '\\'
        buf = ctypes.create_unicode_buffer(261)
        if ctypes.windll.kernel32.GetVolumeInformationW(root, buf, 261, None, None, None, None, 0):
            return buf.value.strip()
    except Exception:
        pass
    return ''


class DriveBox(QGroupBox):
    def __init__(self, title, values, number, optional=False, parent=None):
        QGroupBox.__init__(self, title, parent)
        self.number = number
        if optional:
            self.setCheckable(True)
            self.setChecked(bool(values.get('enabled')))
        f = QFormLayout(self)
        self.name = QLineEdit(values['name'], self)
        self.name.setToolTip('Nom affiché dans le menu et dans les messages.')
        f.addRow('Nom du disque :', self.name)

        self.folder = QLineEdit(values['folder'], self)
        self.folder.setToolTip('Dossier de base, par exemple E:\\Sauvegardes. Le module y utilise les sous-dossiers\n'
                               f'{logic.EXPORT_SUBDIR} et {logic.CONFIG_SUBDIR}.')
        b = QPushButton('Parcourir…', self)
        b.clicked.connect(self.choose_folder)
        h = QHBoxLayout()
        h.addWidget(self.folder, 1), h.addWidget(b)
        f.addRow('Dossier de base :', h)

        self.keep = QSpinBox(self)
        self.keep.setRange(0, 99)
        self.keep.setSpecialValueText('Tout garder')
        self.keep.setSuffix(' dernière(s)')
        self.keep.setValue(int(values['keep']))
        self.keep.setToolTip('Nombre de sauvegardes backup_MM_YYYY à garder sur ce disque.\n'
                             '« Tout garder » : rien n\'est jamais supprimé (sauf le remplacement du mois en cours).')
        f.addRow('Sauvegardes à garder :', self.keep)

        self.status = QLabel(self)
        f.addRow('État :', self.status)
        self.folder.textChanged.connect(self.update_status)
        self.update_status()

    def update_status(self):
        d = self.folder.text().strip()
        if not d:
            self.status.setText('aucun dossier choisi')
        elif logic.is_mounted(d):
            self.status.setText('monté (dossier trouvé)')
        else:
            self.status.setText('non monté (dossier introuvable pour l\'instant)')

    def choose_folder(self):
        d = choose_dir(self, f'sauvegarder-dossier-disque-{self.number}',
                       'Choisir le dossier de base des sauvegardes (par exemple E:\\Sauvegardes)')
        if not d:
            return
        self.folder.setText(os.path.normpath(d))
        label = volume_label(d)
        if label and self.name.text().strip() in ('',) + DEFAULT_NAMES:
            self.name.setText(label)

    def values(self):
        return {'name': self.name.text().strip(), 'folder': self.folder.text().strip(), 'keep': self.keep.value()}


class ConfigWidget(QWidget):
    def __init__(self):
        QWidget.__init__(self)
        l = QVBoxLayout(self)
        intro = QLabel(
            'Chaque sauvegarde va dans un dossier <b>backup_MM_AAAA</b> (mois en cours) sous le dossier de base :<br>'
            f'• <b>{logic.EXPORT_SUBDIR}</b> pour « Exporter toutes les données »,<br>'
            f'• <b>{logic.CONFIG_SUBDIR}</b> pour « Exporter la configuration ».<br>'
            'Une nouvelle sauvegarde dans le même mois remplace celle du mois.')
        intro.setWordWrap(True)
        l.addWidget(intro)
        d1 = dict(prefs.defaults['drive1'], **prefs['drive1'])
        d2 = dict(prefs.defaults['drive2'], **prefs['drive2'])
        self.drive1 = DriveBox('Disque principal', d1, 1, parent=self)
        self.drive2 = DriveBox('Utiliser un second disque (facultatif)', d2, 2, optional=True, parent=self)
        l.addWidget(self.drive1)
        l.addWidget(self.drive2)
        self.deep = QCheckBox('Après un export complet, relire tout l\'export pour le contrôler (plus sûr, plus long)', self)
        self.deep.setChecked(bool(prefs['deep_verification']))
        self.deep.setToolTip('Sans cette option, le module vérifie les parties, leur numérotation, l\'index et les tailles.\n'
                             'Avec, il relit en plus chaque fichier de l\'export et contrôle son empreinte.')
        l.addWidget(self.deep)
        l.addStretch(1)

    def validate(self):
        v1, v2 = self.drive1.values(), self.drive2.values()
        both = self.drive2.isChecked()
        problem = None
        if not v1['folder']:
            problem = 'Choisissez le dossier de base du disque principal.'
        elif both and not v2['folder']:
            problem = 'Choisissez le dossier de base du second disque, ou décochez « Utiliser un second disque ».'
        elif both and os.path.normcase(os.path.normpath(v1['folder'])) == os.path.normcase(os.path.normpath(v2['folder'])):
            problem = 'Les deux disques ont le même dossier de base.'
        elif both and (v1['name'] or 'Disque 1').lower() == (v2['name'] or 'Disque 2').lower():
            problem = 'Les deux disques doivent avoir des noms différents.'
        if problem:
            error_dialog(self, 'Réglages incomplets', problem, show=True)
            return False
        return True

    def save_settings(self):
        v1, v2 = self.drive1.values(), self.drive2.values()
        v1['name'] = v1['name'] or 'Disque 1'
        v2['name'] = v2['name'] or 'Disque 2'
        v2['enabled'] = self.drive2.isChecked()
        prefs['drive1'] = v1
        prefs['drive2'] = v2
        prefs['deep_verification'] = self.deep.isChecked()
