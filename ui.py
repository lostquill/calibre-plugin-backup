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

from calibre_plugins.calibre_backup import calibre_export, logic
from calibre_plugins.calibre_backup.config import configured_drives, prefs

# Nom de l'action : Calibre s'en sert pour placer le bouton dans les barres d'outils, ne pas le changer.
NAME = 'Sauvegarder'
# compte rendu laissé par restore_helper.py, affiché au démarrage suivant de Calibre
RESTORE_REPORT = os.path.join(config_dir, 'plugins', 'Sauvegarder_restore_report.json')


class ProgressDialog(QDialog):
    '''Fenêtre « travail en cours » : le travail tourne dans un fil à part,
    l'interface reste vivante, le bouton Annuler demande l'arrêt.'''

    sig_overall = pyqtSignal(object, object, object)
    sig_step = pyqtSignal(object)
    sig_current = pyqtSignal(object, object, object)
    sig_done = pyqtSignal()

    def __init__(self, title, job, parent=None):
        QDialog.__init__(self, parent)
        self.setWindowTitle('Sauvegarde en cours…')
        self.job = job
        self.abort = Event()
        self.results, self.error = None, None
        self.is_done = False

        l = QGridLayout(self)
        l.addWidget(QLabel('<h2>' + html.escape(title)), 0, 0, 1, -1)
        l.addWidget(QLabel('Disques :'), 1, 0)
        self.overall_bar = QProgressBar(self)
        self.overall_bar.setMinimumWidth(480)
        self.overall_bar.setRange(0, 0)
        l.addWidget(self.overall_bar, 1, 1)
        self.overall_msg = QLabel(self)
        l.addWidget(self.overall_msg, 2, 1)
        l.addWidget(QLabel('En cours :'), 3, 0)
        self.current_bar = QProgressBar(self)
        self.current_bar.setRange(0, 0)
        l.addWidget(self.current_bar, 3, 1)
        self.current_msg = QLabel(self)
        self.current_msg.setMaximumWidth(480)
        l.addWidget(self.current_msg, 4, 1)
        self.bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Cancel, self)
        self.bb.button(QDialogButtonBox.StandardButton.Cancel).setText('Annuler')
        self.bb.rejected.connect(self.reject)
        l.addWidget(self.bb, 5, 0, 1, -1)

        q = Qt.ConnectionType.QueuedConnection
        self.sig_overall.connect(self.update_overall, type=q)
        self.sig_step.connect(self.update_step, type=q)
        self.sig_current.connect(self.update_current, type=q)
        self.sig_done.connect(self.finish, type=q)
        self.step = ''
        t = Thread(name='SauvegarderWorker', target=self.run, daemon=True)
        t.start()

    def update_overall(self, msg, i, total):
        self.overall_bar.setRange(0, max(1, total))
        self.overall_bar.setValue(i)
        self.overall_msg.setText(str(msg))
        self.step = ''
        self.current_bar.setRange(0, 0)
        self.current_msg.setText('')

    def update_step(self, msg):
        self.step = str(msg)
        self.current_msg.setText(self.step)

    def update_current(self, msg, i, total):
        msg = str(msg or '')
        if msg.endswith('.db'):
            # copie d'une base de données de Calibre (full-text-search.db fait plus de 2 Go) :
            # Calibre ne donne aucune progression pendant cette copie, et Annuler n'agit qu'après
            self.current_bar.setRange(0, 0)
            msg = f'copie de {msg} (peut durer plusieurs minutes, sans progression affichée)'
        else:
            self.current_bar.setRange(0, max(1, int(total)))
            self.current_bar.setValue(int(i))
        text = ' : '.join(x for x in (self.step, msg) if x)
        self.current_msg.setText(self.current_msg.fontMetrics().elidedText(text, Qt.TextElideMode.ElideMiddle, 470))

    def reject(self):
        # Annuler (ou fermer la fenêtre) : on demande l'arrêt et on attend la fin propre du travail
        if self.is_done:
            return QDialog.reject(self)
        self.abort.set()
        self.bb.button(QDialogButtonBox.StandardButton.Cancel).setEnabled(False)
        self.overall_msg.setText('Annulation demandée : elle prendra effet à la fin de l\'opération en cours, merci de patienter…')

    def run(self):
        try:
            self.results = self.job(self.abort, self.sig_overall.emit, self.sig_step.emit, self.sig_current.emit)
        except Exception:
            self.error = traceback.format_exc()
        self.sig_done.emit()

    def finish(self):
        self.is_done = True
        self.accept()


class BackupAction(InterfaceAction):

    name = NAME
    action_spec = (NAME, None, 'Sauvegarder la bibliothèque et la configuration de Calibre sur les disques externes', None)
    popup_type = QToolButton.ToolButtonPopupMode.InstantPopup
    action_type = 'global'
    dont_add_to = frozenset(('context-menu', 'context-menu-device', 'context-menu-cover-browser'))

    def genesis(self):
        self.dry_run = False   # jamais mémorisé : revient à « non » à chaque démarrage de Calibre
        self.qaction.setIcon(get_icons('images/icon.png', NAME))  # noqa: F821 (fourni par Calibre)
        self.menu = QMenu(self.gui)
        self.qaction.setMenu(self.menu)
        self.menu.aboutToShow.connect(self.build_menu)
        self.build_menu()

    # ------------------------------------------------------------------ menu

    def build_menu(self):
        m = self.menu
        m.clear()
        drives = configured_drives()
        if not drives:
            m.addAction('Aucun disque configuré : ouvrir les réglages…', self.open_settings)
            return
        mounted = [logic.is_mounted(d['folder']) for d in drives]
        for kind, title in (('export', 'Exporter toutes les données'), ('config', 'Exporter la configuration')):
            if len(drives) == 1:
                d = drives[0]
                text = f'{title} ({d["name"]})' if mounted[0] else f'{title} ({d["name"]} : non monté)'
                a = m.addAction(text, partial(self.start, kind, [d]))
                a.setEnabled(mounted[0])
                continue
            sm = m.addMenu(title)
            names = ' + '.join(d['name'] for d in drives)
            missing = [d['name'] for d, ok in zip(drives, mounted) if not ok]
            if missing:
                names += ' (' + ', '.join(missing) + (' : non monté)' if len(missing) == 1 else ' : non montés)')
            a = sm.addAction(names, partial(self.start, kind, list(drives)))
            a.setEnabled(any(mounted))
            for d, ok in zip(drives, mounted):
                a = sm.addAction(f'{d["name"]} seulement' + ('' if ok else ' (non monté)'), partial(self.start, kind, [d]))
                a.setEnabled(ok)
        a = m.addAction('Restaurer la configuration…', self.choose_restore)
        a.setEnabled(any(mounted))
        m.addSeparator()
        a = m.addAction('Mode simulation (ne rien écrire)')
        a.setCheckable(True)
        a.setChecked(self.dry_run)
        a.setToolTip('Affiche ce qui serait copié et supprimé, sans rien écrire.')
        a.toggled.connect(self.toggle_dry_run)
        m.addAction('Réglages…', self.open_settings)

    def toggle_dry_run(self, checked):
        self.dry_run = bool(checked)

    def open_settings(self):
        self.interface_action_base_plugin.do_user_config(self.gui)

    # ---------------------------------------------------------- restauration

    def initialization_complete(self):
        if os.path.exists(RESTORE_REPORT):
            QTimer.singleShot(1500, self.show_restore_report)

    def show_restore_report(self):
        try:
            with open(RESTORE_REPORT, encoding='utf-8') as f:
                r = json.load(f)
            os.remove(RESTORE_REPORT)
        except (OSError, ValueError):
            return
        details = '\n'.join(r.get('log', [])) + '\n' + r.get('detail', '')
        if r.get('ok'):
            info_dialog(self.gui, 'Configuration restaurée',
                        '<p>' + html.escape(r['message']) + '</p><p>Source : ' + html.escape(r['source']) + '</p>'
                        '<p>La configuration d\'avant a été gardée dans :<br>' + html.escape(r.get('safety_dir', '')) + '</p>'
                        '<p>Si tout va bien, vous pourrez supprimer ce dossier plus tard.</p>',
                        det_msg=details, show=True)
        else:
            error_dialog(self.gui, 'Restauration de la configuration : échec',
                         '<p>' + html.escape(r.get('message', '')) + '</p>', det_msg=details, show=True)

    def choose_restore(self, *args):
        from calibre_plugins.calibre_backup.restore_dialog import RestoreDialog
        available = logic.available_config_backups(configured_drives())
        if not available:
            return error_dialog(self.gui, NAME, 'Aucune sauvegarde de configuration trouvée sur les disques montés '
                                f'(dossier {logic.CONFIG_SUBDIR}).', show=True)
        d = RestoreDialog(available, self.dry_run, self.gui)
        if d.exec() == QDialog.DialogCode.Accepted:
            self.start_restore(d.folder(), d.categories())

    def start_restore(self, folder, categories, confirm=True):
        try:
            plan = logic.restore_plan(folder, categories)
        except logic.BackupError as e:
            return error_dialog(self.gui, NAME, str(e), show=True)
        files = [rel for c in categories for rel in plan.get(c, [])]
        titles = dict(logic.CATEGORIES)
        lines = [f'{titles[c]} : {len(plan[c])} fichier(s)' for c in categories]
        details = '\n'.join(files)
        if self.dry_run:
            return info_dialog(self.gui, 'SIMULATION : rien n\'a été modifié',
                               '<p>Seraient recopiés depuis ' + html.escape(folder) + ' :</p><p>'
                               + '<br>'.join(html.escape(x) for x in lines) + '</p>', det_msg=details, show=True)
        if not files:
            return error_dialog(self.gui, NAME, 'Rien à restaurer avec ces choix.', show=True)
        try:
            if self.gui.job_manager.has_jobs():
                return error_dialog(self.gui, NAME, 'Des tâches sont en cours dans Calibre (voir « Tâches » en bas à droite). '
                                    'Attendez leur fin puis recommencez.', show=True)
        except AttributeError:
            pass
        if confirm and not question_dialog(
                self.gui, 'Restaurer la configuration ?',
                '<p>' + '<br>'.join(html.escape(x) for x in lines) + '</p><p>Source : ' + html.escape(folder) + '</p>'
                '<p>Calibre va se fermer, restaurer ces fichiers, puis se rouvrir. Continuer ?</p>', det_msg=details):
            return
        # le petit programme externe est extrait du module, puis lancé avec le Python de Calibre
        # (pas dans le dossier temporaire de Calibre : il est effacé quand Calibre se ferme)
        job_dir = tempfile.mkdtemp(prefix='sauvegarder_restore_',
                                   dir=os.environ.get('TEMP') or os.path.dirname(os.path.abspath(config_dir)))
        for name, content in get_resources(['restore_helper.py', 'logic.py']).items():  # noqa: F821
            with open(os.path.join(job_dir, name), 'wb') as f:
                f.write(content)
        bin_dir = os.path.dirname(os.path.abspath(sys.executable))
        timestamp = datetime.datetime.now().strftime('%Y-%m-%d_%Hh%Mm%S')
        job = {
            'pid': os.getpid(), 'source': folder, 'config_dir': config_dir, 'files': files,
            # nom de dossier documenté dans le README : ne pas le changer
            'safety_dir': os.path.join(os.path.dirname(os.path.abspath(config_dir)), 'calibre_avant_restauration_' + timestamp),
            'report': RESTORE_REPORT, 'calibre_exe': os.path.join(bin_dir, 'calibre.exe'),
        }
        job_path = os.path.join(job_dir, 'job.json')
        with open(job_path, 'w', encoding='utf-8') as f:
            json.dump(job, f, indent=1, ensure_ascii=False)
        subprocess.Popen([os.path.join(bin_dir, 'calibre-debug.exe'), '-e',
                          os.path.join(job_dir, 'restore_helper.py'), job_path],
                         creationflags=subprocess.CREATE_NEW_CONSOLE | subprocess.CREATE_NEW_PROCESS_GROUP, close_fds=True)
        self.gui.quit(confirm_quit=False)

    # --------------------------------------------------------------- travail

    def start(self, kind, drives, *args):
        dry_run = self.dry_run
        log = []
        if kind == 'config':
            title = 'Export de la configuration'
            job = partial(self.config_job, drives, dry_run, log)
        else:
            title = 'Export de toutes les données'
            job = partial(self.export_job, drives, dry_run, log, self.gui.current_db,
                          bool(prefs['deep_verification']))
        if dry_run:
            title += ' (simulation)'
        d = ProgressDialog(title, job, self.gui)
        d.exec()
        self.show_summary(kind, dry_run, d.results, d.error, log)

    @staticmethod
    def config_job(drives, dry_run, log, abort, p_overall, p_step, p_current):
        count, size = logic.folder_size(config_dir, exclude_top_level=('caches',))
        log.append(f'Source : {config_dir} sans le dossier caches ({count} fichiers, {logic.format_size(size)})')

        def fill(tmp, drive):
            p_step('Copie')
            return logic.copy_config(config_dir, tmp, abort=abort, progress=p_current)

        def verify(tmp, info):
            p_step('Vérification')
            for rel in info['skipped']:
                log.append(f'Fichier temporaire ignoré (disparu pendant la copie) : {rel}')
            return logic.verify_copy(tmp, info)

        return logic.run_on_drives(drives, 'config', fill, verify, needed_bytes=size,
                                   dry_run=dry_run, abort=abort, progress=p_overall, log=log.append)

    @staticmethod
    def export_job(drives, dry_run, log, db, deep, abort, p_overall, p_step, p_current):
        p_overall('Préparation : calcul de la taille à exporter…', 0, len(drives))
        try:
            libraries = calibre_export.known_libraries()
            needed = calibre_export.estimated_size(libraries)
        except calibre_export.CalibreApiChanged as e:
            return [{'drive': d['name'], 'base': d['folder'], 'status': 'error', 'message': str(e), 'detail': '',
                     'deleted': [], 'warnings': [], 'bytes': 0, 'file_count': 0, 'duration': 0,
                     'replaced': False, 'folder': '', 'api_changed': True} for d in drives]
        for lib in libraries:
            log.append(f'Bibliothèque exportée : {lib}')
        log.append(f'Configuration exportée : {config_dir}')
        log.append(f'Taille estimée : {logic.format_size(needed)}')

        def fill(tmp, drive):
            return calibre_export.export(tmp, libraries, db, abort,
                                         progress1=lambda msg, i, total: p_step(f'Export, étape {min(i + 1, total)} sur {total}'),
                                         progress2=p_current)

        def verify(tmp, info):
            p_step('Vérification')
            p_current('', 0, 0)
            v = logic.verify_export(tmp, deep=deep, expected_libraries=info['libraries'],
                                    abort=abort, progress=p_current)
            log.append(f'Export vérifié : {v["file_count"]} parties, {v["index_file_count"]} fichiers dans l\'index'
                       + (', relecture complète faite.' if deep else '.'))
            return v

        return logic.run_on_drives(drives, 'export', fill, verify, needed_bytes=needed,
                                   dry_run=dry_run, abort=abort, progress=p_overall, log=log.append)

    # ---------------------------------------------------------------- résumé

    def show_summary(self, kind, dry_run, results, error, log):
        if results is None:
            return error_dialog(self.gui, NAME, 'Erreur inattendue pendant la sauvegarde. Rien n\'a été supprimé.',
                                det_msg=(error or '') + '\n' + '\n'.join(log), show=True)
        level, title, lines = logic.summary_text(results, kind, dry_run)
        if kind == 'config' and not dry_run and level != 'error':
            lines.append('À savoir : vos réglages sont bien dans la copie. Seule la disposition des fenêtres '
                         '(taille, largeur des colonnes), que Calibre peut n\'enregistrer qu\'en se fermant, '
                         'peut dater de la session précédente.')
        msg = '<p>' + '</p><p>'.join(html.escape(x) for x in lines) + '</p>'
        details = '\n'.join(log)
        for r in results:
            if r.get('detail'):
                details += f'\n\n--- Détail de l\'erreur sur {r["drive"]} ---\n{r["detail"]}'
        {'ok': info_dialog, 'warning': warning_dialog, 'error': error_dialog}[level](
            self.gui, title, msg, det_msg=details, show=True)
        if any(r.get('api_changed') for r in results):
            if question_dialog(self.gui, NAME,
                               '<p>L\'export direct ne fonctionne pas avec cette version de Calibre '
                               '(ses fonctions internes ont changé).</p>'
                               '<p>Ouvrir l\'écran « Exporter/importer toutes les données de Calibre » à la place ? '
                               'Il faudra y choisir vous-même un dossier vide.</p>'):
                try:
                    self.gui.iactions['Choose Library'].exim_data()
                except Exception:
                    error_dialog(self.gui, NAME, 'Impossible d\'ouvrir l\'écran d\'export de Calibre. Passez par le bouton '
                                 'de la bibliothèque → « Exporter/importer toutes les données de Calibre ».',
                                 det_msg=traceback.format_exc(), show=True)
