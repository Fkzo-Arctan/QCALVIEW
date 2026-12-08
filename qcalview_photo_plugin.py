from .core._exceptions import qcv_suppress_exception as _qcv_suppress
from .core._i18n import tr, install_qcalview_translator, remove_qcalview_translator
from .core._compat import QC, dialog_exec, QAction
import os
from qgis.PyQt.QtGui import QIcon
from qgis.core import Qgis, QgsVectorLayer, QgsApplication
from .core._log import qcv_log
from .core._release import RELEASE_LABEL, PREVIEW_JOBS_GUARD_ENABLED

class QCalViewPlugin:
    def __init__(self, iface_):
        self.iface = iface_
        _translator_parent = None
        try:
            if self.iface is not None and hasattr(self.iface, 'mainWindow'):
                _translator_parent = self.iface.mainWindow()
        except Exception as exc:
            qcv_log(f'Processing/headless interface has no main window: {exc}', 'PROCESSING', 'INFO')
        self._qcv_translator = install_qcalview_translator(_translator_parent)
        self.action = None
        self.settings_action = None
        self.modules_action = None
        self.layer_context_action = None
        self.dock = None
        self._canvas_preview_jobs_previous = None
        self._preview_jobs_notice_logged = False
        self.provider = None
        self._addons_manager = None
        self.plugin_dir = os.path.dirname(__file__)
        self.icon_path = os.path.join(
            self.plugin_dir, "resources", "icons", "qcalview_icon.png"
        )

    def _manager(self):
        if self._addons_manager is None:
            from .modules.module_manager import ModuleManager
            self._addons_manager = ModuleManager(self.plugin_dir)
        return self._addons_manager

    def initProcessing(self):


        try:
            errors = self._manager().sync_services()
            for message in errors:
                qcv_log('QCALVIEW module service unavailable: ' + message,
                        'ADDONS', 'WARNING')
        except Exception as exc:
            qcv_log(f'Optional service initialization failed: {exc}',
                    'ADDONS', 'WARNING')

    def initGui(self):
        self.initProcessing()
        qcv_log(f"Plugin {RELEASE_LABEL} initialized", "PLUGIN", "SUCCESS")
        plugin_icon = QIcon(self.icon_path)
        self.action = QAction(plugin_icon, tr("QCALVIEW"), self.iface.mainWindow())
        self.action.triggered.connect(self.toggle_dock)
        self.iface.addPluginToMenu("&QCALVIEW", self.action)
        self.iface.addToolBarIcon(self.action)

        try:
            plugins_menu = self.iface.pluginMenu()
            for menu_action in plugins_menu.actions():
                submenu = menu_action.menu()
                if submenu is None:
                    continue
                title = str(submenu.title() or "").replace("&", "").strip()
                if title == "QCALVIEW":
                    submenu.setIcon(plugin_icon)
                    menu_action.setIcon(plugin_icon)
                    break
        except Exception as exc:
            qcv_log(f"QCALVIEW menu icon not applied: {exc}", "PLUGIN", "WARNING")

        self.settings_action = QAction(plugin_icon, tr('QCALVIEW Settings'), self.iface.mainWindow())
        self.settings_action.triggered.connect(self.open_settings)
        self.iface.addPluginToMenu("&QCALVIEW", self.settings_action)
        self.modules_action = QAction(plugin_icon, tr('Gérer les modules QCALVIEW…'), self.iface.mainWindow())
        self.modules_action.triggered.connect(self.open_module_manager)
        self.iface.addPluginToMenu("&QCALVIEW", self.modules_action)
        self.layer_context_action = QAction(plugin_icon, tr('Add to QCALVIEW'), self.iface.mainWindow())
        self.layer_context_action.triggered.connect(self.add_active_layer_to_qcalview)
        try:
            self.iface.addCustomActionForLayerType(
                self.layer_context_action, "", Qgis.LayerType.Vector, True
            )
        except Exception as exc:
            qcv_log(f"Context action not installed: {exc}", "PLUGIN", "WARNING")

    def unload(self):
        qcv_log('Plugin unloaded', "PLUGIN", "INFO")
        if self._addons_manager is not None:


            for identifier in list(self._addons_manager._services):
                try:
                    self._addons_manager._stop_service(identifier)
                except Exception as exc:
                    qcv_log(f'Module {identifier} shutdown failed: {exc}', 'ADDONS', 'WARNING')
        self._restore_canvas_preview_jobs()
        if self.action:
            self.iface.removePluginMenu("&QCALVIEW", self.action)
            self.iface.removeToolBarIcon(self.action)
        if self.settings_action:
            self.iface.removePluginMenu("&QCALVIEW", self.settings_action)
        if self.modules_action:
            self.iface.removePluginMenu("&QCALVIEW", self.modules_action)
        if self.layer_context_action:
            try:
                self.iface.removeCustomActionForLayerType(self.layer_context_action)
            except Exception as _qcv_exc:
                _qcv_suppress(_qcv_exc, "qcalview_photo_plugin.py:84")
            self.layer_context_action = None
        if self.dock:
            try:
                restore = getattr(self.dock, '_restore_drape_qgis_visibility', None)
                if callable(restore):
                    restore()
            except Exception as _qcv_exc:
                _qcv_suppress(_qcv_exc, "qcalview_photo_plugin.py:restore_drape_visibility_unload")
            self.iface.removeDockWidget(self.dock)
            self.dock = None

        remove_qcalview_translator()
        self._qcv_translator = None

    def _disable_canvas_preview_jobs(self):
        if not PREVIEW_JOBS_GUARD_ENABLED:
            if self._preview_jobs_notice_logged:
                return
            try:
                enabled = bool(self.iface.mapCanvas().previewJobsEnabled())
                qcv_log(
                    f"{RELEASE_LABEL} : preview jobs QGIS left in their normal state "
                    f"(previewJobsEnabled={enabled})",
                    "PLUGIN",
                    "INFO",
                )
            except Exception as exc:
                qcv_log(
                    f"Unable to read QGIS preview-jobs state: {exc}",
                    "PLUGIN",
                    "WARNING",
                )
            self._preview_jobs_notice_logged = True
            return

        if self._canvas_preview_jobs_previous is not None:
            return
        try:
            canvas = self.iface.mapCanvas()
            previous = bool(canvas.previewJobsEnabled())
            self._canvas_preview_jobs_previous = previous
            if previous:
                canvas.setPreviewJobsEnabled(False)
            qcv_log(
                f"Canvas preview jobs suspended while QCALVIEW is active (initial state={previous})",
                "PLUGIN",
                "INFO",
            )
        except Exception as exc:
            self._canvas_preview_jobs_previous = None
            qcv_log(f"Unable to suspend preview jobs: {exc}", "PLUGIN", "WARNING")

    def _restore_canvas_preview_jobs(self):
        if not PREVIEW_JOBS_GUARD_ENABLED:
            return

        previous = self._canvas_preview_jobs_previous
        if previous is None:
            return
        self._canvas_preview_jobs_previous = None
        try:
            self.iface.mapCanvas().setPreviewJobsEnabled(bool(previous))
            qcv_log(
                f"Canvas preview jobs restored (state={bool(previous)})",
                "PLUGIN",
                "INFO",
            )
        except Exception as exc:
            qcv_log(f"Unable to restore preview jobs: {exc}", "PLUGIN", "WARNING")

    def _on_dock_visibility_changed(self, visible):
        if bool(visible):
            self._disable_canvas_preview_jobs()
        else:
            self._restore_canvas_preview_jobs()

    def _ensure_dock(self, show=True):
        self._disable_canvas_preview_jobs()
        if self.dock is None:
            from .qcalview_dock import QCalViewDock
            self.dock = QCalViewDock(self.iface, module_manager=self._manager())
            self.iface.addDockWidget(QC.Qt_DockWidgetArea_RightDockWidgetArea, self.dock)


            if not self.dock.isFloating():
                self.dock.setFloating(True)
            try:
                self.dock.visibilityChanged.connect(self._on_dock_visibility_changed)
            except Exception as _qcv_exc:
                _qcv_suppress(_qcv_exc, "qcalview_photo_plugin.py:146")
        if show:
            self.dock.show()
            self.dock.raise_()
            self.dock.activateWindow()
        return self.dock

    def add_active_layer_to_qcalview(self):
        layer = None
        try:
            view = self.iface.layerTreeView()
            current = getattr(view, 'currentLayer', None)
            if callable(current):
                layer = current()
        except Exception:
            layer = None
        if layer is None:
            try:
                layer = self.iface.activeLayer()
            except Exception:
                layer = None
        if not isinstance(layer, QgsVectorLayer):
            return
        dock = self._ensure_dock(show=True)
        try:
            dock.add_layer_object(layer, apply_all_pdvs=True)
        except Exception as exc:
            qcv_log(f"Context-menu addition failed for {layer.name()}: {exc}", "PLUGIN", "WARNING")

    def open_module_manager(self):
        from .modules.module_manager_dialog import ModuleManagerDialog
        dlg = ModuleManagerDialog(self._manager(), self.iface.mainWindow())
        dialog_exec(dlg)

    def open_settings(self):
        self._ensure_dock(show=False)
        self.dock.show()
        self.dock.raise_()
        self.dock.activateWindow()
        try:
            self.dock.open_settings_dialog()
        except Exception as _qcv_exc:
            _qcv_suppress(_qcv_exc, "qcalview_photo_plugin.py:184")

    def toggle_dock(self):
        if self.dock is None:
            self._ensure_dock(show=True)
            return
        if self.dock.isVisible():
            self.dock.hide()
        else:
            self._disable_canvas_preview_jobs()


            self.dock.show()
            self.dock.raise_()
            self.dock.activateWindow()
