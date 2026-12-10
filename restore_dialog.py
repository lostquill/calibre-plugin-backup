#!/usr/bin/env python
# « Sauvegarder » plugin: the "Restaurer ▸ …" windows (library database, Calibre settings).

import html
import os

from calibre.gui2 import choose_dir, error_dialog
from qt.core import (QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFormLayout, QGroupBox, QHBoxLayout, QLabel,
                     QPushButton, Qt, QVBoxLayout)

from calibre_plugins.calibre_backup import logic


class PickBackupDialog(QDialog):
    '''Common part: a list of backups (newest first) and an "Autre dossier…" button.'''

    want = None   # 'settings' or 'database'

    def __init__(self, title, intro, entries, dry_run, parent=None):
        QDialog.__init__(self, parent)
        self.setWindowTitle(title + (' (simulation)' if dry_run else ''))
        self.entries = []
        l = self.l = QVBoxLayout(self)
        i = QLabel(intro, self)
        i.setWordWrap(True)
        l.addWidget(i)

        f = QFormLayout()
        self.source = QComboBox(self)
        self.source.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.source.setMinimumContentsLength(30)
        for e in entries:
            self.add_entry(e)
        browse = QPushButton('Autre dossier…', self)
        browse.setToolTip('Choisir un dossier de sauvegarde ailleurs : un disque non configuré,\n'
                          'un dossier choisi pour une sauvegarde ponctuelle…')
        browse.clicked.connect(self.browse)
        h = QHBoxLayout()
        h.addWidget(self.source, 1), h.addWidget(browse)
        f.addRow('Sauvegarde :', h)
        l.addLayout(f)
        self.where = self.note('')
        l.addWidget(self.where)
        self.none = self.note('Aucune sauvegarde trouvée dans les destinations : cliquez sur « Autre dossier… ».')
        l.addWidget(self.none)
        self.none.setVisible(not entries)

    def finish(self, ok_text):
        self.bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel, self)
        self.bb.button(QDialogButtonBox.StandardButton.Ok).setText(ok_text)
        self.bb.button(QDialogButtonBox.StandardButton.Cancel).setText('Annuler')
        self.bb.accepted.connect(self.accept)
        self.bb.rejected.connect(self.reject)
        self.l.addWidget(self.bb)
        self.source.currentIndexChanged.connect(self.update_summary)
        self.update_summary()

    def note(self, text, indent=0):
        n = QLabel(text, self)
        n.setWordWrap(True)
        n.setEnabled(False)
        n.setContentsMargins(indent, 0, 0, 0)
        return n

    def add_entry(self, e):
        self.entries.append(e)
        label = e['label'] + (f' — {e["destination"]}' if e.get('destination') else '')
        self.source.addItem(label)
        self.source.setItemData(self.source.count() - 1, e['path'], Qt.ItemDataRole.ToolTipRole)

    def entry(self):
        i = self.source.currentIndex()
        return self.entries[i] if 0 <= i < len(self.entries) else None

    def browse(self):
        d = choose_dir(self, 'sauvegarder-restaurer-dossier', 'Choisir un dossier de sauvegarde')
        if not d:
            return
        found = [e for e in logic.find_backups(d) if logic.WANTS[self.want](e)]
        if not found:
            return error_dialog(self, 'Aucune sauvegarde', f'Aucune sauvegarde utilisable ici trouvée dans {d}.', show=True)
        first = None
        known = {os.path.normcase(e['path']): i for i, e in enumerate(self.entries)}
        for e in found:
            i = known.get(os.path.normcase(e['path']))
            if i is None:
                e['destination'] = 'Dossier choisi'
                self.add_entry(e)
                i = len(self.entries) - 1
            first = i if first is None else first
        self.none.setVisible(False)
        self.source.setCurrentIndex(first)

    def update_summary(self, *a):
        e = self.entry()
        self.where.setText(html.escape(e['path']) if e else '')


class DatabaseRestoreDialog(PickBackupDialog):
    '''Restore ▸ La base de la bibliothèque: puts a backed-up metadata.db back.'''

    want = 'database'

    def __init__(self, entries, dry_run, library_path='', parent=None):
        self.library_path = library_path
        PickBackupDialog.__init__(
            self, 'Restaurer la base de la bibliothèque',
            'Remet la base de la bibliothèque (titres, auteurs, tags, séries, catégories, colonnes) '
            'telle qu\'elle était au moment de la sauvegarde. Les livres et les couvertures ne changent pas.<br>'
            'Avant de changer quoi que ce soit, la base actuelle est mise de côté dans une <b>copie de sécurité</b>. '
            'Calibre va <b>se fermer puis se rouvrir tout seul</b>.', entries, dry_run, parent)
        self.warning = QLabel(self)
        self.warning.setWordWrap(True)
        self.l.addWidget(self.warning)
        self.finish('Voir ce qui serait remis' if dry_run else 'Restaurer et redémarrer Calibre')

    def update_summary(self, *a):
        PickBackupDialog.update_summary(self)
        e = self.entry()
        self.bb.button(QDialogButtonBox.StandardButton.Ok).setEnabled(bool(e))
        if not e:
            self.warning.setText('')
            return
        text = ('<b>Tout ce qui a changé dans la bibliothèque depuis le '
                f'{html.escape(logic.format_date(e["date"]))} sera perdu</b> : tags, séries, livres ajoutés '
                '(leurs fichiers restent sur le disque mais n\'apparaîtront plus).')
        source_lib = e.get('library_path', '')
        if source_lib and self.library_path and os.path.normcase(os.path.normpath(source_lib)) != \
                os.path.normcase(os.path.normpath(self.library_path)):
            text = ('<span style="color:#d32f2f">Cette base vient d\'une autre bibliothèque ('
                    + html.escape(source_lib) + ').</span><br>' + text)
        self.warning.setText(text)


class SettingsRestoreDialog(PickBackupDialog):
    '''Restore ▸ Les réglages de Calibre: copies chosen kinds of configuration files back.'''

    want = 'settings'

    def __init__(self, entries, dry_run, parent=None):
        PickBackupDialog.__init__(
            self, 'Restaurer les réglages de Calibre',
            'Recopie dans Calibre les réglages cochés, pris dans une sauvegarde de la configuration.<br>'
            'Avant de changer quoi que ce soit, une <b>copie de sécurité</b> de la configuration actuelle est faite. '
            'Calibre va <b>se fermer puis se rouvrir tout seul</b>.', entries, dry_run, parent)
        g = QGroupBox('Ce qu\'il faut reprendre', self)
        gl = QVBoxLayout(g)
        self.checkboxes = {}
        for key, title in logic.CATEGORIES:
            c = QCheckBox(title, g)
            c.setChecked(key in logic.DEFAULT_CATEGORIES)
            c.toggled.connect(self.update_summary)
            gl.addWidget(c)
            self.checkboxes[key] = c
        self.checkboxes['global'].setToolTip('À laisser décoché en général, surtout sur un autre ordinateur :\n'
                                             'ce fichier contient le chemin de la bibliothèque.')
        self.l.addWidget(g)
        self.summary = QLabel(self)
        self.summary.setWordWrap(True)
        self.l.addWidget(self.summary)
        self.l.addWidget(self.note('Le module Sauvegarder et ses propres réglages ne sont jamais remplacés. '
                                   'La base de la bibliothèque se restaure à part (Restaurer ▸ La base de la bibliothèque).'))
        self.finish('Voir ce qui serait restauré' if dry_run else 'Restaurer et redémarrer Calibre')

    def categories(self):
        return [key for key, _ in logic.CATEGORIES if self.checkboxes[key].isChecked()]

    def update_summary(self, *a):
        PickBackupDialog.update_summary(self)
        if not hasattr(self, 'summary'):
            return
        e = self.entry()
        count = 0
        if e:
            try:
                plan = logic.restore_plan(e['settings_dir'], self.categories())
                count = sum(len(v) for v in plan.values())
                self.summary.setText(f'{count} fichier(s) seraient recopiés.')
            except Exception as ex:
                self.summary.setText(str(ex))
        else:
            self.summary.setText('')
        self.bb.button(QDialogButtonBox.StandardButton.Ok).setEnabled(count > 0)
