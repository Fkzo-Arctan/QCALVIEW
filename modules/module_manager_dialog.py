
from __future__ import annotations
import logging
from pathlib import Path
from qgis.PyQt import uic

from qgis.PyQt.QtCore import Qt, QUrl
from qgis.PyQt.QtGui import QDesktopServices
from qgis.PyQt.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QLabel, QPushButton, QFileDialog,
    QTableWidget, QTableWidgetItem, QHeaderView, QMessageBox, QDialogButtonBox,
    QAbstractItemView,
)

LOG = logging.getLogger(__name__)


class ModuleManagerDialog(QDialog):
    def __init__(self, manager, parent=None):
        super().__init__(parent)
        self.manager = manager


        ui_path = Path(__file__).resolve().parents[1] / 'ui' / 'module_manager_dialog.ui'
        uic.loadUi(str(ui_path), self)
        self.table = self.findChild(QTableWidget, 'modulesTable')
        self.btn_add = self.findChild(QPushButton, 'btnInstallModule')
        self.btn_toggle = self.findChild(QPushButton, 'btnToggleModule')
        self.btn_remove = self.findChild(QPushButton, 'btnRemoveModule')
        self.btn_reload = self.findChild(QPushButton, 'btnRefreshModules')
        self.folder_button = self.findChild(QPushButton, 'btnOpenModulesFolder')
        close_button = self.findChild(QPushButton, 'btnCloseModules')
        if any(widget is None for widget in (self.table, self.btn_add, self.btn_toggle,
                                             self.btn_remove, self.btn_reload,
                                             self.folder_button, close_button)):
            raise RuntimeError('Incompatible module_manager_dialog.ui')
        close_button.clicked.connect(self.reject)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.table.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(3, QHeaderView.ResizeMode.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(4, QHeaderView.ResizeMode.ResizeToContents)


        self.btn_add.clicked.connect(self._add)
        self.btn_toggle.clicked.connect(self._toggle)
        self.btn_remove.clicked.connect(self._remove)
        self.btn_reload.clicked.connect(self._refresh)
        self.folder_button.clicked.connect(self._open_folder)
        self.table.itemSelectionChanged.connect(self._update_controls)
        self._refresh()

    def _selected(self):
        row = self.table.currentRow()
        if row < 0 or row >= len(self._specs):
            return None
        return self._specs[row]

    def _refresh(self):
        identifier = self._selected().identifier if getattr(self, '_specs', None) and self._selected() else None
        self._specs = self.manager.discover()
        self.table.setRowCount(len(self._specs))
        row_select = -1
        for row, spec in enumerate(self._specs):
            active = self.manager.is_enabled(spec.identifier)
            state = ('Erreur de chargement' if active and spec.service and
                     spec.identifier not in self.manager._services else
                     ('Actif' if active else 'Inactif'))
            values = [spec.title, spec.version, 'Service Processing' if spec.service else 'Outil',
                      state, 'Profil QGIS' if spec.external else 'Intégré (protégé)']
            for col, val in enumerate(values):
                item = QTableWidgetItem(val)
                item.setToolTip(spec.description + '\n' + str(spec.directory))
                self.table.setItem(row, col, item)
            if spec.identifier == identifier:
                row_select = row
        if row_select >= 0:
            self.table.selectRow(row_select)
        self._update_controls()

    def _update_controls(self):
        spec = self._selected()
        enabled = bool(spec)
        self.btn_toggle.setEnabled(enabled)
        self.btn_remove.setEnabled(enabled and bool(spec.external) if spec else False)
        if spec:
            self.btn_toggle.setText('Désactiver' if self.manager.is_enabled(spec.identifier) else 'Activer')
            self.btn_remove.setText('Désinstaller')
            self.btn_remove.setToolTip('Supprimer le module du profil QGIS.' if spec.external else
                                       'Module intégré au cœur : désactivation possible, suppression impossible.')

    def _perform(self, operation, summary):
        try:
            operation()
        except Exception as exc:
            LOG.exception('QCALVIEW module operation failed')
            QMessageBox.critical(self, 'QCALVIEW — Modules', '{}\n\n{}'.format(summary, exc))
        self._refresh()

    def _add(self):
        path, _ = QFileDialog.getOpenFileName(self, 'Choisir un module QCALVIEW',
                                              str(Path.home()), 'Modules QCALVIEW (*.zip)')
        if not path:
            return
        reply = QMessageBox.question(
            self, 'Installer un module',
            'Ce ZIP contient du code Python qui pourra s’exécuter dans QGIS.\n'
            'N’installer que des modules provenant d’une source fiable. Continuer ?',
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No)
        if reply != QMessageBox.StandardButton.Yes:
            return
        self._perform(lambda: self.manager.install_zip(path), 'Impossible d’installer le module.')

    def _toggle(self):
        spec = self._selected()
        if spec is None:
            return
        self._perform(lambda: self.manager.set_enabled(spec.identifier,
                     not self.manager.is_enabled(spec.identifier)), 'Impossible de modifier l’état du module.')

    def _remove(self):
        spec = self._selected()
        if spec is None:
            return
        if not spec.external:
            QMessageBox.information(self, 'QCALVIEW — Modules',
                                    'Un module intégré ne peut pas être désinstallé. '
                                    'Utilisez « Désactiver ».')
            return
        reply = QMessageBox.question(
            self, 'Désinstaller le module',
            'Supprimer le dossier « {} » du profil QGIS ?\n'
            'Les résultats générés par ce module ne seront pas supprimés.'.format(spec.identifier),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No)
        if reply == QMessageBox.StandardButton.Yes:
            self._perform(lambda: self.manager.uninstall(spec.identifier), 'Désinstallation impossible.')

    def _open_folder(self):
        self.manager.user_dir.mkdir(parents=True, exist_ok=True)
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.manager.user_dir)))
