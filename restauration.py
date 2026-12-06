#!/usr/bin/env python
# Module « Sauvegarder » : fenêtre « Restaurer la configuration… »

from qt.core import QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFormLayout, QGroupBox, QLabel, QVBoxLayout

from calibre_plugins.sauvegarder import logique


class RestaurationDialog(QDialog):
    '''Choix de la sauvegarde de configuration à restaurer et de ce qu'on en reprend.'''

    def __init__(self, disponibles, simulation, parent=None):
        QDialog.__init__(self, parent)
        self.setWindowTitle('Restaurer la configuration de Calibre' + (' (simulation)' if simulation else ''))
        self.disponibles = disponibles
        l = QVBoxLayout(self)
        intro = QLabel(
            'Recopie dans Calibre des réglages pris dans une sauvegarde « Exporter la configuration ».<br>'
            'Avant de changer quoi que ce soit, une <b>copie de sécurité</b> de la configuration actuelle est faite.<br>'
            'Calibre va <b>se fermer puis se rouvrir tout seul</b> (une petite fenêtre noire apparaît entre-temps).')
        intro.setWordWrap(True)
        l.addWidget(intro)

        f = QFormLayout()
        self.source = QComboBox(self)
        for disque, nom, chemin in disponibles:
            self.source.addItem(f'{disque} : {nom}', chemin)
        f.addRow('Sauvegarde à restaurer :', self.source)
        l.addLayout(f)

        g = QGroupBox('Ce qu\'il faut reprendre', self)
        gl = QVBoxLayout(g)
        self.cases = {}
        for cle, titre in logique.CATEGORIES:
            c = QCheckBox(titre, g)
            c.setChecked(cle in logique.CATEGORIES_PAR_DEFAUT)
            c.toggled.connect(self.maj)
            gl.addWidget(c)
            self.cases[cle] = c
        self.cases['global'].setToolTip('À laisser décoché en général, surtout sur un autre ordinateur :\n'
                                        'ce fichier contient le chemin de la bibliothèque.')
        l.addWidget(g)
        self.resume = QLabel(self)
        self.resume.setWordWrap(True)
        l.addWidget(self.resume)
        note = QLabel('Le module Sauvegarder et ses propres réglages ne sont jamais remplacés.')
        note.setWordWrap(True)
        l.addWidget(note)

        self.bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel, self)
        self.bb.button(QDialogButtonBox.StandardButton.Ok).setText(
            'Voir ce qui serait restauré' if simulation else 'Restaurer et redémarrer Calibre')
        self.bb.button(QDialogButtonBox.StandardButton.Cancel).setText('Annuler')
        self.bb.accepted.connect(self.accept)
        self.bb.rejected.connect(self.reject)
        l.addWidget(self.bb)
        self.source.currentIndexChanged.connect(self.maj)
        self.maj()

    def categories(self):
        return [cle for cle, _ in logique.CATEGORIES if self.cases[cle].isChecked()]

    def dossier(self):
        return self.source.currentData()

    def maj(self, *a):
        try:
            plan = logique.plan_restauration(self.dossier(), self.categories())
            nb = sum(len(v) for v in plan.values())
            self.resume.setText(f'{nb} fichier(s) seraient recopiés depuis {self.dossier()}')
        except Exception as e:
            nb = 0
            self.resume.setText(str(e))
        self.bb.button(QDialogButtonBox.StandardButton.Ok).setEnabled(nb > 0)
