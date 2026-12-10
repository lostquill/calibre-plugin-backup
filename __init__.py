#!/usr/bin/env python
# Calibre plugin « Sauvegarder » ("Back up")
# Toolbar button: full Calibre export and configuration copy
# to one or two destinations (external drives or local folders), one dated folder per backup.

from calibre.customize import InterfaceActionBase


class BackupPlugin(InterfaceActionBase):
    # Display name, and the name under which Calibre stores the plugin (plugins\Sauvegarder.zip)
    # and its settings (plugins\Sauvegarder.json): do not change it.
    name = 'Sauvegarder'
    description = ('Sauvegarde la configuration de Calibre, la base de la bibliothèque (tags, séries…) '
                   'ou tout Calibre, sur un ou deux disques externes ou dans un dossier de l\'ordinateur, '
                   'dans des dossiers datés. Restaure la base ou les réglages à part.')
    supported_platforms = ['windows']
    author = 'lostquill (avec Claude)'
    version = (2, 0, 0)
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
