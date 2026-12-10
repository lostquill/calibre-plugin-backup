#!/usr/bin/env python
# « Sauvegarder » plugin: the "what and where" window shown before a backup.

import html
import os

from calibre.gui2 import choose_dir, question_dialog
from qt.core import QCheckBox, QDialog, QDialogButtonBox, QGroupBox, QHBoxLayout, QLabel, QPushButton, Qt, QVBoxLayout

from calibre_plugins.calibre_backup import config as cfg
from calibre_plugins.calibre_backup import logic

ONEOFF_NAME = 'Dossier choisi'


class BackupDialog(QDialog):
    '''Choice of what to back up (configuration backup only) and of the destinations.
    Remembers the last choices.'''

    def __init__(self, kind, dry_run=False, parent=None):
        QDialog.__init__(self, parent)
        self.kind = kind
        title = 'Sauvegarde de la configuration' if kind == logic.CONFIG else 'Sauvegarde complète'
        self.setWindowTitle(title + (' (simulation)' if dry_run else ''))
        l = QVBoxLayout(self)

        self.content_boxes = {}
        if kind == logic.CONFIG:
            g = QGroupBox('Quoi ?', self)
            gl = QVBoxLayout(g)
            last = set(cfg.prefs['last_contents'])
            for key, text, note in (
                    (logic.SETTINGS, 'Réglages de Calibre',
                     'Modules d\'extension et leurs réglages, barres d\'outils, icônes, préférences.'),
                    (logic.DATABASE, 'Base de la bibliothèque',
                     'Titres, auteurs, tags, séries, catégories, colonnes (metadata.db, quelques Mo). '
                     'Pas les livres ni les couvertures.')):
                c = QCheckBox(text, g)
                c.setChecked(key in last)
                c.toggled.connect(self.update_ok)
                gl.addWidget(c)
                gl.addWidget(self.note(note, g))
                self.content_boxes[key] = c
            l.addWidget(g)
        else:
            l.addWidget(self.note('Les livres, couvertures, bases et réglages : l\'export complet de Calibre. '
                                  'Plusieurs Go, plusieurs minutes.', self, indent=0))

        g = QGroupBox('Où ?', self)
        self.targets_layout = QVBoxLayout(g)
        self.target_boxes = []
        last_targets = cfg.prefs['last_targets']
        for d in cfg.configured_drives():
            state = logic.folder_state(d['folder'])
            usable = state in (logic.FOUND, logic.MISSING)
            suffix = {logic.NO_DRIVE: ' (non monté)', logic.MISSING: ' (dossier absent, sera créé)'}.get(state, '')
            self.add_target(d, f'{d["name"]}{suffix}', checked=usable and last_targets.get(d['key'], True),
                            enabled=usable)
        last = cfg.prefs['last_oneoff_folder']
        if last and os.path.isdir(last):
            self.add_target({'key': 'oneoff', 'name': ONEOFF_NAME, 'folder': last}, f'{ONEOFF_NAME}',
                            checked=bool(last_targets.get('oneoff')))
        b = QPushButton('Autre dossier…', g)
        b.setToolTip('Sauvegarder aussi, ou seulement, dans un dossier choisi maintenant.\n'
                     'Il n\'est pas ajouté aux destinations des réglages.')
        b.clicked.connect(self.choose_other)
        h = QHBoxLayout()
        h.addWidget(b), h.addStretch(1)
        self.targets_layout.addLayout(h)
        l.addWidget(g)

        self.bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel, self)
        self.bb.button(QDialogButtonBox.StandardButton.Ok).setText('Simuler' if dry_run else 'Sauvegarder')
        self.bb.button(QDialogButtonBox.StandardButton.Cancel).setText('Annuler')
        self.bb.accepted.connect(self.accept)
        self.bb.rejected.connect(self.reject)
        l.addWidget(self.bb)
        self.update_ok()

    def note(self, text, parent, indent=22):
        n = QLabel(text, parent)
        n.setWordWrap(True)
        n.setEnabled(False)
        n.setContentsMargins(indent, 0, 0, 4)
        return n

    def add_target(self, d, text, checked=True, enabled=True):
        c = QCheckBox(text, self)
        c.setChecked(checked)
        c.setEnabled(enabled)
        c.setToolTip(d['folder'])
        c.toggled.connect(self.update_ok)
        # the full folder goes on its own line, under the name: no wide window
        n = self.note(d['folder'], self)
        n.setTextFormat(Qt.TextFormat.PlainText)
        i = len(self.target_boxes) * 2
        self.targets_layout.insertWidget(i, c)
        self.targets_layout.insertWidget(i + 1, n)
        self.target_boxes.append((c, d))
        return c

    def choose_other(self):
        d = choose_dir(self, 'sauvegarder-dossier-ponctuel', 'Sauvegarder dans un dossier')
        if not d:
            return
        d = os.path.normpath(d)
        if logic.in_onedrive(d) and not question_dialog(
                self, 'Dossier dans OneDrive',
                '<p>' + html.escape(logic.ONEDRIVE_WARNING) + '</p><p>Utiliser ce dossier quand même ?</p>'):
            return
        for c, t in self.target_boxes:
            if os.path.normcase(t['folder']) == os.path.normcase(d):
                c.setChecked(True)
                return
        for c, t in self.target_boxes:   # only one "chosen folder" line
            if t['key'] == 'oneoff':
                t['folder'] = d
                c.setToolTip(d)
                self.targets_layout.itemAt(self.target_boxes.index((c, t)) * 2 + 1).widget().setText(d)
                c.setChecked(True)
                return
        self.add_target({'key': 'oneoff', 'name': ONEOFF_NAME, 'folder': d}, ONEOFF_NAME)

    def contents(self):
        return tuple(k for k, c in self.content_boxes.items() if c.isChecked())

    def targets(self):
        '''Chosen destinations, each with the number of backups to keep for this kind.'''
        ans = []
        for c, d in self.target_boxes:
            if not (c.isEnabled() and c.isChecked()):
                continue
            if d['key'] == 'oneoff':
                keep = 0            # a folder chosen for once: nothing is ever deleted there
            elif self.kind == logic.CONFIG:
                keep = int(cfg.prefs['config_keep'])
            else:
                keep = int(d['keep'])
            ans.append({'name': d['name'], 'folder': d['folder'], 'keep': keep, 'key': d['key']})
        return ans

    def update_ok(self, *a):
        ok = bool(self.targets()) and (self.kind != logic.CONFIG or bool(self.contents()))
        self.bb.button(QDialogButtonBox.StandardButton.Ok).setEnabled(ok)

    def accept(self):
        if self.kind == logic.CONFIG:
            cfg.prefs['last_contents'] = list(self.contents())
        last = dict(cfg.prefs['last_targets'])
        for c, d in self.target_boxes:
            if c.isEnabled():
                last[d['key']] = c.isChecked()
            if d['key'] == 'oneoff' and c.isChecked():
                cfg.prefs['last_oneoff_folder'] = d['folder']
        cfg.prefs['last_targets'] = last
        QDialog.accept(self)
