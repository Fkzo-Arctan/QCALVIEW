


from __future__ import annotations
from dataclasses import dataclass
import math
import os


@dataclass(frozen=True)
class ModuleContext:
    api: object
    parent: object
    module_dir: object
    profile_dir: object
    host_package: str = "QCALVIEW"


class QCalViewAPI:
    api_version = 2

    def __init__(self, dock):
        self._dock = dock

    def project_info(self):
        from qgis.core import QgsProject
        project = QgsProject.instance()
        crs = project.crs()
        if not crs.isValid() or crs.isGeographic():
            raise ValueError('QCALVIEW requires a projected, metric project CRS.')

        from qgis.core import Qgis
        if crs.mapUnits() != Qgis.DistanceUnit.Meters:
            raise ValueError('QCALVIEW project CRS must use metres (not feet or degrees).')
        return {'crs_authid': crs.authid(), 'crs_wkt': crs.toWkt(),
                'project_file': project.fileName() or '', 'unit': 'metre'}

    def terrain(self):
        dock = self._dock
        layer = dock.cmb_dem.currentLayer() if hasattr(dock, 'cmb_dem') else None
        if layer is None or not layer.isValid():
            raise ValueError('Select a valid single-band MNT/MNS in Relief.')
        if layer.bandCount() != 1:
            raise ValueError('Terrain source must have exactly one band.')
        return layer

    def settings(self):
        d = self._dock
        from qgis.core import QgsProject
        from ..core._vertical_reference import configured_vertical_crs, raster_vertical_crs, vertical_comparison
        dem = self.terrain()
        camera_vcrs, _ = configured_vertical_crs(QgsProject.instance())
        dem_vcrs = raster_vertical_crs(dem)
        comparison = vertical_comparison(camera_vcrs, dem_vcrs)
        if comparison == 'mismatch':
            raise ValueError('Camera and terrain vertical references are incompatible.')
        return {
            'use_dem_z': bool(d.cb_use_dem_z.isChecked()),
            'curvature_enabled': bool(d.cb_curvature.isChecked()),
            'earth_radius_m': float(d.d_earth_radius_km.value()) * 1000.,
            'refraction_k': 0.0,
            'extrusion_enabled': bool(d.cb_draw_2p5d.isChecked()),
            'extrusion_field': str(d.txt_hfield.text()).strip(),
            'extrusion_default': float(d.d_hdefault.value()),
            'vertical_reference_check': comparison,
            'terrain_crs': dem.crs().authid(),
        }

    def viewpoints(self):



        from qgis.core import QgsPointXY, QgsCoordinateTransform, QgsProject, NULL
        from ..core._camera_layer_ops import (
            _camera_layer, _camera_state_from_feature, _camera_feature_image_path,
            _camera_read_photo_metadata, _camera_resolve_title, _camera_geom_z,
            _camera_feature_value, _camera_read_saved_state,
        )
        dock = self._dock
        layer = _camera_layer(dock)
        if layer is None or not layer.isValid():
            raise ValueError('Choose a valid viewpoints vector layer.')
        project = QgsProject.instance()
        transform = QgsCoordinateTransform(layer.crs(), project.crs(), project)
        out = []
        for feat in layer.getFeatures():
            geom = feat.geometry()
            if geom is None or geom.isEmpty():
                continue
            xy = transform.transform(QgsPointXY(geom.asPoint()))
            image = _camera_feature_image_path(dock, layer, feat)
            meta = _camera_read_photo_metadata(image) if image and os.path.isfile(image) else {}
            state = dict(_camera_state_from_feature(dock, layer, feat, photo_meta=meta or {}) or {})
            state.update((getattr(dock, '_camera_drafts', {}) or {}).get(int(feat.id())) or {})
            raw_name = _camera_resolve_title(dock, layer, feat)
            saved, has_saved, _is_legacy = _camera_read_saved_state(dock, feat.id())
            uid = _camera_feature_value(layer, feat, 'qcv_uid', '')
            uid = str(uid or '{}:{}'.format(layer.id(), feat.id()))
            if uid in {other['uid'] for other in out}:
                uid = '{}:{}'.format(uid, feat.id())
            def f(key, default=0):
                val = state.get(key, default)
                if val in ('', None, NULL):
                    val = default
                return float(val)
            w = int(f('qcv_iw', meta.get('ImageWidth', 0)))
            h = int(f('qcv_ih', meta.get('ImageHeight', 0)))
            if (w <= 1 or h <= 1) and image and os.path.isfile(image):
                from qgis.PyQt.QtGui import QImageReader
                sz = QImageReader(image).size()
                w, h = sz.width(), sz.height()
            if w <= 1 or h <= 1:
                raise ValueError('PDV {}: missing image dimensions'.format(raw_name))
            yaw = f('qcv_yaw')

            if int(feat.id()) == getattr(dock, '_camera_current_fid', None):
                yaw += float(dock.d_yaw_offset.value())
            out.append({
                'uid': uid, 'fid': int(feat.id()), 'name': str(raw_name),
                'x': float(xy.x()), 'y': float(xy.y()),
                'z_geom': _camera_geom_z(feat),
                'azimuth_deg': yaw % 360., 'pitch_deg': f('qcv_pitch'), 'roll_deg': f('qcv_roll'),
                'hfov_deg': f('qcv_hfov', 60), 'vfov_deg': f('qcv_vfov', 40),
                'projection': str(state.get('qcv_proj') or 'PINHOLE').upper(),
                'is_360': bool(int(f('qcv_360'))),
                'altitude_value': f('qcv_alt', 1.7),
                'altitude_absolute': bool(int(f('qcv_altabs'))),
                'image_path': os.path.abspath(str(image)) if image and os.path.isfile(image) else '',
                'image_width': w, 'image_height': h,
                'focal_mm': f('qcv_foc'), 'sensor_width_mm': f('qcv_sens'),
                'offset_h': f('qcv_ofh'), 'offset_v': f('qcv_ofv'),
                'offset_mode': int(f('qcv_ofmd')),
                'max_distance': f('qcv_mdst', 5000),
                'visual_state': saved if has_saved and isinstance(saved, dict) else None,
            })
        if not out:
            raise ValueError('No valid viewpoints found.')
        return out

    def layer_snapshots(self, viewpoints):



        from qgis.core import QgsProject, QgsVectorLayer
        from ..core._camera_layer_ops import (
            _camera_base_layer_ids, _camera_theme_controlled_layer_ids,
            _overlay_read_forced_global_layer_ids, _overlay_read_global_styles,
            _qcv_style_to_dict, _camera_active_theme_scope,
        )
        dock = self._dock
        project = QgsProject.instance()
        base = _camera_base_layer_ids(dock)
        controlled = set(_camera_theme_controlled_layer_ids(dock))
        forced = set(_overlay_read_forced_global_layer_ids(dock))
        scope = _camera_active_theme_scope(dock)
        global_styles = _overlay_read_global_styles(dock)
        current_styles = {}
        for sty in list(getattr(dock, 'layer_styles', []) or []):
            if getattr(sty, 'layer', None) is not None:
                current_styles[sty.layer.id()] = _qcv_style_to_dict(sty)
        per_pdv = {}
        union = []
        for vp in viewpoints:
            state = vp.get('visual_state')
            if state:


                ov = dict(state.get('overrides') or {})
                theme_states = dict(state.get('theme_overrides') or {})
                th = dict(theme_states.get(scope) or {})
                if not th and state.get('theme_scope') == scope:
                    th = dict(state.get('theme_override') or {})
                removed = {str(lid) for lid in ov.get('removed', []) if str(lid) not in controlled}
                removed.update(str(lid) for lid in th.get('removed', [])
                               if str(lid) in controlled and str(lid) not in forced)
                ids = [str(lid) for lid in base if str(lid) not in removed]
                local_add = [str(lid) for lid in ov.get('local_add', [])
                             if str(lid) not in controlled]
                theme_add = [str(lid) for lid in th.get('added', [])
                             if str(lid) in controlled]
                for lid in local_add + theme_add:
                    if lid not in ids:
                        ids.append(lid)
                invis = {str(lid): bool(value) for lid, value in
                         dict(ov.get('visibility') or {}).items() if str(lid) not in controlled}
                invis.update({str(lid): bool(value) for lid, value in
                              dict(th.get('visibility') or {}).items() if str(lid) in controlled})
                ids = [lid for lid in ids if invis.get(lid, True)]
                styles = dict(global_styles)
                styles.update(dict(ov.get('local_styles') or {}))
                styles.update(dict(th.get('local_styles') or {}))
            else:


                ids = [str(lid) for lid, st in current_styles.items() if st.get('visible', True)]
                if not ids:
                    ids = list(base)
                styles = dict(global_styles)
            per_pdv[vp['uid']] = ids
            for lid in ids:
                if lid not in union:
                    union.append(lid)
            vp['_style_overrides'] = {str(k): v for k, v in styles.items() if str(k) in ids}
        layers = {}
        for lid in union:
            lyr = project.mapLayer(lid)
            if not isinstance(lyr, QgsVectorLayer) or not lyr.isValid():
                continue
            sty = dict(global_styles.get(lid) or current_styles.get(lid) or {})
            for vp in viewpoints:
                if lid in vp['_style_overrides']:
                    sty.update(vp['_style_overrides'][lid])
                    break
            layers[lid] = {'name': lyr.name(), 'id': lid, 'style': sty, 'layer': lyr}
        for vp in viewpoints:
            vp.pop('_style_overrides', None)
        return layers, per_pdv

    def render_drape(self, destination, terrain):



        from qgis.core import QgsProject, QgsMapSettings, QgsMapRendererSequentialJob, QgsRectangle
        from qgis.PyQt.QtCore import QSize
        from qgis.PyQt.QtGui import QColor
        dock = self._dock
        cb = getattr(dock, 'cb_drape_rasters', None)
        if cb is None or not cb.isChecked():
            return False
        layer = dock.cmb_drape_raster.currentLayer()
        if layer is None or not layer.isValid():
            return False
        nx, ny = int(terrain['nx']), int(terrain['ny'])
        ratio = min(4096. / max(2, nx-1), 4096. / max(2, ny-1), 1.)
        width = max(2, int(round((nx-1) * ratio)))
        height = max(2, int(round((ny-1) * ratio)))
        settings = QgsMapSettings()
        settings.setDestinationCrs(QgsProject.instance().crs())
        settings.setLayers([layer])
        settings.setExtent(QgsRectangle(terrain['left'], terrain['bottom'],
            terrain['left'] + (nx-1) * terrain['step'],
            terrain['bottom'] + (ny-1) * terrain['step']))
        settings.setOutputSize(QSize(width, height))
        settings.setBackgroundColor(QColor(0,0,0,0))
        job = QgsMapRendererSequentialJob(settings)
        job.start()
        job.waitForFinished()
        image = job.renderedImage()
        if image.isNull() or not image.save(str(destination)):
            raise RuntimeError('Could not render QGIS raster drape.')
        return True


class QCalViewModuleServices:



    def __init__(self, api):
        self._api = api

    def capabilities(self):
        return ('project', 'cameras', 'terrain', 'layers', 'symbols')

    def project(self):
        return dict(self._api.project_info())

    def cameras(self):
        return [dict(entry) for entry in self._api.viewpoints()]

    def terrain(self):
        layer = self._api.terrain()
        extent = layer.extent()
        return {
            'id': str(layer.id()), 'name': str(layer.name()),
            'crs': str(layer.crs().authid()),
            'extent': [float(extent.xMinimum()), float(extent.yMinimum()),
                       float(extent.xMaximum()), float(extent.yMaximum())],
            'width': int(layer.width()), 'height': int(layer.height()),
            'band_count': int(layer.bandCount()),
        }

    def layers(self, viewpoints=None):
        viewpoints = viewpoints or self._api.viewpoints()
        layers, per_camera = self._api.layer_snapshots(viewpoints)

        public_layers = {
            lid: {key: value for key, value in record.items() if key != 'layer'}
            for lid, record in layers.items()
        }
        return public_layers, per_camera

    def symbols(self):
        from ..core._schematic_symbols import get_symbol_library
        library = get_symbol_library(self._api._dock._plugin_dir)
        return [dict(definition) for definition in library.definitions()]


def _service(self, name):
    services = QCalViewModuleServices(self)
    allowed = {
        'project': services.project,
        'cameras': services.cameras,
        'terrain': services.terrain,
        'layers': services.layers,
        'symbols': services.symbols,
    }
    try:
        return allowed[str(name)]
    except KeyError:
        raise ValueError('Unknown QCALVIEW public service: ' + str(name))

QCalViewAPI.service = _service
QCalViewAPI.capabilities = lambda self: QCalViewModuleServices(self).capabilities()
