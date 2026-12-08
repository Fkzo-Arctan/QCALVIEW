


from __future__ import annotations
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
import json
import logging
import re
import shutil
import stat
import tempfile
import zipfile

LOG = logging.getLogger(__name__)
COLLECTION_ID = re.compile(r'^[a-z][a-z0-9_]{1,63}$')
SYMBOL_ID = re.compile(r'^[a-z][a-z0-9_]{1,80}$')
ALLOWED_EXTENSIONS = {'.json', '.svg', '.png', '.webp'}
GENERATORS = frozenset(('extrusion', 'vegetation_ribbon', 'pv_surface', 'wind_turbine',
                        'billboard_svg', 'vegetation_adaptive', 'fence_perimeter'))
MAX_FILES = 1000
MAX_BYTES = 40 * 1024 * 1024
MAX_SINGLE = 12 * 1024 * 1024


class CollectionError(ValueError):
    pass


@dataclass(frozen=True)
class CollectionSpec:
    identifier: str
    title: str
    version: str
    directory: Path
    count: int


def collection_directory():
    from qgis.core import QgsApplication
    return Path(QgsApplication.qgisSettingsDirPath()) / 'QCALVIEW_COLLECTIONS'


def _read_json(path: Path, max_size=262144):
    if not path.is_file() or path.is_symlink() or path.stat().st_size > max_size:
        raise CollectionError('Missing, linked or oversized JSON: ' + str(path))
    with path.open('r', encoding='utf-8') as f:
        return json.load(f)


def _safe_asset_path(symbols_root: Path, value: str):

    if not value or not isinstance(value, str):
        return None
    path = PurePosixPath(value)
    if path.is_absolute() or '..' in path.parts or '\\' in value or ':' in value:
        raise CollectionError('Unsafe asset path: ' + value)
    dest = (symbols_root / path).resolve()
    if not dest.is_relative_to(symbols_root.resolve()) or dest.suffix.lower() not in ('.svg', '.png', '.webp'):
        raise CollectionError('Unsafe asset path: ' + value)
    if not dest.is_file() or dest.is_symlink():
        raise CollectionError('Referenced asset is missing: ' + value)
    return dest


def validate_collection(folder: Path):

    folder = Path(folder)
    if folder.is_symlink() or not folder.is_dir() or not COLLECTION_ID.fullmatch(folder.name):
        raise CollectionError('Invalid collection folder')
    info = _read_json(folder / 'collection.json', 16384)
    if not isinstance(info, dict) or info.get('id') != folder.name or int(info.get('format_version', 0)) != 1:
        raise CollectionError('Unsupported collection manifest')
    symbols_root = folder / 'symbols'
    if not symbols_root.is_dir() or symbols_root.is_symlink():
        raise CollectionError('Missing symbols directory')
    definitions = sorted(symbols_root.glob('*.json'))
    if not definitions:
        raise CollectionError('A collection must include at least one symbol definition')
    seen = set()
    for file in definitions:
        definition = _read_json(file)
        if not isinstance(definition, dict):
            raise CollectionError('Invalid symbol JSON: ' + file.name)
        sid = definition.get('id')

        if not isinstance(sid, str) or not sid.startswith(folder.name + '.') or not SYMBOL_ID.fullmatch(sid.partition('.')[2]):
            raise CollectionError('Every symbol id must start with collection id + ".": ' + str(sid))
        if sid in seen:
            raise CollectionError('Duplicate symbol id: ' + sid)
        seen.add(sid)
        generator = str(definition.get('generator') or '')
        if generator not in GENERATORS:
            raise CollectionError('Unknown or executable generator: ' + generator)
        geom = definition.get('geometry')
        if not isinstance(geom, list) or not geom or not set(geom) <= {'point', 'line', 'polygon'}:
            raise CollectionError('Unsupported geometry: ' + sid)
        params = definition.get('parameters') or {}
        if not isinstance(params, dict):
            raise CollectionError('Invalid parameters: ' + sid)
        for key, val in params.items():
            if isinstance(key, str) and (key == 'svg' or key.endswith('_svg') or key in ('image', 'asset')):
                if isinstance(val, str) and val:
                    _safe_asset_path(symbols_root, val)
    for item in folder.rglob('*'):
        if item.is_symlink():
            raise CollectionError('Symlinks are not accepted')
        if item.is_file() and (item.suffix.lower() not in ALLOWED_EXTENSIONS or
                               item.stat().st_size > MAX_SINGLE):
            raise CollectionError('Unsupported or oversized file: ' + item.name)

        if item.is_file() and item.suffix.lower() == '.svg':
            head = item.read_bytes().lower()
            if any(word in head for word in (b'<script', b'<!entity', b'<!doctype',
                                             b'javascript:', b'<foreignobject', b'href="http:', b'href="https:', b"href='http:", b"href='https:")):
                raise CollectionError('Unsafe SVG content: ' + item.name)
    return CollectionSpec(folder.name, str(info.get('name') or folder.name)[:100],
                          str(info.get('version') or '0')[:32], folder, len(definitions))


class CollectionManager:
    def __init__(self, root=None, settings=None, on_change=None):
        self.root = Path(root if root is not None else collection_directory()).resolve()
        self._settings = settings
        self.on_change = on_change

    @property
    def settings(self):
        if self._settings is None:
            from qgis.PyQt.QtCore import QSettings
            self._settings = QSettings()
        return self._settings

    def is_enabled(self, identifier):
        val = self.settings.value(f'QCALVIEW/collections/{identifier}/enabled', True)
        return val if isinstance(val, bool) else str(val).lower() not in ('false', 'no', '0', 'off')

    def _changed(self):
        if self.on_change:
            self.on_change()

    def discover(self, enabled_only=False):
        found = []
        if not self.root.exists():
            return found
        for folder in sorted(self.root.iterdir()):
            if not folder.is_dir() or folder.name.startswith('.'):
                continue
            try:
                spec = validate_collection(folder)
                if not enabled_only or self.is_enabled(spec.identifier):
                    found.append(spec)
            except (ValueError, OSError, TypeError) as exc:
                LOG.warning('Invalid QCALVIEW collection %s: %s', folder, exc)
        return found

    def set_enabled(self, identifier, enabled):
        if identifier not in {s.identifier for s in self.discover()}:
            raise CollectionError('Unknown collection: ' + identifier)
        self.settings.setValue(f'QCALVIEW/collections/{identifier}/enabled', bool(enabled))
        self._changed()

    @staticmethod
    def _verify_zip(archive_path):
        with zipfile.ZipFile(archive_path) as archive:
            entries = archive.infolist()
            if not entries or len(entries) > MAX_FILES:
                raise CollectionError('Empty/oversized collection archive')
            total, roots = 0, set()
            for entry in entries:
                name = entry.filename
                path = PurePosixPath(name)
                if not name or name.startswith('/') or '\\' in name or '\x00' in name or any(p in ('.', '..') for p in path.parts) or ':' in name:
                    raise CollectionError('Unsafe ZIP path')
                if len(path.parts) > 6 or len(name) > 350:
                    raise CollectionError('Unsupported archive nesting')
                roots.add(path.parts[0])
                mode = (entry.external_attr >> 16) & 0o170000
                if mode not in (0, stat.S_IFREG, stat.S_IFDIR):
                    raise CollectionError('Links/special files are forbidden')
                if not entry.is_dir() and Path(name).suffix.lower() not in ALLOWED_EXTENSIONS:
                    raise CollectionError('Executable/unsupported ZIP entry: ' + name)
                total += entry.file_size
                if entry.file_size > MAX_SINGLE or total > MAX_BYTES:
                    raise CollectionError('Archive exceeds collection limits')
            if len(roots) != 1:
                raise CollectionError('Archive needs one root folder')
            identifier = roots.pop()
            if not COLLECTION_ID.fullmatch(identifier):
                raise CollectionError('Invalid collection identifier')
            if f'{identifier}/collection.json' not in {e.filename for e in entries}:
                raise CollectionError('collection.json is missing')
            return identifier

    def install_zip(self, archive_path):
        identifier = self._verify_zip(archive_path)
        self.root.mkdir(parents=True, exist_ok=True)
        temp_root = Path(tempfile.mkdtemp(prefix='.install_', dir=str(self.root)))
        final = self.root / identifier
        previous = temp_root / 'previous'
        moved, deployed = False, False
        previously_installed = any(s.identifier == identifier for s in self.discover())
        try:
            with zipfile.ZipFile(archive_path) as zf:
                for item in zf.infolist():
                    target = temp_root.joinpath(*PurePosixPath(item.filename).parts)
                    if item.is_dir():
                        target.mkdir(parents=True, exist_ok=True)
                    else:
                        target.parent.mkdir(parents=True, exist_ok=True)
                        with zf.open(item) as source, target.open('wb') as dest:
                            shutil.copyfileobj(source, dest)
            spec = validate_collection(temp_root / identifier)
            if final.is_symlink():
                raise CollectionError('Refusing to replace a symlink')
            if final.exists():
                final.rename(previous)
                moved = True
            (temp_root / identifier).rename(final)
            deployed = True
            if not previously_installed:
                self.settings.setValue(f'QCALVIEW/collections/{identifier}/enabled', True)
            self._changed()
            return validate_collection(final)
        except Exception:
            if deployed:
                shutil.rmtree(final, ignore_errors=True)
            if moved:
                previous.rename(final)
            self._changed()
            raise
        finally:
            shutil.rmtree(temp_root, ignore_errors=True)

    def remove(self, identifier):
        spec = next((s for s in self.discover() if s.identifier == identifier), None)
        if spec is None:
            raise CollectionError('Unknown collection: ' + identifier)
        folder = self.root / identifier
        if folder.is_symlink() or folder.resolve().parent != self.root:
            raise CollectionError('Unsafe removal path')
        shutil.rmtree(folder)
        self._changed()
