


import logging
import math
from .geometry import intersect_ground, planar_centroid, split_pano_path
from ...core._compat import QC
from ...core._monoplot_ops import _monoplot_current_camera_context, _monoplot_angles_from_uv, _monoplot_overlay_shift
from qgis.PyQt.QtCore import QVariant
from qgis.PyQt.QtGui import QColor, QPen, QPainterPath
from qgis.core import (
    QgsCoordinateTransform, QgsFeature, QgsField, QgsGeometry, QgsPointXY,
    QgsProject, QgsRasterLayer, QgsRectangle, QgsVectorLayer,
)
from qgis.gui import QgsRubberBand, QgsVertexMarker

MODES = ('point', 'line', 'polygon', 'locate')


class GroundRaster:


    def __init__(self, layer, crs):
        if not isinstance(layer, QgsRasterLayer) or not layer.isValid() or layer.bandCount() < 1:
            raise ValueError('MNT numérique valide requis dans Relief')
        self.layer = layer
        self.provider = layer.dataProvider()
        if self.provider is None or not self.provider.isValid():
            raise ValueError('Fournisseur raster indisponible')
        self.transform = (QgsCoordinateTransform(crs, layer.crs(), QgsProject.instance())
                          if crs != layer.crs() else None)

    def __call__(self, x, y):
        try:
            p = QgsPointXY(float(x), float(y))
            if self.transform is not None:
                p = self.transform.transform(p)
            value, valid = self.provider.sample(p, 1)
            z = float(value)
            return z if valid and math.isfinite(z) else None
        except (RuntimeError, ValueError, TypeError, OverflowError):
            return None


class PhotoDigitizeController:
    def __init__(self, dock, status_label, step_widget):
        self.dock = dock
        self.label = status_label
        self.step_widget = step_widget
        self.mode = None
        self.points_uv = []
        self.points_xyz = []
        self.finished = False
        self.context = None
        self.dem_layer_id = None
        self.pdv_signature = None
        self.viewer = None
        self.photo_items = []
        self.canvas_band = None
        self.canvas_marker = None

    def _status(self, message):
        self.label.setText(str(message))

    def _remove_graphics(self):
        for item in self.photo_items:
            try:
                sc = item.scene()
                if sc is not None:
                    sc.removeItem(item)
            except (AttributeError, RuntimeError):
                logging.getLogger(__name__).debug('Ignored recoverable exception', exc_info=True)
        self.photo_items.clear()
        canvas = self.dock.iface.mapCanvas()
        if self.canvas_band is not None:
            try: canvas.scene().removeItem(self.canvas_band)
            except (RuntimeError, AttributeError): logging.getLogger(__name__).debug('Ignored recoverable exception', exc_info=True)
            self.canvas_band = None
        if self.canvas_marker is not None:
            try: canvas.scene().removeItem(self.canvas_marker)
            except (RuntimeError, AttributeError): logging.getLogger(__name__).debug('Ignored recoverable exception', exc_info=True)
            self.canvas_marker = None

    def _clear_points(self):
        self.points_uv = []
        self.points_xyz = []
        self.finished = False
        self._remove_graphics()

    def stop(self, *_args):
        self.mode = None
        if self.dock._image_pick_mode == 'photo_digitize':
            self.dock._image_pick_mode = None
        for v in (self.viewer, getattr(self.dock, 'viewer', None)):
            try:
                if v is not None:
                    v.set_image_pick_active(False)
            except (RuntimeError, AttributeError):
                logging.getLogger(__name__).debug('Ignored recoverable exception', exc_info=True)
        self._clear_points()
        self._status('Outil arrêté. Les géométries créées dans QGIS sont conservées.')

    def activate(self, mode):
        if mode not in MODES:
            raise ValueError('Mode inconnu')
        self._clear_points()
        dock = self.dock
        if dock._image_pick_mode and dock._image_pick_mode != 'photo_digitize':
            self._status('Terminer l’outil interactif actuel avant de numériser.')
            return False
        if getattr(dock, 'image', None) is None:
            self._status('Une véritable photographie est requise : chargez une image dans le PDV.')
            return False
        dem = dock.cmb_dem.currentLayer()
        if not isinstance(dem, QgsRasterLayer) or not dem.isValid():
            self._status('Sélectionnez un MNT dans l’onglet Relief.')
            return False
        ctx = _monoplot_current_camera_context(dock)
        if not ctx or ctx.get('z_sampler_raw') is None:
            self._status('Impossible de lire la caméra ou le terrain. Vérifiez le PDV et le MNT.')
            return False
        if ctx['cam_crs'].isGeographic():
            self._status('Pour la numérisation, utilisez un SCR de travail projeté en mètres (ex. EPSG:2154).')
            return False
        camera_ground = GroundRaster(dem, ctx['cam_crs'])(ctx['cam_pt'].x(), ctx['cam_pt'].y())
        if camera_ground is None:
            self._status('Point de vue hors du MNT ou sur une cellule NoData.')
            return False

        from ...core._vertical_reference import camera_z
        ctx['cam_z'] = camera_z(camera_ground, dock.d_camheight.value(), bool(dock.cb_alt_absolute.isChecked()))
        self.context = ctx
        self.pdv_signature = (ctx['layer'].id(), int(ctx['feat'].id()))
        self.dem_layer_id = dem.id()
        self.mode = mode
        self.viewer = dock.open_viewer()
        if self.viewer is None:
            self.mode = None
            self._status('Ouvrez une photographie valide dans QCALVIEW.')
            return False
        dock._image_pick_mode = 'photo_digitize'
        self.viewer.set_image_pick_active(True)
        self._status('Cliquez dans la photographie. Terminer pour figer le tracé, puis Localiser ou Créer dans QGIS. Utiliser un MNT de terrain (pas un MNS de toiture).')
        return True

    def _check_context(self):
        if not self.context:
            raise ValueError('Activez d’abord un mode de numérisation')
        cur = _monoplot_current_camera_context(self.dock)
        if not cur or (cur['layer'].id(), int(cur['feat'].id())) != self.pdv_signature:
            self.stop()
            raise ValueError('PDV changé : recommencez le tracé pour éviter des positions incohérentes')
        dem = self.dock.cmb_dem.currentLayer()
        if dem is None or dem.id() != self.dem_layer_id:
            self.stop()
            raise ValueError('MNT modifié : recommencez le tracé')
        return dem

    def accept_uv(self, u, v):
        if self.mode is None or self.finished:
            return False
        try:
            dem = self._check_context()
            ctx = self.context
            u, v = float(u), float(v)
            if not (0 <= u < ctx['width'] and 0 <= v < ctx['height']):
                raise ValueError('Point photo hors image')
            offx, offy = _monoplot_overlay_shift(self.dock, ctx['width'], ctx['height'])
            source_u, source_v = u - offx, v - offy
            if ctx['is360']:
                source_u %= float(ctx['width'])
            az, elev = _monoplot_angles_from_uv(self.dock, source_u, source_v, ctx)
            ray = intersect_ground(
                ctx['cam_pt'].x(), ctx['cam_pt'].y(), ctx['cam_z'], az, elev,
                GroundRaster(dem, ctx['cam_crs']),
                max_distance=min(float(ctx['maxdist']), 30000.0),
                step=float(self.step_widget.value()),
            )
            if ray is None:
                self._status('Pas d’intersection fiable sur le MNT (ciel, NoData ou hors portée). Choisissez un autre pixel.')
                return False
            self.points_uv.append((u, v))
            self.points_xyz.append(ray)
            self._refresh_graphics()
            self._status(f'{len(self.points_xyz)} point(s) — dernier point : X {ray[0]:.2f}, Y {ray[1]:.2f}, D {ray[3]:.1f} m. Tracé provisoire, à vérifier sur orthophoto.')
            if self.mode == 'point':
                self.finish()
            return True
        except (ValueError, RuntimeError, TypeError) as exc:
            self._status(str(exc))
            return False

    def undo(self):
        if self.points_xyz:
            self.points_xyz.pop()
            self.points_uv.pop()
            self.finished = False
            self._refresh_graphics()
            self._status(f'{len(self.points_xyz)} point(s).')

    def clear(self):
        self._clear_points()
        self._status('Tracé effacé, vous pouvez continuer à cliquer dans la photo.')

    def finish(self):
        min_points = {'point': 1, 'line': 2, 'polygon': 3, 'locate': 1}
        if self.mode is None or len(self.points_xyz) < min_points[self.mode]:
            self._status('Nombre de points insuffisant pour terminer le tracé.')
            return False
        self.finished = True
        self._refresh_graphics()
        self._status('Tracé terminé : Localiser sur carte ou Créer dans QGIS. La géométrie produite reste indicative et éditable sur l’orthophoto.')
        return True

    def _xy(self):
        return [(p[0], p[1]) for p in self.points_xyz]

    def _map_points(self):
        canvas = self.dock.iface.mapCanvas()
        canvas_crs = canvas.mapSettings().destinationCrs()
        transform = (QgsCoordinateTransform(self.context['cam_crs'], canvas_crs, QgsProject.instance())
                     if self.context['cam_crs'] != canvas_crs else None)
        points = [QgsPointXY(x, y) for x, y in self._xy()]
        return [transform.transform(p) for p in points] if transform else points

    def _refresh_graphics(self):
        self._remove_graphics()
        ctx = self.context
        if not ctx or not self.points_xyz:
            return
        try:
            viewer = self.viewer
            if viewer is not None and viewer._pix.pixmap() is not None:
                pm = viewer._pix.pixmap()
                sx = float(pm.width()) / float(ctx['width'])
                sy = float(pm.height()) / float(ctx['height'])
                pen = QPen(QColor(255, 176, 0, 255))
                pen.setWidth(3)
                pen.setCosmetic(True)
                for piece in split_pano_path(self.points_uv, ctx['width'], ctx['is360'], self.finished and self.mode in ('polygon','locate')):
                    path = QPainterPath()
                    path.moveTo(piece[0][0] * sx, piece[0][1] * sy)
                    for u, v in piece[1:]:
                        path.lineTo(u * sx, v * sy)
                    item = viewer._scene.addPath(path, pen)
                    item.setZValue(75)
                    self.photo_items.append(item)
                for u, v in self.points_uv:
                    marker = viewer._scene.addEllipse(u * sx - 3, v * sy - 3, 6, 6, pen)
                    marker.setZValue(76)
                    self.photo_items.append(marker)
        except (AttributeError, RuntimeError):
            logging.getLogger(__name__).debug('Ignored recoverable exception', exc_info=True)
        try:
            pts = self._map_points()
            canvas = self.dock.iface.mapCanvas()
            if len(pts) == 1 or self.mode in ('point', 'locate'):
                xy = pts[0] if len(pts) == 1 else QgsPointXY(*planar_centroid([(p.x(), p.y()) for p in pts]))
                marker = QgsVertexMarker(canvas)
                marker.setCenter(xy)
                marker.setColor(QColor(255, 145, 0))
                marker.setIconSize(16)
                marker.setPenWidth(3)
                self.canvas_marker = marker
            if len(pts) > 1:
                band_type = QC.QgsWkbTypes_GeometryType_LineGeometry
                band = QgsRubberBand(canvas, band_type)
                band.setColor(QColor(255, 145, 0, 230))
                band.setWidth(3)
                for p in pts:
                    band.addPoint(p, False)
                if self.finished and self.mode in ('polygon', 'locate') and len(pts) >= 3:
                    band.addPoint(pts[0], False)
                band.show()
                self.canvas_band = band
        except (RuntimeError, AttributeError):
            logging.getLogger(__name__).debug('Ignored recoverable exception', exc_info=True)

    def locate(self):
        if not self.points_xyz:
            self._status('Aucun élément à localiser. Cliquez dans la photographie.')
            return
        try:
            pts = self._map_points()
            canvas = self.dock.iface.mapCanvas()
            xy = planar_centroid([(p.x(), p.y()) for p in pts])
            x, y = xy

            envelope = QgsRectangle(min(p.x() for p in pts), min(p.y() for p in pts),
                                    max(p.x() for p in pts), max(p.y() for p in pts))
            if envelope.width() < 70 and envelope.height() < 70:
                envelope = QgsRectangle(x - 65, y - 65, x + 65, y + 65)
            else:
                envelope.scale(1.4)
            canvas.setExtent(envelope)
            canvas.refresh()
            self._status(f'Localisation indicative : {x:.1f} / {y:.1f} dans le SCR du canevas. Affinez sur orthophoto.')
        except (RuntimeError, AttributeError, ValueError) as exc:
            self._status(f'Localisation impossible : {exc}')

    def create(self):
        if not self.finished and not self.finish():
            return None
        try:
            pts = [QgsPointXY(x, y) for x, y in self._xy()]
            mode = self.mode
            if mode == 'locate':
                x, y = planar_centroid(self._xy())
                geometry = QgsGeometry.fromPointXY(QgsPointXY(x, y))
                geom_type = 'Point'
            elif mode == 'point':
                geometry = QgsGeometry.fromPointXY(pts[0])
                geom_type = 'Point'
            elif mode == 'line':
                geometry = QgsGeometry.fromPolylineXY(pts)
                geom_type = 'LineString'
            else:
                geometry = QgsGeometry.fromPolygonXY([pts + [pts[0]]])
                geom_type = 'Polygon'
                if not geometry.isGeosValid():
                    self._status('Contour croisé ou invalide : corrigez le tracé avant la création.')
                    return None
            layer = QgsVectorLayer(geom_type, f'QCALVIEW — relevé photo ({geom_type})', 'memory')
            if not layer.isValid():
                raise ValueError('Impossible de créer une couche temporaire QGIS')
            layer.setCrs(self.context['cam_crs'])
            layer.dataProvider().addAttributes([
                QgsField('pdv', QVariant.String),
                QgsField('image', QVariant.String),
                QgsField('mnt', QVariant.String),
                QgsField('methode', QVariant.String),
                QgsField('distance_m', QVariant.Double),
                QgsField('remarque', QVariant.String),
            ])
            layer.updateFields()
            feature = QgsFeature(layer.fields())
            feature.setGeometry(geometry)
            feature.setAttributes([
                str(self.context.get('pdv_name') or self.context['feat'].id()),
                str(getattr(self.dock, 'photo_path', '') or ''),
                str(self.dock.cmb_dem.currentLayer().name()),
                'photo_sol_MNT',
                round(sum(p[3] for p in self.points_xyz) / len(self.points_xyz), 1),
                'Localisation indicative; verifier/editer sur orthophoto; non topographique',
            ])
            ok, _ = layer.dataProvider().addFeatures([feature])
            if not ok:
                raise ValueError('Ajout de la géométrie refusé par le fournisseur mémoire')
            layer.updateExtents()
            QgsProject.instance().addMapLayer(layer)
            self.locate()
            self._status('Couche temporaire créée dans QGIS. Éditez-la sur orthophoto, puis sauvegardez-la en GeoPackage pour la conserver.')
            self.stop_edit_only()
            return layer
        except (ValueError, RuntimeError, AttributeError) as exc:
            self._status(f'Création impossible : {exc}')
            return None

    def stop_edit_only(self):
        if self.dock._image_pick_mode == 'photo_digitize':
            self.dock._image_pick_mode = None
        try:
            if self.viewer is not None:
                self.viewer.set_image_pick_active(False)
        except (RuntimeError, AttributeError):
            logging.getLogger(__name__).debug('Ignored recoverable exception', exc_info=True)
        self.mode = None

    def select_nearby_polygons(self, radius_m=20.0):
        if not self.points_xyz:
            self._status('Dessinez d’abord un motif pour rechercher des objets SIG à proximité.')
            return 0
        try:
            center = planar_centroid(self._xy())
            r = float(radius_m)
            picked = 0
            for layer in QgsProject.instance().mapLayers().values():
                if not isinstance(layer, QgsVectorLayer) or not layer.isValid():
                    continue
                from qgis.core import QgsWkbTypes, QgsFeatureRequest
                if layer.geometryType() != QC.QgsWkbTypes_GeometryType_PolygonGeometry:
                    continue
                tr = (QgsCoordinateTransform(self.context['cam_crs'], layer.crs(), QgsProject.instance())
                      if layer.crs() != self.context['cam_crs'] else None)
                local_ctr = QgsPointXY(*center)
                if tr is not None:
                    local_ctr = tr.transform(local_ctr)


                if layer.crs().isGeographic():


                    approx_delta = r / 100000.0
                    rect = QgsRectangle(local_ctr.x() - approx_delta,
                                        local_ctr.y() - approx_delta,
                                        local_ctr.x() + approx_delta,
                                        local_ctr.y() + approx_delta)
                else:
                    rect = QgsRectangle(local_ctr.x() - r, local_ctr.y() - r,
                                        local_ctr.x() + r, local_ctr.y() + r)
                test_features = layer.getFeatures(QgsFeatureRequest().setFilterRect(rect))
                nearest = None
                best = r
                for feature in test_features:
                    geometry = QgsGeometry(feature.geometry())
                    if geometry.isNull():
                        continue
                    if layer.crs() != self.context['cam_crs']:
                        geometry.transform(QgsCoordinateTransform(layer.crs(), self.context['cam_crs'], QgsProject.instance()))
                    d = geometry.distance(QgsGeometry.fromPointXY(QgsPointXY(*center)))
                    if d <= best:
                        nearest = int(feature.id()); best = d
                if nearest is not None:
                    layer.selectByIds([nearest])
                    picked += 1
            self._status(f'{picked} couche(s) avec un polygone proche sélectionné(s). Vérifiez les candidats sur l’orthophoto.')
            return picked
        except (RuntimeError, ValueError, AttributeError) as exc:
            self._status(f'Recherche SIG impossible : {exc}')
            return 0
