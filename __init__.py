#!/usr/bin/env python
# Calibre plugin « Sauvegarder » ("Back up")
# Toolbar button: full Calibre export and configuration copy
# to one or two external drives, filed by month (backup_MM_YYYY).

from calibre.customize import InterfaceActionBase


class BackupPlugin(InterfaceActionBase):
    # Display name, and the name under which Calibre stores the plugin (plugins\Sauvegarder.zip)
    # and its settings (plugins\Sauvegarder.json): do not change it.
    name = 'Sauvegarder'
    description = ('Sauvegarde la bibliothèque (export complet de Calibre) et la configuration '
                   'sur un ou deux disques externes, dans des dossiers backup_MM_YYYY.')
    supported_platforms = ['windows']
    author = 'lostquill (avec Claude)'
    version = (1, 1, 0)
    # Developed and tested with Calibre 9.19.0. The full export uses Calibre internals
    # (calibre.utils.exim): if they change, the plugin offers Calibre's own export
    # screen instead.
    minimum_calibre_version = (9, 0, 0)

    actual_plugin = 'calibre_plugins.calibre_backup.ui:BackupAction'

    def is_customizable(self):
        return True

    def config_widget(self):
        from calibre_plugins.calibre_backup.config import ConfigWidget
        return ConfigWidget()

    def save_settings(self, config_widget):
        config_widget.save_settings()
