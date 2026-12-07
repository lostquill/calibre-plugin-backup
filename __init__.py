#!/usr/bin/env python
# Module d'extension Calibre « Sauvegarder »
# Bouton de barre d'outils : export complet de Calibre et copie de la configuration
# vers un ou deux disques externes, rangés par mois (backup_MM_YYYY).

from calibre.customize import InterfaceActionBase


class BackupPlugin(InterfaceActionBase):
    # Nom affiché, et nom sous lequel Calibre range le module (plugins\Sauvegarder.zip)
    # et ses réglages (plugins\Sauvegarder.json) : ne pas le changer.
    name = 'Sauvegarder'
    description = ('Sauvegarde la bibliothèque (export complet de Calibre) et la configuration '
                   'sur un ou deux disques externes, dans des dossiers backup_MM_YYYY.')
    supported_platforms = ['windows']
    author = 'lostquill (avec Claude)'
    version = (1, 1, 0)
    # Développé et testé avec Calibre 9.19.0. L'export complet utilise des fonctions
    # internes de Calibre (calibre.utils.exim) : si elles changent, le module propose
    # l'écran d'export de Calibre à la place.
    minimum_calibre_version = (9, 0, 0)

    actual_plugin = 'calibre_plugins.calibre_backup.ui:BackupAction'

    def is_customizable(self):
        return True

    def config_widget(self):
        from calibre_plugins.calibre_backup.config import ConfigWidget
        return ConfigWidget()

    def save_settings(self, config_widget):
        config_widget.save_settings()
