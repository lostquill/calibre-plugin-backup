#!/usr/bin/env python
# Réglages du module « Sauvegarder » (Préférences → Modules d'extension → Sauvegarder → Personnaliser).

import ctypes
import os

from calibre.gui2 import choose_dir, error_dialog
from calibre.utils.config import JSONConfig
from qt.core import QCheckBox, QFormLayout, QGroupBox, QHBoxLayout, QLabel, QLineEdit, QPushButton, QSpinBox, QVBoxLayout, QWidget

from calibre_plugins.sauvegarder import logique

# Stocké dans %APPDATA%\calibre\plugins\Sauvegarder.json
prefs = JSONConfig('plugins/Sauvegarder')
prefs.defaults['disque1'] = {'nom': 'Disque 1', 'dossier': '', 'garder': 0}
prefs.defaults['disque2'] = {'actif': False, 'nom': 'Disque 2', 'dossier': '', 'garder': 2}
prefs.defaults['verification_approfondie'] = False

NOMS_PAR_DEFAUT = ('Disque 1', 'Disque 2')


def disques_configures():
    '''Liste des disques configurés : [{'nom', 'dossier', 'garder'}] (un ou deux).'''
    ans = []
    d1 = dict(prefs.defaults['disque1'], **prefs['disque1'])
    if d1['dossier'].strip():
        ans.append({'nom': d1['nom'].strip() or 'Disque 1', 'dossier': d1['dossier'].strip(), 'garder': int(d1['garder'])})
    d2 = dict(prefs.defaults['disque2'], **prefs['disque2'])
    if d2.get('actif') and d2['dossier'].strip():
        ans.append({'nom': d2['nom'].strip() or 'Disque 2', 'dossier': d2['dossier'].strip(), 'garder': int(d2['garder'])})
    return ans


def etiquette_volume(chemin):
    '''Étiquette Windows du volume qui contient chemin (ex. « Sauvegardes »), ou ''.'''
    try:
        racine = os.path.splitdrive(os.path.abspath(chemin))[0] + '\\'
        tampon = ctypes.create_unicode_buffer(261)
        if ctypes.windll.kernel32.GetVolumeInformationW(racine, tampon, 261, None, None, None, None, 0):
            return tampon.value.strip()
    except Exception:
        pass
    return ''


class BlocDisque(QGroupBox):
    def __init__(self, titre, valeurs, numero, facultatif=False, parent=None):
        QGroupBox.__init__(self, titre, parent)
        self.numero = numero
        if facultatif:
            self.setCheckable(True)
            self.setChecked(bool(valeurs.get('actif')))
        f = QFormLayout(self)
        self.nom = QLineEdit(valeurs['nom'], self)
        self.nom.setToolTip('Nom affiché dans le menu et dans les messages.')
        f.addRow('Nom du disque :', self.nom)

        self.dossier = QLineEdit(valeurs['dossier'], self)
        self.dossier.setToolTip('Dossier de base, par exemple E:\\Sauvegardes. Le module y utilise les sous-dossiers\n'
                                f'{logique.SOUS_DOSSIER_EXPORT} et {logique.SOUS_DOSSIER_CONFIG}.')
        b = QPushButton('Parcourir…', self)
        b.clicked.connect(self.choisir)
        h = QHBoxLayout()
        h.addWidget(self.dossier, 1), h.addWidget(b)
        f.addRow('Dossier de base :', h)

        self.garder = QSpinBox(self)
        self.garder.setRange(0, 99)
        self.garder.setSpecialValueText('Tout garder')
        self.garder.setSuffix(' dernière(s)')
        self.garder.setValue(int(valeurs['garder']))
        self.garder.setToolTip('Nombre de sauvegardes backup_MM_YYYY à garder sur ce disque.\n'
                               '« Tout garder » : rien n\'est jamais supprimé (sauf le remplacement du mois en cours).')
        f.addRow('Sauvegardes à garder :', self.garder)

        self.etat = QLabel(self)
        f.addRow('État :', self.etat)
        self.dossier.textChanged.connect(self.maj_etat)
        self.maj_etat()

    def maj_etat(self):
        d = self.dossier.text().strip()
        if not d:
            self.etat.setText('aucun dossier choisi')
        elif logique.est_monte(d):
            self.etat.setText('monté (dossier trouvé)')
        else:
            self.etat.setText('non monté (dossier introuvable pour l\'instant)')

    def choisir(self):
        d = choose_dir(self, f'sauvegarder-dossier-disque-{self.numero}',
                       'Choisir le dossier de base des sauvegardes (par exemple E:\\Sauvegardes)')
        if not d:
            return
        self.dossier.setText(os.path.normpath(d))
        etiquette = etiquette_volume(d)
        if etiquette and self.nom.text().strip() in ('',) + NOMS_PAR_DEFAUT:
            self.nom.setText(etiquette)

    def valeurs(self):
        return {'nom': self.nom.text().strip(), 'dossier': self.dossier.text().strip(), 'garder': self.garder.value()}


class ConfigWidget(QWidget):
    def __init__(self):
        QWidget.__init__(self)
        l = QVBoxLayout(self)
        intro = QLabel(
            'Chaque sauvegarde va dans un dossier <b>backup_MM_AAAA</b> (mois en cours) sous le dossier de base :<br>'
            f'• <b>{logique.SOUS_DOSSIER_EXPORT}</b> pour « Exporter toutes les données »,<br>'
            f'• <b>{logique.SOUS_DOSSIER_CONFIG}</b> pour « Exporter la configuration ».<br>'
            'Une nouvelle sauvegarde dans le même mois remplace celle du mois.')
        intro.setWordWrap(True)
        l.addWidget(intro)
        d1 = dict(prefs.defaults['disque1'], **prefs['disque1'])
        d2 = dict(prefs.defaults['disque2'], **prefs['disque2'])
        self.disque1 = BlocDisque('Disque principal', d1, 1, parent=self)
        self.disque2 = BlocDisque('Utiliser un second disque (facultatif)', d2, 2, facultatif=True, parent=self)
        l.addWidget(self.disque1)
        l.addWidget(self.disque2)
        self.approfondie = QCheckBox('Après un export complet, relire tout l\'export pour le contrôler (plus sûr, plus long)', self)
        self.approfondie.setChecked(bool(prefs['verification_approfondie']))
        self.approfondie.setToolTip('Sans cette option, le module vérifie les parties, leur numérotation, l\'index et les tailles.\n'
                                    'Avec, il relit en plus chaque fichier de l\'export et contrôle son empreinte.')
        l.addWidget(self.approfondie)
        l.addStretch(1)

    def validate(self):
        v1, v2 = self.disque1.valeurs(), self.disque2.valeurs()
        deux = self.disque2.isChecked()
        probleme = None
        if not v1['dossier']:
            probleme = 'Choisissez le dossier de base du disque principal.'
        elif deux and not v2['dossier']:
            probleme = 'Choisissez le dossier de base du second disque, ou décochez « Utiliser un second disque ».'
        elif deux and os.path.normcase(os.path.normpath(v1['dossier'])) == os.path.normcase(os.path.normpath(v2['dossier'])):
            probleme = 'Les deux disques ont le même dossier de base.'
        elif deux and (v1['nom'] or 'Disque 1').lower() == (v2['nom'] or 'Disque 2').lower():
            probleme = 'Les deux disques doivent avoir des noms différents.'
        if probleme:
            error_dialog(self, 'Réglages incomplets', probleme, show=True)
            return False
        return True

    def save_settings(self):
        v1, v2 = self.disque1.valeurs(), self.disque2.valeurs()
        v1['nom'] = v1['nom'] or 'Disque 1'
        v2['nom'] = v2['nom'] or 'Disque 2'
        v2['actif'] = self.disque2.isChecked()
        prefs['disque1'] = v1
        prefs['disque2'] = v2
        prefs['verification_approfondie'] = self.approfondie.isChecked()
