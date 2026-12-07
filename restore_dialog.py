#!/usr/bin/env python
# « Sauvegarder » plugin: "Restaurer la configuration…" (restore configuration) window

from qt.core import QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFormLayout, QGroupBox, QLabel, QVBoxLayout

from calibre_plugins.calibre_backup import logic


class RestoreDialog(QDialog):
    '''Choice of the configuration backup to restore and of what to take back from it.'''

    def __init__(self, available, dry_run, parent=None):
        QDialog.__init__(self, parent)
        self.setWindowTitle('Restaurer la configuration de Calibre' + (' (simulation)' if dry_run else ''))
        self.available = available
        l = QVBoxLayout(self)
        intro = QLabel(
            'Recopie dans Calibre des réglages pris dans une sauvegarde « Exporter la configuration ».<br>'
            'Avant de changer quoi que ce soit, une <b>copie de sécurité</b> de la configuration actuelle est faite.<br>'
            'Calibre va <b>se fermer puis se rouvrir tout seul</b> (une petite fenêtre noire apparaît entre-temps).')
        intro.setWordWrap(True)
        l.addWidget(intro)

        f = QFormLayout()
        self.source = QComboBox(self)
        for drive, name, path in available:
            self.source.addItem(f'{drive} : {name}', path)
        f.addRow('Sauvegarde à restaurer :', self.source)
        l.addLayout(f)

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
        l.addWidget(g)
        self.summary = QLabel(self)
        self.summary.setWordWrap(True)
        l.addWidget(self.summary)
        note = QLabel('Le module Sauvegarder et ses propres réglages ne sont jamais remplacés.')
        note.setWordWrap(True)
        l.addWidget(note)

        self.bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel, self)
        self.bb.button(QDialogButtonBox.StandardButton.Ok).setText(
            'Voir ce qui serait restauré' if dry_run else 'Restaurer et redémarrer Calibre')
        self.bb.button(QDialogButtonBox.StandardButton.Cancel).setText('Annuler')
        self.bb.accepted.connect(self.accept)
        self.bb.rejected.connect(self.reject)
        l.addWidget(self.bb)
        self.source.currentIndexChanged.connect(self.update_summary)
        self.update_summary()

    def categories(self):
        return [key for key, _ in logic.CATEGORIES if self.checkboxes[key].isChecked()]

    def folder(self):
        return self.source.currentData()

    def update_summary(self, *a):
        try:
            plan = logic.restore_plan(self.folder(), self.categories())
            count = sum(len(v) for v in plan.values())
            self.summary.setText(f'{count} fichier(s) seraient recopiés depuis {self.folder()}')
        except Exception as e:
            count = 0
            self.summary.setText(str(e))
        self.bb.button(QDialogButtonBox.StandardButton.Ok).setEnabled(count > 0)
