


from __future__ import annotations
from dataclasses import dataclass
import hashlib
import importlib
import importlib.util
import json
import logging
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import stat
import sys
import tempfile
import zipfile
from ..core._release import PLUGIN_VERSION

LOG = logging.getLogger(__name__)
MODULE_API_VERSION = 2
SUPPORTED_MODULE_APIS = frozenset((1, 2))
CORE_VERSION = PLUGIN_VERSION
VALID_ID = re.compile(r'^[a-z][a-z0-9_]{1,63}$')
MAX_ZIP_UNCOMPRESSED = 50 * 1024 * 1024
MAX_ZIP_FILES = 2000


class ModuleError(RuntimeError):
    pass


@dataclass(frozen=True)
class ModuleSpec:
    identifier: str
    title: str
    version: str
    description: str
    directory: Path
    external: bool
    service: bool = False
    api_version: int = 1
    requires: tuple = ()


def user_addon_path():
    from qgis.core import QgsApplication
    return Path(QgsApplication.qgisSettingsDirPath()) / 'QCALVIEW_ADDONS'


class ModuleManager:
    def __init__(self, plugin_dir, user_dir=None, settings=None):
        self.plugin_dir = Path(plugin_dir).resolve()
        self.user_dir = (Path(user_dir) if user_dir is not None else user_addon_path()).resolve()
        self._settings = settings
        self._loaded = {}
        self._services = {}
        self._sequence = 0
        self._refresh_callbacks = []

    @property
    def settings(self):
        if self._settings is None:
            from qgis.PyQt.QtCore import QSettings
            self._settings = QSettings()
        return self._settings

    def on_refresh(self, callback):

        if callback not in self._refresh_callbacks:
            self._refresh_callbacks.append(callback)

    def _emit_refresh(self):
        for callback in list(self._refresh_callbacks):
            try:
                callback()
            except (RuntimeError, ReferenceError):
                self._refresh_callbacks.remove(callback)
            except Exception:
                LOG.exception('QCALVIEW addon UI refresh failed')

    def _read_spec(self, folder, external):
        if not folder.is_dir() or folder.is_symlink() or not VALID_ID.fullmatch(folder.name):
            raise ModuleError('Invalid or linked add-on directory')
        manifest_file = folder / 'manifest.json'
        if not manifest_file.is_file() or manifest_file.is_symlink() or manifest_file.stat().st_size > 16384:
            raise ModuleError('Missing or oversized manifest')
        data = json.loads(manifest_file.read_text(encoding='utf-8'))
        ident = data.get('id')
        if ident != folder.name or not VALID_ID.fullmatch(str(ident)):
            raise ModuleError('Invalid module identifier')
        api_ver = data.get('api_version')
        if not isinstance(api_ver, int) or api_ver not in SUPPORTED_MODULE_APIS:
            raise ModuleError('Unsupported module API (supported: 1 or 2)')
        def components(value):
            return tuple(int(x) for x in str(value).split('.') if x.isdecimal())
        core = components(CORE_VERSION)
        minimum = data.get('min_core_version')
        maximum = data.get('max_core_version')
        if minimum and core < components(minimum):
            raise ModuleError('Module requires QCALVIEW >= {}'.format(minimum))
        if maximum and core > components(maximum):
            raise ModuleError('Module requires QCALVIEW <= {}'.format(maximum))
        requires = data.get('requires_modules') or []
        if not isinstance(requires, list) or len(requires) > 20 or any(
                not isinstance(r, str) or not VALID_ID.fullmatch(r) or r == ident for r in requires):
            raise ModuleError('Invalid module dependencies')
        if not (folder / '__init__.py').is_file():
            raise ModuleError('Missing Python entrypoint')
        name = str(data.get('name') or ident).strip()[:96]
        version = str(data.get('version') or '?')[:32]
        desc = str(data.get('description') or '')[:400]
        return ModuleSpec(ident, name, version, desc, folder, external,
                          bool(data.get('service', False)), api_ver, tuple(requires))

    def discover(self):

        found = {}
        for root, external in ((self.plugin_dir / 'addons', False), (self.user_dir, True)):
            if not root.is_dir():
                continue
            for folder in sorted(root.iterdir()):
                if not folder.is_dir() or folder.name.startswith('.'):
                    continue


                if not external and folder.name in {'blender_bridge', 'gcp2', 'depthmaps', 'processing_tools'}:
                    continue
                try:
                    spec = self._read_spec(folder, external)
                    found[spec.identifier] = spec
                except Exception as exc:
                    LOG.warning('Ignored module %s: %s', folder, exc)
        return sorted(found.values(), key=lambda s: s.title.lower())

    def find(self, identifier):
        return next((s for s in self.discover() if s.identifier == identifier), None)

    def is_enabled(self, identifier):
        value = self.settings.value('QCALVIEW/addons/{}/enabled'.format(identifier), True)
        if isinstance(value, bool):
            return value
        return str(value).strip().lower() not in ('0', 'false', 'no', 'off')

    def _load(self, spec):

        key = (spec.identifier, str(spec.directory.resolve()))
        loaded = self._loaded.get(key)
        if loaded is not None:
            return loaded
        self._sequence += 1
        suffix = hashlib.sha256(key[1].encode('utf-8')).hexdigest()[:10]
        namespace = 'qcv_addon_{}_{}_{}'.format(spec.identifier, suffix, self._sequence)
        source = spec.directory / '__init__.py'
        import_spec = importlib.util.spec_from_file_location(
            namespace, str(source), submodule_search_locations=[str(spec.directory)])
        if import_spec is None or import_spec.loader is None:
            raise ModuleError('Cannot import {}'.format(spec.identifier))
        module = importlib.util.module_from_spec(import_spec)
        sys.modules[namespace] = module
        try:
            import_spec.loader.exec_module(module)
        except Exception:
            sys.modules.pop(namespace, None)
            raise
        self._loaded[key] = module
        return module

    def _context(self, spec, dock=None):
        from .module_api import ModuleContext, QCalViewAPI
        return ModuleContext(api=QCalViewAPI(dock) if dock is not None else None,
                             parent=dock, module_dir=spec.directory,
                             profile_dir=self.user_dir, host_package=self.plugin_dir.name)

    def _check_requirements(self, spec):
        missing = [r for r in spec.requires if self.find(r) is None or not self.is_enabled(r)]
        if missing:
            raise ModuleError('Dépendances absentes ou désactivées : ' + ', '.join(missing))

    def open(self, spec, dock):
        actual = self.find(spec.identifier)
        if actual is None or not self.is_enabled(spec.identifier):
            raise ModuleError('Module absent ou désactivé : {}'.format(spec.identifier))
        self._check_requirements(actual)
        module = self._load(actual)
        if not callable(getattr(module, 'open_tool', None)):
            raise ModuleError('The module has no open_tool(context)')
        return module.open_tool(self._context(actual, dock))

    def _start_service(self, spec):
        if spec.identifier in self._services:
            return
        self._check_requirements(spec)
        module = self._load(spec)
        start = getattr(module, 'start_service', None)
        if not callable(start):
            raise ModuleError('Service module lacks start_service(context): ' + spec.identifier)
        handle = start(self._context(spec))
        self._services[spec.identifier] = (spec, module, handle)
        LOG.info('QCALVIEW module service started: %s', spec.identifier)

    def _stop_service(self, identifier):
        loaded = self._services.pop(identifier, None)
        if loaded is None:
            return
        spec, module, handle = loaded
        stop = getattr(module, 'stop_service', None)
        if callable(stop):
            try:
                stop(self._context(spec), handle)
            except Exception:

                self._services[identifier] = loaded
                raise
        LOG.info('QCALVIEW module service stopped: %s', identifier)

    @staticmethod
    def _dependency_order(specs):

        mapping = {spec.identifier: spec for spec in specs}
        visiting, visited, ordered = set(), set(), []
        def visit(identifier):
            if identifier in visited:
                return
            if identifier in visiting:
                raise ModuleError('Cycle de dépendances des modules : ' + identifier)
            visiting.add(identifier)
            for required in mapping[identifier].requires:
                if required in mapping:
                    visit(required)
            visiting.remove(identifier)
            visited.add(identifier)
            ordered.append(mapping[identifier])
        for identifier in sorted(mapping):
            visit(identifier)
        return ordered

    def sync_services(self):

        wanted = {s.identifier: s for s in self.discover()
                  if s.service and self.is_enabled(s.identifier)}
        errors = []
        for identifier, (old_spec, _, _) in list(self._services.items()):
            current = wanted.get(identifier)
            if current is None or current.directory != old_spec.directory or current.version != old_spec.version:
                try:
                    self._stop_service(identifier)
                except Exception as exc:
                    errors.append('{} : {}'.format(identifier, exc))
        for spec in self._dependency_order(wanted.values()):
            identifier = spec.identifier
            if identifier not in self._services:
                try:
                    self._start_service(spec)
                except Exception as exc:
                    LOG.exception('Cannot start QCALVIEW module %s', identifier)
                    errors.append('{} : {}'.format(identifier, exc))
        self._emit_refresh()
        return errors

    def set_enabled(self, identifier, enabled):
        if self.find(identifier) is None:
            raise ModuleError('Module not installed: ' + identifier)
        enabled = bool(enabled)
        old = self.is_enabled(identifier)
        spec = self.find(identifier)
        if enabled:
            self._check_requirements(spec)
        elif old:
            self._check_idle(identifier)
            dependents = [m.identifier for m in self.discover() if self.is_enabled(m.identifier)
                          and identifier in m.requires]
            if dependents:
                raise ModuleError('Désactiver d’abord les modules dépendants : ' + ', '.join(dependents))
        self.settings.setValue('QCALVIEW/addons/{}/enabled'.format(identifier), enabled)
        try:
            errors = self.sync_services()
            if errors:
                raise ModuleError('; '.join(errors))
        except Exception:
            self.settings.setValue('QCALVIEW/addons/{}/enabled'.format(identifier), old)
            self.sync_services()
            raise
        if old and not enabled and not spec.service:
            self._forget_loaded(identifier)

    def _check_idle(self, identifier):

        for (module_id, _), module in list(self._loaded.items()):
            if module_id != identifier:
                continue
            check = getattr(module, 'can_replace', None)
            if callable(check) and not check():
                raise ModuleError('Fermer les fenêtres ou traitements du module avant de le remplacer.')
        if identifier == 'processing_tools':

            try:
                from qgis.core import QgsApplication
                manager = QgsApplication.taskManager()
                if manager is not None and hasattr(manager, 'countActiveTasks') and manager.countActiveTasks() > 0:
                    raise ModuleError('Des tâches QGIS sont actives : attendre leur fin avant de modifier Processing.')
            except ImportError:
                pass

    def _forget_loaded(self, identifier):
        for key, module in list(self._loaded.items()):
            if key[0] != identifier:
                continue
            prefix = module.__name__ + '.'
            for name in list(sys.modules):
                if name == module.__name__ or name.startswith(prefix):
                    sys.modules.pop(name, None)
            self._loaded.pop(key, None)
        importlib.invalidate_caches()

    @staticmethod
    def _read_zip(zip_path):

        with zipfile.ZipFile(str(zip_path)) as archive:
            entries = archive.infolist()
            if not entries or len(entries) > MAX_ZIP_FILES:
                raise ModuleError('ZIP empty or contains too many files')
            roots = set()
            total = 0
            for entry in entries:
                name = entry.filename
                if '\\' in name or '\x00' in name or name.startswith('/'):
                    raise ModuleError('Unsafe ZIP path')
                path = PurePosixPath(name)
                if not path.parts or any(part in ('.', '..') for part in path.parts):
                    raise ModuleError('ZIP path traversal rejected')
                if ':' in name or len(name) > 512:
                    raise ModuleError('Unsafe ZIP name')
                roots.add(path.parts[0])
                typ = (entry.external_attr >> 16) & 0o170000
                if typ not in (0, stat.S_IFDIR, stat.S_IFREG):
                    raise ModuleError('Links and special files forbidden')
                if entry.file_size > 20 * 1024 * 1024:
                    raise ModuleError('One module resource is too large')
                total += entry.file_size
                if total > MAX_ZIP_UNCOMPRESSED:
                    raise ModuleError('ZIP uncompressed size exceeds limit')
            if len(roots) != 1:
                raise ModuleError('ZIP must contain exactly one module directory')
            identifier = roots.pop()
            if not VALID_ID.fullmatch(identifier):
                raise ModuleError('Invalid module folder in ZIP')
            names = {item.filename for item in entries}
            if identifier + '/manifest.json' not in names or identifier + '/__init__.py' not in names:
                raise ModuleError('ZIP must contain <module>/manifest.json and __init__.py')
            return identifier

    def install_zip(self, archive_path):

        identifier = self._read_zip(archive_path)
        self._check_idle(identifier)
        installed_before = self.find(identifier)
        if installed_before is not None:
            dependents = [m.identifier for m in self.discover() if self.is_enabled(m.identifier)
                          and identifier in m.requires]
            if dependents:
                raise ModuleError('Désactiver d’abord les modules dépendants : ' + ', '.join(dependents))
        enabled_before = self.is_enabled(identifier)
        self.user_dir.mkdir(parents=True, exist_ok=True)
        temp_base = Path(tempfile.mkdtemp(prefix='.qcv_install_', dir=str(self.user_dir)))
        old_folder = self.user_dir / identifier
        backup = temp_base / 'old_version'
        source = temp_base / identifier
        moved_old = False
        new_installed = False
        try:
            with zipfile.ZipFile(str(archive_path)) as archive:
                for entry in archive.infolist():
                    dest = temp_base.joinpath(*PurePosixPath(entry.filename).parts)
                    if entry.is_dir():
                        dest.mkdir(parents=True, exist_ok=True)
                    else:
                        dest.parent.mkdir(parents=True, exist_ok=True)
                        with archive.open(entry) as src, open(dest, 'wb') as dst:
                            shutil.copyfileobj(src, dst)
            candidate = self._read_spec(source, external=True)
            self._check_requirements(candidate)
            existing = [s for s in self.discover() if s.identifier != identifier]
            self._dependency_order(existing + [candidate])
            self._stop_service(identifier)
            if old_folder.is_symlink():
                raise ModuleError('Refusing to replace a symlink')
            if old_folder.exists():
                old_folder.rename(backup)
                moved_old = True
            source.rename(old_folder)
            new_installed = True
            self._forget_loaded(identifier)
            if installed_before is None:


                self.settings.setValue('QCALVIEW/addons/{}/enabled'.format(identifier), True)
            errors = self.sync_services()
            if errors:
                raise ModuleError('Activation du module échouée : ' + '; '.join(errors))
            return self.find(identifier)
        except Exception:

            if new_installed and old_folder.exists():
                self._stop_service(identifier)
                shutil.rmtree(old_folder)
            if moved_old and backup.exists():
                backup.rename(old_folder)
            self.settings.setValue('QCALVIEW/addons/{}/enabled'.format(identifier), enabled_before)
            self._forget_loaded(identifier)
            try:
                self.sync_services()
            except Exception:
                LOG.exception('Could not restore the previous QCALVIEW service')
            raise
        finally:
            shutil.rmtree(temp_base, ignore_errors=True)

    def uninstall(self, identifier):

        spec = self.find(identifier)
        if spec is None:
            raise ModuleError('Module not installed: ' + identifier)
        self._check_idle(identifier)
        dependents = [m.identifier for m in self.discover() if self.is_enabled(m.identifier)
                      and identifier in m.requires]
        if dependents:
            raise ModuleError('Désactiver d’abord les modules dépendants : ' + ', '.join(dependents))
        self._stop_service(identifier)
        if spec.external:

            folder = (self.user_dir / identifier)
            if folder.is_symlink() or folder.resolve().parent != self.user_dir:
                raise ModuleError('Unsafe uninstall path')
            shutil.rmtree(folder)
            self._forget_loaded(identifier)

            self.settings.setValue('QCALVIEW/addons/{}/enabled'.format(identifier), False)
        else:
            self.settings.setValue('QCALVIEW/addons/{}/enabled'.format(identifier), False)
        errors = self.sync_services()
        if errors:
            raise ModuleError('; '.join(errors))
        return not spec.external

    def populate_buttons(self, layout, dock):



        from qgis.PyQt.QtWidgets import QLabel, QPushButton, QMessageBox
        widgets = []
        specs = self.discover()
        for spec in specs:
            active = self.is_enabled(spec.identifier)
            if spec.service:
                running = spec.identifier in self._services
                state = 'Actif' if active and running else ('Échec du chargement' if active else 'Inactif')
                text = '{} — {}  |  {}'.format(spec.title, spec.version, state)
                if spec.identifier == 'processing_tools' and running:
                    try:
                        count = len(self._services[spec.identifier][2].algorithms())
                        text += '  |  {} algorithmes'.format(count)
                    except Exception:
                        LOG.debug('Unable to count Processing algorithms', exc_info=True)
                label = QLabel(text, dock)
                label.setObjectName('qcvModuleServiceBadge')
                label.setWordWrap(True)
                label.setToolTip(spec.description + '\nModule de service : utilisation depuis la boîte à outils QGIS.')
                label.setStyleSheet('QLabel#qcvModuleServiceBadge {'
                    'border:1px solid palette(mid); border-radius:5px;'
                    'padding:7px 9px; background:palette(base); color:palette(text); }')
                layout.addWidget(label)
                widgets.append(label)
                continue
            if not active:
                continue
            button = QPushButton('{} — {}'.format(spec.title, spec.version), dock)
            button.setToolTip(spec.description)
            def launch(_checked=False, selected=spec):
                try:
                    self.open(selected, dock)
                except Exception as exc:
                    LOG.exception('Module %s failed', selected.identifier)
                    QMessageBox.critical(dock, 'QCALVIEW — Module',
                                         '{} : {}'.format(selected.title, exc))
            button.clicked.connect(launch)
            layout.addWidget(button)
            widgets.append(button)
        if not any(s.identifier == 'processing_tools' for s in specs):
            label = QLabel('QCALVIEW Processing — Non installé', dock)
            label.setObjectName('qcvModuleServiceBadge')
            label.setStyleSheet('QLabel#qcvModuleServiceBadge {'
                                'border:1px solid palette(mid); padding:7px 9px;'
                                'border-radius:5px; color:palette(mid); }')
            label.setToolTip('Installer le module Processing depuis « Gérer les modules ».')
            layout.addWidget(label)
            widgets.append(label)
        if not widgets:
            label = QLabel('Aucun module complémentaire installé. Utiliser « Gérer les modules ».', dock)
            label.setWordWrap(True)
            layout.addWidget(label)
            widgets.append(label)
        return widgets
