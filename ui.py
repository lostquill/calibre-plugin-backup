#!/usr/bin/env python
# « Sauvegarder » plugin: toolbar button, menu, progress window, summary.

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
from calibre.gui2 import choose_dir, error_dialog, info_dialog, question_dialog, warning_dialog
from calibre.gui2.actions import InterfaceAction
from qt.core import QDialog, QDialogButtonBox, QGridLayout, QLabel, QMenu, QProgressBar, Qt, QTimer, QToolButton, pyqtSignal

from calibre_plugins.calibre_backup import calibre_export, logic
from calibre_plugins.calibre_backup import config as cfg
from calibre_plugins.calibre_backup.config import prefs

# Action name: Calibre uses it to place the button in toolbars, do not change it.
NAME = 'Sauvegarder'
# report left by restore_helper.py, shown at Calibre's next startup
RESTORE_REPORT = os.path.join(config_dir, 'plugins', 'Sauvegarder_restore_report.json')


class ProgressDialog(QDialog):
    '''"Work in progress" window: the job runs in a separate thread,
    the interface stays responsive, the Cancel button requests a stop.'''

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
        l.addWidget(QLabel('Destinations :'), 1, 0)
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
            # copy of a Calibre database (full-text-search.db is over 2 GB):
            # Calibre reports no progress during this copy, and Cancel only takes effect afterwards
            self.current_bar.setRange(0, 0)
            msg = f'copie de {msg} (peut durer plusieurs minutes, sans progression affichée)'
        else:
            self.current_bar.setRange(0, max(1, int(total)))
            self.current_bar.setValue(int(i))
        text = ' : '.join(x for x in (self.step, msg) if x)
        self.current_msg.setText(self.current_msg.fontMetrics().elidedText(text, Qt.TextElideMode.ElideMiddle, 470))

    def reject(self):
        # Cancel (or closing the window): request a stop and wait for the job to end cleanly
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
    action_spec = (NAME, None, 'Sauvegarder la configuration et la bibliothèque de Calibre', None)
    popup_type = QToolButton.ToolButtonPopupMode.InstantPopup
    action_type = 'global'
    dont_add_to = frozenset(('context-menu', 'context-menu-device', 'context-menu-cover-browser'))

    def genesis(self):
        self.dry_run = False   # never saved: back to off at every Calibre startup
        self.qaction.setIcon(get_icons('images/icon.png', NAME))  # noqa: F821 (provided by Calibre)
        self.menu = QMenu(self.gui)
        self.qaction.setMenu(self.menu)
        self.menu.aboutToShow.connect(self.build_menu)
        cfg.select_startup_place()
        self.build_menu()

    # ------------------------------------------------------------------ menu

    @staticmethod
    def menu_label(d, state):
        text = f'{d["name"]} — {d["folder"]}'
        if state == logic.NO_DRIVE:
            text += ' (non monté)'
        elif state == logic.MISSING:
            text += ' (dossier absent, sera créé)'
        return text

    def build_menu(self):
        m = self.menu
        m.clear()
        m.addAction('Sauvegarde de la configuration…', partial(self.choose_backup, logic.CONFIG))
        m.addAction('Sauvegarde complète (avec les livres)…', partial(self.choose_backup, logic.COMPLETE))
        r = m.addMenu('Restaurer')
        r.addAction('La base de la bibliothèque (tags, séries…)…', self.restore_database)
        r.addAction('Les réglages de Calibre…', self.restore_settings)
        r.addAction('Tout (import complet de Calibre)…', self.restore_everything)
        m.addSeparator()
        main = cfg.main_settings()
        active = main['places'][main['active']]
        title = f'Destination : {active["name"]}' if active['folder'] else 'Destination principale'
        self.build_main_place_menu(m.addMenu(title))
        a = m.addAction('Mode simulation (ne rien écrire)')
        a.setCheckable(True)
        a.setChecked(self.dry_run)
        a.setToolTip('Affiche ce qui serait copié et supprimé, sans rien écrire.')
        a.toggled.connect(self.toggle_dry_run)
        m.addAction('Réglages…', self.open_settings)

    def build_main_place_menu(self, sm):
        main = cfg.main_settings()
        for kind in (logic.EXTERNAL, logic.LOCAL):
            p = main['places'][kind]
            title = cfg.PLACE_TITLES[kind]
            if p['folder']:
                label = self.menu_label(p, logic.folder_state(p['folder']))
                if (p['name'] or title) == title:
                    label = label[len(p['name'] or ''):].lstrip()   # « Dossier local — C:\… », not twice the same name
                    text = f'{title} {label}'
                else:
                    text = f'{title} : {label}'
            else:
                text = f'{title} : pas encore choisi…'
            a = sm.addAction(text, partial(self.switch_main_place, kind))
            a.setCheckable(True)
            a.setChecked(kind == main['active'])
        sm.addSeparator()
        sm.addAction('Choisir un autre dossier…', partial(self.switch_main_place, None))

    def switch_main_place(self, kind, *args):
        main = cfg.main_settings()
        if kind is None or not main['places'][kind]['folder']:
            d = choose_dir(self.gui, 'sauvegarder-dossier-disque-1',
                           'Dossier de base de la destination principale (disque externe ou dossier de cet ordinateur)')
            if not d or not self.accept_onedrive(d):
                return
            cfg.remember_folder(main, d)
            cfg.save_main_settings(main)
        else:
            cfg.set_active_place(kind)

    def toggle_dry_run(self, checked):
        self.dry_run = bool(checked)

    def open_settings(self):
        self.interface_action_base_plugin.do_user_config(self.gui)

    def accept_onedrive(self, folder):
        if not logic.in_onedrive(folder):
            return True
        return question_dialog(self.gui, 'Dossier dans OneDrive',
                               '<p>' + html.escape(logic.ONEDRIVE_WARNING) + '</p><p>Utiliser ce dossier quand même ?</p>')

    def current_library_path(self):
        try:
            return self.gui.current_db.library_path
        except AttributeError:
            return ''

    def jobs_running(self):
        try:
            if self.gui.job_manager.has_jobs():
                error_dialog(self.gui, NAME, 'Des tâches sont en cours dans Calibre (voir « Tâches » en bas à droite). '
                             'Attendez leur fin puis recommencez.', show=True)
                return True
        except AttributeError:
            pass
        return False

    # --------------------------------------------------------------- backup

    def choose_backup(self, kind, *args):
        from calibre_plugins.calibre_backup.backup_dialog import BackupDialog
        d = BackupDialog(kind, self.dry_run, self.gui)
        if d.exec() == QDialog.DialogCode.Accepted:
            self.start(kind, d.targets(), d.contents())

    def confirm_missing_folders(self, drives):
        '''Asks before creating base folders that are missing on a drive that is there.
        Returns the drives, each with 'create' set; None if the user cancelled.'''
        drives = [dict(d) for d in drives]
        missing = [d for d in drives if logic.folder_state(d['folder']) == logic.MISSING]
        if missing and not self.dry_run:
            lines = '<br>'.join(html.escape(f'{d["name"]} : {d["folder"]}') for d in missing)
            if not question_dialog(self.gui, 'Créer le dossier ?',
                                   '<p>Ce dossier de base n\'existe pas encore (le lecteur est bien présent) :</p>'
                                   f'<p>{lines}</p><p>Le créer pour y faire la sauvegarde ?</p>'):
                if len(missing) == len(drives):
                    return None
                return drives   # the other destinations go ahead, the summary lists this one
        for d in missing:
            d['create'] = True
        return drives

    def description(self):
        '''Fields written into every sauvegarde.json.'''
        from calibre.constants import numeric_version
        return {'library_path': self.current_library_path(),
                'calibre_version': '.'.join(map(str, numeric_version)),
                'plugin_version': '.'.join(map(str, self.interface_action_base_plugin.version))}

    def start(self, kind, drives, contents=()):
        drives = self.confirm_missing_folders(drives)
        if drives is None:
            return
        dry_run = self.dry_run
        log = []
        if kind == logic.CONFIG:
            contents = logic.normalize_contents(contents)
            title = logic.kind_title(kind, contents)
            db = None
            if logic.DATABASE in contents:
                try:
                    db = self.gui.current_db.new_api
                except AttributeError:
                    return error_dialog(self.gui, NAME, 'Aucune bibliothèque ouverte : la base ne peut pas être copiée.',
                                        show=True)
            job = partial(self.config_job, drives, dry_run, log, contents, db, self.current_library_path(),
                          self.description())
        else:
            title = logic.kind_title(kind)
            job = partial(self.export_job, drives, dry_run, log, self.gui.current_db,
                          bool(prefs['deep_verification']), self.description())
        if dry_run:
            title += ' (simulation)'
        d = ProgressDialog(title, job, self.gui)
        d.exec()
        self.show_summary(kind, contents, dry_run, d.results, d.error, log)

    @staticmethod
    def config_job(drives, dry_run, log, contents, db, library_path, description,
                   abort, p_overall, p_step, p_current):
        needed = 0
        if logic.SETTINGS in contents:
            count, size = logic.folder_size(config_dir, exclude_top_level=('caches',))
            needed += size
            log.append(f'Réglages : {config_dir} sans le dossier caches ({count} fichiers, {logic.format_size(size)})')
        if logic.DATABASE in contents:
            db_file = os.path.join(library_path, logic.LIBRARY_DB_NAME)
            try:
                needed += os.path.getsize(db_file)
            except OSError:
                pass
            log.append(f'Base de la bibliothèque : {db_file}')

        def backup_db(path):
            # same call as Calibre's own export: safe while Calibre writes to the library
            with db.write_lock:
                db.backend.backup_database(path)

        def fill(tmp, drive):
            info = {}
            if logic.SETTINGS in contents:
                p_step('Copie des réglages')
                info['settings'] = logic.copy_config(config_dir, os.path.join(tmp, logic.SETTINGS_DIR),
                                                     abort=abort, progress=p_current)
            if logic.DATABASE in contents:
                if abort.is_set():
                    raise logic.Cancelled()
                p_step('Copie de la base de la bibliothèque')
                p_current(logic.LIBRARY_DB_NAME, 0, 0)
                info['database'] = logic.copy_library_db(os.path.join(tmp, logic.DATABASE_DIR), backup_db)
            return info

        def verify(tmp, info):
            p_step('Vérification')
            for rel in info.get('settings', {}).get('skipped', []):
                log.append(f'Fichier temporaire ignoré (disparu pendant la copie) : {rel}')
            return logic.verify_config_backup(tmp, info)

        return logic.run_on_drives(drives, logic.CONFIG, fill, verify, contents=contents, description=description,
                                   needed_bytes=needed, dry_run=dry_run, abort=abort, progress=p_overall,
                                   log=log.append)

    @staticmethod
    def export_job(drives, dry_run, log, db, deep, description, abort, p_overall, p_step, p_current):
        p_overall('Préparation : calcul de la taille à exporter…', 0, len(drives))
        try:
            libraries = calibre_export.known_libraries()
            needed = calibre_export.estimated_size(libraries)
        except calibre_export.CalibreApiChanged as e:
            return [{'drive': d['name'], 'base': d['folder'], 'status': 'error', 'message': str(e), 'detail': '',
                     'deleted': [], 'warnings': [], 'bytes': 0, 'file_count': 0, 'duration': 0,
                     'folder': '', 'created_base': False, 'api_changed': True} for d in drives]
        for lib in libraries:
            log.append(f'Bibliothèque exportée : {lib}')
        log.append(f'Configuration exportée : {config_dir}')
        log.append(f'Taille estimée : {logic.format_size(needed)}')
        description = dict(description, libraries=sorted(libraries))

        def fill(tmp, drive):
            data = os.path.join(tmp, logic.CALIBRE_DATA_DIR)
            os.mkdir(data)
            return calibre_export.export(data, libraries, db, abort,
                                         progress1=lambda msg, i, total: p_step(f'Export, étape {min(i + 1, total)} sur {total}'),
                                         progress2=p_current)

        def verify(tmp, info):
            p_step('Vérification')
            p_current('', 0, 0)
            v = logic.verify_export(os.path.join(tmp, logic.CALIBRE_DATA_DIR), deep=deep,
                                    expected_libraries=info['libraries'], abort=abort, progress=p_current)
            log.append(f'Export vérifié : {v["file_count"]} parties, {v["index_file_count"]} fichiers dans l\'index'
                       + (', relecture complète faite.' if deep else '.'))
            return v

        return logic.run_on_drives(drives, logic.COMPLETE, fill, verify, description=description,
                                   needed_bytes=needed, dry_run=dry_run, abort=abort, progress=p_overall,
                                   log=log.append)

    # --------------------------------------------------------------- summary

    def show_summary(self, kind, contents, dry_run, results, error, log):
        if results is None:
            return error_dialog(self.gui, NAME, 'Erreur inattendue pendant la sauvegarde. Rien n\'a été supprimé.',
                                det_msg=(error or '') + '\n' + '\n'.join(log), show=True)
        level, title, lines = logic.summary_text(results, kind, contents, dry_run)
        if kind == logic.CONFIG and logic.SETTINGS in contents and not dry_run and level != 'error':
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

    # --------------------------------------------------------------- restore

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
            before = 'La configuration et la base d\'avant ont' if r.get('library_db') and r.get('file_count') else (
                'La base d\'avant a' if r.get('library_db') else 'La configuration d\'avant a')
            info_dialog(self.gui, 'Restauration terminée',
                        '<p>' + html.escape(r['message']) + '</p><p>Source : ' + html.escape(r['source']) + '</p>'
                        f'<p>{before} été gardée(s) dans :<br>' + html.escape(r.get('safety_dir', '')) + '</p>'
                        '<p>Si tout va bien, vous pourrez supprimer ce dossier plus tard.</p>',
                        det_msg=details, show=True)
        else:
            error_dialog(self.gui, 'Restauration : échec',
                         '<p>' + html.escape(r.get('message', '')) + '</p>', det_msg=details, show=True)

    def restore_settings(self, *args):
        from calibre_plugins.calibre_backup.restore_dialog import SettingsRestoreDialog
        d = SettingsRestoreDialog(logic.available_backups(cfg.restore_places(), 'settings'), self.dry_run, self.gui)
        if d.exec() == QDialog.DialogCode.Accepted:
            e = d.entry()
            self.start_restore(e, categories=d.categories())

    def restore_database(self, *args):
        from calibre_plugins.calibre_backup.restore_dialog import DatabaseRestoreDialog
        d = DatabaseRestoreDialog(logic.available_backups(cfg.restore_places(), 'database'), self.dry_run,
                                  self.current_library_path(), self.gui)
        if d.exec() == QDialog.DialogCode.Accepted:
            self.start_restore(d.entry(), library_db=True)

    def restore_everything(self, *args):
        '''Calibre's own "Import previously exported data" screen (same as Calibre's
        "Export/import all calibre data" → import), for the calibre-data folder of a full backup.'''
        if self.jobs_running():
            return
        found = logic.available_backups(cfg.restore_places(), 'complete')
        latest = ('<p>La plus récente trouvée :<br><b>' + html.escape(found[0]['calibre_data']) + '</b></p>') if found else ''
        if not question_dialog(
                self.gui, 'Tout restaurer',
                '<p>L\'écran d\'import de Calibre va s\'ouvrir. Choisissez-y le dossier '
                f'<b>{logic.CALIBRE_DATA_DIR}</b> d\'une sauvegarde complète '
                f'({logic.COMPLETE_ROOT}\\AAAA-MM-JJ_HHMMSS\\{logic.CALIBRE_DATA_DIR}).</p>' + latest +
                '<p>L\'import remplace <b>toute</b> la configuration et recrée les bibliothèques de l\'export. '
                'Pour ne reprendre que la base ou les réglages, utilisez plutôt les autres choix de « Restaurer ».</p>'
                '<p>Continuer ?</p>'):
            return
        try:
            # same steps as Calibre's ChooseLibraryAction.exim_data (Calibre 9.19), opened on the import panel
            from calibre.gui2.dialogs.exim import EximDialog
            d = EximDialog(parent=self.gui, initial_panel='import')
        except Exception:
            # Calibre internals changed: fall back to its own menu entry
            return self.gui.iactions['Choose Library'].exim_data()
        if d.exec() == QDialog.DialogCode.Accepted and getattr(d, 'restart_needed', False):
            self.gui.iactions['Restart'].restart()

    def start_restore(self, entry, categories=(), library_db=False, confirm=True):
        files, lines, details = [], [], ''
        if categories:
            try:
                plan = logic.restore_plan(entry['settings_dir'], categories)
            except logic.BackupError as e:
                return error_dialog(self.gui, NAME, str(e), show=True)
            files = [rel for c in categories for rel in plan.get(c, [])]
            titles = dict(logic.CATEGORIES)
            lines = [f'{titles[c]} : {len(plan[c])} fichier(s)' for c in categories]
            details = '\n'.join(files)
        db_job = None
        if library_db:
            library_path = self.current_library_path()
            if not entry.get('db_path') or not library_path:
                return error_dialog(self.gui, NAME, 'Pas de base de la bibliothèque dans cette sauvegarde.', show=True)
            db_job = {'source': entry['db_path'], 'library_path': library_path}
            lines.append(f'Base de la bibliothèque du {logic.format_date(entry["date"])} remise dans {library_path}')
            details += f'\n{entry["db_path"]} → {os.path.join(library_path, logic.LIBRARY_DB_NAME)}'
        source = entry['settings_dir'] if categories else entry['path']
        if self.dry_run:
            return info_dialog(self.gui, 'SIMULATION : rien n\'a été modifié',
                               '<p>Seraient repris depuis ' + html.escape(entry['path']) + ' :</p><p>'
                               + '<br>'.join(html.escape(x) for x in lines) + '</p>', det_msg=details, show=True)
        if not files and not db_job:
            return error_dialog(self.gui, NAME, 'Rien à restaurer avec ces choix.', show=True)
        if self.jobs_running():
            return
        if confirm and not question_dialog(
                self.gui, 'Restaurer ?',
                '<p>' + '<br>'.join(html.escape(x) for x in lines) + '</p><p>Source : ' + html.escape(entry['path']) + '</p>'
                + ('<p><b>Tout ce qui a changé dans la bibliothèque depuis cette sauvegarde sera perdu</b> '
                   '(tags, séries, livres ajoutés…).</p>' if db_job else '')
                + '<p>Calibre va se fermer, restaurer, puis se rouvrir. Continuer ?</p>', det_msg=details):
            return
        # the small external program is extracted from the plugin, then run with Calibre's Python
        # (not in Calibre's temporary folder: it is wiped when Calibre closes)
        job_dir = tempfile.mkdtemp(prefix='sauvegarder_restore_',
                                   dir=os.environ.get('TEMP') or os.path.dirname(os.path.abspath(config_dir)))
        for name, content in get_resources(['restore_helper.py', 'logic.py']).items():  # noqa: F821
            with open(os.path.join(job_dir, name), 'wb') as f:
                f.write(content)
        bin_dir = os.path.dirname(os.path.abspath(sys.executable))
        timestamp = datetime.datetime.now().strftime('%Y-%m-%d_%Hh%Mm%S')
        job = {
            'pid': os.getpid(), 'source': source, 'config_dir': config_dir, 'files': files, 'library_db': db_job,
            # folder name documented in the README: do not change it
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
