#!/usr/bin/env python
# Module « Sauvegarder » : bouton de barre d'outils, menu, fenêtre de progression, résumé.

import datetime
import html
import json
import os
import subprocess
import sys
import tempfile
import traceback
from functools import partial
from threading import Event, Thread

from calibre.constants import config_dir
from calibre.gui2 import error_dialog, info_dialog, question_dialog, warning_dialog
from calibre.gui2.actions import InterfaceAction
from qt.core import QDialog, QDialogButtonBox, QGridLayout, QLabel, QMenu, QProgressBar, Qt, QTimer, QToolButton, pyqtSignal

from calibre_plugins.sauvegarder import export_calibre, logique
from calibre_plugins.sauvegarder.config import disques_configures, prefs

NOM = 'Sauvegarder'
# compte rendu laissé par restauration_externe.py, affiché au démarrage suivant de Calibre
RAPPORT_RESTAURATION = os.path.join(config_dir, 'plugins', 'Sauvegarder_rapport_restauration.json')


class Progression(QDialog):
    '''Fenêtre « travail en cours » : le travail tourne dans un fil à part,
    l'interface reste vivante, le bouton Annuler demande l'arrêt.'''

    sig_global = pyqtSignal(object, object, object)
    sig_etape = pyqtSignal(object)
    sig_courant = pyqtSignal(object, object, object)
    sig_fini = pyqtSignal()

    def __init__(self, titre, travail, parent=None):
        QDialog.__init__(self, parent)
        self.setWindowTitle('Sauvegarde en cours…')
        self.travail = travail
        self.abort = Event()
        self.resultats, self.erreur = None, None
        self.fini = False

        l = QGridLayout(self)
        l.addWidget(QLabel('<h2>' + html.escape(titre)), 0, 0, 1, -1)
        l.addWidget(QLabel('Disques :'), 1, 0)
        self.barre_globale = QProgressBar(self)
        self.barre_globale.setMinimumWidth(480)
        self.barre_globale.setRange(0, 0)
        l.addWidget(self.barre_globale, 1, 1)
        self.msg_global = QLabel(self)
        l.addWidget(self.msg_global, 2, 1)
        l.addWidget(QLabel('En cours :'), 3, 0)
        self.barre_courante = QProgressBar(self)
        self.barre_courante.setRange(0, 0)
        l.addWidget(self.barre_courante, 3, 1)
        self.msg_courant = QLabel(self)
        self.msg_courant.setMaximumWidth(480)
        l.addWidget(self.msg_courant, 4, 1)
        self.bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Cancel, self)
        self.bb.button(QDialogButtonBox.StandardButton.Cancel).setText('Annuler')
        self.bb.rejected.connect(self.reject)
        l.addWidget(self.bb, 5, 0, 1, -1)

        q = Qt.ConnectionType.QueuedConnection
        self.sig_global.connect(self.maj_globale, type=q)
        self.sig_etape.connect(self.maj_etape, type=q)
        self.sig_courant.connect(self.maj_courante, type=q)
        self.sig_fini.connect(self.terminer, type=q)
        self.etape = ''
        t = Thread(name='SauvegarderTravail', target=self.executer, daemon=True)
        t.start()

    def maj_globale(self, msg, i, total):
        self.barre_globale.setRange(0, max(1, total))
        self.barre_globale.setValue(i)
        self.msg_global.setText(str(msg))
        self.etape = ''
        self.barre_courante.setRange(0, 0)
        self.msg_courant.setText('')

    def maj_etape(self, msg):
        self.etape = str(msg)
        self.msg_courant.setText(self.etape)

    def maj_courante(self, msg, i, total):
        msg = str(msg or '')
        if msg.endswith('.db'):
            # copie d'une base de données de Calibre (full-text-search.db fait plus de 2 Go) :
            # Calibre ne donne aucune progression pendant cette copie, et Annuler n'agit qu'après
            self.barre_courante.setRange(0, 0)
            msg = f'copie de {msg} (peut durer plusieurs minutes, sans progression affichée)'
        else:
            self.barre_courante.setRange(0, max(1, int(total)))
            self.barre_courante.setValue(int(i))
        texte = ' : '.join(x for x in (self.etape, msg) if x)
        self.msg_courant.setText(self.msg_courant.fontMetrics().elidedText(texte, Qt.TextElideMode.ElideMiddle, 470))

    def reject(self):
        # Annuler (ou fermer la fenêtre) : on demande l'arrêt et on attend la fin propre du travail
        if self.fini:
            return QDialog.reject(self)
        self.abort.set()
        self.bb.button(QDialogButtonBox.StandardButton.Cancel).setEnabled(False)
        self.msg_global.setText('Annulation demandée : elle prendra effet à la fin de l\'opération en cours, merci de patienter…')

    def executer(self):
        try:
            self.resultats = self.travail(self.abort, self.sig_global.emit, self.sig_etape.emit, self.sig_courant.emit)
        except Exception:
            self.erreur = traceback.format_exc()
        self.sig_fini.emit()

    def terminer(self):
        self.fini = True
        self.accept()


class SauvegarderAction(InterfaceAction):

    name = NOM
    action_spec = (NOM, None, 'Sauvegarder la bibliothèque et la configuration de Calibre sur les disques externes', None)
    popup_type = QToolButton.ToolButtonPopupMode.InstantPopup
    action_type = 'global'
    dont_add_to = frozenset(('context-menu', 'context-menu-device', 'context-menu-cover-browser'))

    def genesis(self):
        self.simulation = False   # jamais mémorisé : revient à « non » à chaque démarrage de Calibre
        self.qaction.setIcon(get_icons('images/icon.png', NOM))  # noqa: F821 (fourni par Calibre)
        self.menu = QMenu(self.gui)
        self.qaction.setMenu(self.menu)
        self.menu.aboutToShow.connect(self.construire_menu)
        self.construire_menu()

    # ------------------------------------------------------------------ menu

    def construire_menu(self):
        m = self.menu
        m.clear()
        disques = disques_configures()
        if not disques:
            m.addAction('Aucun disque configuré : ouvrir les réglages…', self.ouvrir_reglages)
            return
        montes = [logique.est_monte(d['dossier']) for d in disques]
        for sorte, titre in (('export', 'Exporter toutes les données'), ('config', 'Exporter la configuration')):
            if len(disques) == 1:
                d = disques[0]
                texte = f'{titre} ({d["nom"]})' if montes[0] else f'{titre} ({d["nom"]} : non monté)'
                a = m.addAction(texte, partial(self.lancer, sorte, [d]))
                a.setEnabled(montes[0])
                continue
            sm = m.addMenu(titre)
            noms = ' + '.join(d['nom'] for d in disques)
            absents = [d['nom'] for d, ok in zip(disques, montes) if not ok]
            if absents:
                noms += ' (' + ', '.join(absents) + (' : non monté)' if len(absents) == 1 else ' : non montés)')
            a = sm.addAction(noms, partial(self.lancer, sorte, list(disques)))
            a.setEnabled(any(montes))
            for d, ok in zip(disques, montes):
                a = sm.addAction(f'{d["nom"]} seulement' + ('' if ok else ' (non monté)'), partial(self.lancer, sorte, [d]))
                a.setEnabled(ok)
        a = m.addAction('Restaurer la configuration…', self.choisir_restauration)
        a.setEnabled(any(montes))
        m.addSeparator()
        a = m.addAction('Mode simulation (ne rien écrire)')
        a.setCheckable(True)
        a.setChecked(self.simulation)
        a.setToolTip('Affiche ce qui serait copié et supprimé, sans rien écrire.')
        a.toggled.connect(self.basculer_simulation)
        m.addAction('Réglages…', self.ouvrir_reglages)

    def basculer_simulation(self, coche):
        self.simulation = bool(coche)

    def ouvrir_reglages(self):
        self.interface_action_base_plugin.do_user_config(self.gui)

    # ---------------------------------------------------------- restauration

    def initialization_complete(self):
        if os.path.exists(RAPPORT_RESTAURATION):
            QTimer.singleShot(1500, self.afficher_rapport_restauration)

    def afficher_rapport_restauration(self):
        try:
            with open(RAPPORT_RESTAURATION, encoding='utf-8') as f:
                r = json.load(f)
            os.remove(RAPPORT_RESTAURATION)
        except (OSError, ValueError):
            return
        details = '\n'.join(r.get('journal', [])) + '\n' + r.get('detail', '')
        if r.get('ok'):
            info_dialog(self.gui, 'Configuration restaurée',
                        '<p>' + html.escape(r['message']) + '</p><p>Source : ' + html.escape(r['source']) + '</p>'
                        '<p>La configuration d\'avant a été gardée dans :<br>' + html.escape(r.get('securite', '')) + '</p>'
                        '<p>Si tout va bien, vous pourrez supprimer ce dossier plus tard.</p>',
                        det_msg=details, show=True)
        else:
            error_dialog(self.gui, 'Restauration de la configuration : échec',
                         '<p>' + html.escape(r.get('message', '')) + '</p>', det_msg=details, show=True)

    def choisir_restauration(self, *args):
        from calibre_plugins.sauvegarder.restauration import RestaurationDialog
        disponibles = logique.sauvegardes_config_disponibles(disques_configures())
        if not disponibles:
            return error_dialog(self.gui, NOM, 'Aucune sauvegarde de configuration trouvée sur les disques montés '
                                f'(dossier {logique.SOUS_DOSSIER_CONFIG}).', show=True)
        d = RestaurationDialog(disponibles, self.simulation, self.gui)
        if d.exec() == QDialog.DialogCode.Accepted:
            self.lancer_restauration(d.dossier(), d.categories())

    def lancer_restauration(self, dossier, categories, confirmer=True):
        try:
            plan = logique.plan_restauration(dossier, categories)
        except logique.ErreurSauvegarde as e:
            return error_dialog(self.gui, NOM, str(e), show=True)
        fichiers = [rel for c in categories for rel in plan.get(c, [])]
        titres = dict(logique.CATEGORIES)
        lignes = [f'{titres[c]} : {len(plan[c])} fichier(s)' for c in categories]
        details = '\n'.join(fichiers)
        if self.simulation:
            return info_dialog(self.gui, 'SIMULATION : rien n\'a été modifié',
                               '<p>Seraient recopiés depuis ' + html.escape(dossier) + ' :</p><p>'
                               + '<br>'.join(html.escape(x) for x in lignes) + '</p>', det_msg=details, show=True)
        if not fichiers:
            return error_dialog(self.gui, NOM, 'Rien à restaurer avec ces choix.', show=True)
        try:
            if self.gui.job_manager.has_jobs():
                return error_dialog(self.gui, NOM, 'Des tâches sont en cours dans Calibre (voir « Tâches » en bas à droite). '
                                    'Attendez leur fin puis recommencez.', show=True)
        except AttributeError:
            pass
        if confirmer and not question_dialog(
                self.gui, 'Restaurer la configuration ?',
                '<p>' + '<br>'.join(html.escape(x) for x in lignes) + '</p><p>Source : ' + html.escape(dossier) + '</p>'
                '<p>Calibre va se fermer, restaurer ces fichiers, puis se rouvrir. Continuer ?</p>', det_msg=details):
            return
        # le petit programme externe est extrait du module, puis lancé avec le Python de Calibre
        # (pas dans le dossier temporaire de Calibre : il est effacé quand Calibre se ferme)
        travail_dir = tempfile.mkdtemp(prefix='sauvegarder_restauration_',
                                       dir=os.environ.get('TEMP') or os.path.dirname(os.path.abspath(config_dir)))
        for nom, contenu in get_resources(['restauration_externe.py', 'logique.py']).items():  # noqa: F821
            with open(os.path.join(travail_dir, nom), 'wb') as f:
                f.write(contenu)
        binaires = os.path.dirname(os.path.abspath(sys.executable))
        horodatage = datetime.datetime.now().strftime('%Y-%m-%d_%Hh%Mm%S')
        travail = {
            'pid': os.getpid(), 'source': dossier, 'config_dir': config_dir, 'fichiers': fichiers,
            'securite': os.path.join(os.path.dirname(os.path.abspath(config_dir)), 'calibre_avant_restauration_' + horodatage),
            'rapport': RAPPORT_RESTAURATION, 'calibre_exe': os.path.join(binaires, 'calibre.exe'),
        }
        chemin_travail = os.path.join(travail_dir, 'travail.json')
        with open(chemin_travail, 'w', encoding='utf-8') as f:
            json.dump(travail, f, indent=1, ensure_ascii=False)
        subprocess.Popen([os.path.join(binaires, 'calibre-debug.exe'), '-e',
                          os.path.join(travail_dir, 'restauration_externe.py'), chemin_travail],
                         creationflags=subprocess.CREATE_NEW_CONSOLE | subprocess.CREATE_NEW_PROCESS_GROUP, close_fds=True)
        self.gui.quit(confirm_quit=False)

    # --------------------------------------------------------------- travail

    def lancer(self, sorte, disques, *args):
        simulation = self.simulation
        journal = []
        if sorte == 'config':
            titre = 'Export de la configuration'
            travail = partial(self.travail_config, disques, simulation, journal)
        else:
            titre = 'Export de toutes les données'
            travail = partial(self.travail_export, disques, simulation, journal, self.gui.current_db,
                              bool(prefs['verification_approfondie']))
        if simulation:
            titre += ' (simulation)'
        d = Progression(titre, travail, self.gui)
        d.exec()
        self.afficher_resume(sorte, simulation, d.resultats, d.erreur, journal)

    @staticmethod
    def travail_config(disques, simulation, journal, abort, p_global, p_etape, p_courant):
        nb, octets = logique.taille_dossier(config_dir, exclure_premier_niveau=('caches',))
        journal.append(f'Source : {config_dir} sans le dossier caches ({nb} fichiers, {logique.format_taille(octets)})')

        def remplir(tmp, disque):
            p_etape('Copie')
            return logique.copier_config(config_dir, tmp, abort=abort, progress=p_courant)

        def verifier(tmp, infos):
            p_etape('Vérification')
            for rel in infos['ignores']:
                journal.append(f'Fichier temporaire ignoré (disparu pendant la copie) : {rel}')
            return logique.verifier_copie(tmp, infos)

        return logique.lancer_sur_disques(disques, 'config', remplir, verifier, besoin_octets=octets,
                                          simulation=simulation, abort=abort, progress=p_global, journal=journal.append)

    @staticmethod
    def travail_export(disques, simulation, journal, db, approfondie, abort, p_global, p_etape, p_courant):
        p_global('Préparation : calcul de la taille à exporter…', 0, len(disques))
        try:
            bibliotheques = export_calibre.bibliotheques_connues()
            besoin = export_calibre.taille_estimee(bibliotheques)
        except export_calibre.ApiCalibreChangee as e:
            return [{'disque': d['nom'], 'base': d['dossier'], 'statut': 'erreur', 'message': str(e), 'detail': '',
                     'supprimees': [], 'avertissements': [], 'octets': 0, 'nb_fichiers': 0, 'duree': 0,
                     'remplacee': False, 'dossier': '', 'api_changee': True} for d in disques]
        for b in bibliotheques:
            journal.append(f'Bibliothèque exportée : {b}')
        journal.append(f'Configuration exportée : {config_dir}')
        journal.append(f'Taille estimée : {logique.format_taille(besoin)}')

        def remplir(tmp, disque):
            return export_calibre.exporter(tmp, bibliotheques, db, abort,
                                           progress1=lambda msg, i, total: p_etape(f'Export, étape {min(i + 1, total)} sur {total}'),
                                           progress2=p_courant)

        def verifier(tmp, infos):
            p_etape('Vérification')
            p_courant('', 0, 0)
            v = logique.verifier_export(tmp, approfondi=approfondie, bibliotheques_attendues=infos['bibliotheques'],
                                        abort=abort, progress=p_courant)
            journal.append(f'Export vérifié : {v["nb_fichiers"]} parties, {v["nb_fichiers_index"]} fichiers dans l\'index'
                           + (', relecture complète faite.' if approfondie else '.'))
            return v

        return logique.lancer_sur_disques(disques, 'export', remplir, verifier, besoin_octets=besoin,
                                          simulation=simulation, abort=abort, progress=p_global, journal=journal.append)

    # ---------------------------------------------------------------- résumé

    def afficher_resume(self, sorte, simulation, resultats, erreur, journal):
        if resultats is None:
            return error_dialog(self.gui, NOM, 'Erreur inattendue pendant la sauvegarde. Rien n\'a été supprimé.',
                                det_msg=(erreur or '') + '\n' + '\n'.join(journal), show=True)
        niveau, titre, lignes = logique.texte_resume(resultats, sorte, simulation)
        if sorte == 'config' and not simulation and niveau != 'erreur':
            lignes.append('À savoir : vos réglages sont bien dans la copie. Seule la disposition des fenêtres '
                          '(taille, largeur des colonnes), que Calibre peut n\'enregistrer qu\'en se fermant, '
                          'peut dater de la session précédente.')
        msg = '<p>' + '</p><p>'.join(html.escape(x) for x in lignes) + '</p>'
        details = '\n'.join(journal)
        for r in resultats:
            if r.get('detail'):
                details += f'\n\n--- Détail de l\'erreur sur {r["disque"]} ---\n{r["detail"]}'
        {'ok': info_dialog, 'attention': warning_dialog, 'erreur': error_dialog}[niveau](
            self.gui, titre, msg, det_msg=details, show=True)
        if any(r.get('api_changee') for r in resultats):
            if question_dialog(self.gui, NOM,
                               '<p>L\'export direct ne fonctionne pas avec cette version de Calibre '
                               '(ses fonctions internes ont changé).</p>'
                               '<p>Ouvrir l\'écran « Exporter/importer toutes les données de Calibre » à la place ? '
                               'Il faudra y choisir vous-même un dossier vide.</p>'):
                try:
                    self.gui.iactions['Choose Library'].exim_data()
                except Exception:
                    error_dialog(self.gui, NOM, 'Impossible d\'ouvrir l\'écran d\'export de Calibre. Passez par le bouton '
                                 'de la bibliothèque → « Exporter/importer toutes les données de Calibre ».',
                                 det_msg=traceback.format_exc(), show=True)
