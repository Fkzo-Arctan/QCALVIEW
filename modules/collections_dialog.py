
from __future__ import annotations
from pathlib import Path
import logging
from qgis.PyQt import uic
from qgis.PyQt.QtWidgets import (QDialog, QTableWidget, QTableWidgetItem, QPushButton,
    QHeaderView, QAbstractItemView, QFileDialog, QMessageBox)
from .collections import CollectionManager

LOG = logging.getLogger(__name__)


class CollectionDialog(QDialog):
    def __init__(self, parent=None, manager=None):
        super().__init__(parent)
        self.manager = manager or CollectionManager()
        uic.loadUi(str(Path(__file__).resolve().parents[1] / 'ui' / 'collections_dialog.ui'), self)
        self.table = self.findChild(QTableWidget, 'collectionsTable')
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        for name, callback in (
            ('btnInstallCollection', self._install), ('btnToggleCollection', self._toggle),
            ('btnRemoveCollection', self._remove), ('btnRefreshCollections', self._refresh),
            ('btnCloseCollections', self.reject)):
            self.findChild(QPushButton, name).clicked.connect(callback)
        self.table.itemSelectionChanged.connect(self._controls)
        self._refresh()

    def _selected(self):
        row = self.table.currentRow()
        return self._specs[row] if 0 <= row < len(self._specs) else None

    def _refresh(self):
        selected = self._selected().identifier if getattr(self, '_specs', None) and self._selected() else None
        self._specs = self.manager.discover()
        self.table.setRowCount(len(self._specs))
        for i, spec in enumerate(self._specs):
            values = [spec.title, spec.version, str(spec.count) + ' motifs',
                      'Active' if self.manager.is_enabled(spec.identifier) else 'Inactive']
            for j, value in enumerate(values):
                item = QTableWidgetItem(value)
                item.setToolTip(str(spec.directory))
                self.table.setItem(i, j, item)
            if spec.identifier == selected:
                self.table.selectRow(i)
        self._controls()

    def _controls(self):
        spec = self._selected()
        toggle = self.findChild(QPushButton, 'btnToggleCollection')
        toggle.setEnabled(spec is not None)
        toggle.setText('Désactiver' if spec and self.manager.is_enabled(spec.identifier) else 'Activer')
        self.findChild(QPushButton, 'btnRemoveCollection').setEnabled(spec is not None)

    def _operation(self, operation):
        try:
            operation()
        except Exception as exc:
            LOG.exception('QCALVIEW collection operation failed')
            QMessageBox.critical(self, 'Bibliothèques de motifs', str(exc))
        self._refresh()

    def _install(self):
        path, _ = QFileDialog.getOpenFileName(self, 'Installer une collection de motifs',
                                              str(Path.home()), 'Collections QCALVIEW (*.zip)')
        if path:
            self._operation(lambda: self.manager.install_zip(path))

    def _toggle(self):
        spec = self._selected()
        if spec:
            self._operation(lambda: self.manager.set_enabled(spec.identifier,
                                                     not self.manager.is_enabled(spec.identifier)))

    def _remove(self):
        spec = self._selected()
        if not spec:
            return
        reply = QMessageBox.question(self, 'Supprimer la collection',
            'Supprimer « {} » ? Les projets utilisant ses motifs conserveront leurs identifiants, '
            'mais ces motifs ne seront plus affichés avant réinstallation.'.format(spec.title),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No)
        if reply == QMessageBox.StandardButton.Yes:
            self._operation(lambda: self.manager.remove(spec.identifier))
