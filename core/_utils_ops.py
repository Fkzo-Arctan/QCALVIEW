from ._exceptions import qcv_suppress_exception as _qcv_suppress
from ._i18n import tr
from ._compat import QC, dialog_exec, QShortcut, enum_int
from qgis.PyQt import uic
from ._log import qcv_log
from ._image_io import load_working_image, read_qimage_region, read_scaled_for_owner, PhotoReadError
import os, json, math, re
from functools import lru_cache
from html import escape
import numpy as np
from qgis.PyQt.QtCore import Qt, QSize, QPoint, QTimer, QElapsedTimer, QRect, QRectF, pyqtSignal, QEvent, QSettings
from qgis.PyQt.QtGui import QImage, QPainter, QPen, QColor, QPixmap, QFont, QKeySequence, QTransform, QBrush
from qgis.PyQt.QtWidgets import (
    QDockWidget, QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton,
    QFileDialog, QComboBox, QSpinBox, QDoubleSpinBox, QCheckBox, QListWidget,
    QListWidgetItem, QColorDialog, QGroupBox, QFormLayout, QLineEdit, QScrollArea,
    QDialog, QGraphicsView, QGraphicsScene, QGraphicsPixmapItem, QGraphicsItem, QGraphicsItemGroup, QGraphicsRectItem, QGraphicsSimpleTextItem, QSizePolicy,
    QSlider, QDialogButtonBox, QFrame, QMessageBox,
    QTableWidgetItem
)
from qgis.core import (
    QgsProject, QgsCoordinateReferenceSystem, QgsCoordinateTransform,
    QgsWkbTypes, QgsPointXY, QgsFeature, QgsGeometry, QgsMapLayerProxyModel,
    QgsRasterLayer, QgsVectorLayer, QgsRenderContext, QgsMapThemeCollection,
    QgsCategorizedSymbolRenderer, QgsGraduatedSymbolRenderer, QgsLineSymbol,
    QgsExpression, QgsExpressionContext, QgsExpressionContextUtils
)
from qgis.gui import QgsMapLayerComboBox, QgsRubberBand, QgsVertexMarker, QgsMapTool
from ._layerstyle import LayerStyle
from ._height_fields import height_field_issue, configured_height_field
from ._dialogs_ops import QInputDialogWithDefault
from ._schematic_symbols import get_symbol_library
from ._schematic_ui import (
    populate_symbol_combo, browse_symbol_library, edit_symbol_params, select_symbol_assets,
    populate_type_combo, populate_family_combo, symbol_taxonomy, filter_assets_for_context,
)
from ._schematic_tools import calculate_hedge_occlusion_dialog
from ._qgis_style_export import apply_qcalview_style_to_qgis
from ._camera_layer_ops import (
    _overlay_store_global_style, _overlay_set_layer_global, _overlay_is_layer_global,
    _overlay_remove_layer_globally, _overlay_autosave_current_visual_state,
    _overlay_read_global_layer_ids, _overlay_read_forced_global_layer_ids,
    _overlay_read_global_styles, _overlay_apply_global_style,
    _overlay_store_theme_avr_style, _overlay_store_theme_avr_styles,
    _overlay_apply_theme_avr_style, _overlay_active_theme_name,
    _camera_theme_controlled_layer_ids, _camera_theme_style_names,
)
from ..projector import hfov_from_focal_sensor, vfov_from_hfov_ratio

def _opacity_factor(value, default=1.0):

    try:
        v = float(value)
        if v > 1.0 and v <= 100.0:
            v /= 100.0
        if not math.isfinite(v):
            return float(default)
        return max(0.0, min(1.0, v))
    except Exception:
        return float(default)

def _qgis_style_opacity(layer, renderer=None, symbol=None, fallback=1.0):



    factors = []
    for obj in (layer, renderer, symbol):
        if obj is None:
            continue
        try:
            attr = getattr(obj, 'opacity', None)
            raw = attr() if callable(attr) else attr
            if raw is None:
                continue
            factors.append(_opacity_factor(raw, 1.0))
        except Exception as _qcv_exc:
            _qcv_suppress(_qcv_exc, "core/_utils_ops.py:qgis_opacity")
    if not factors:
        return _opacity_factor(fallback, 1.0)
    op = 1.0
    for value in factors:
        op *= float(value)
    return max(0.0, min(1.0, op))

def _read_metadata_text_head(path: str, max_bytes: int = 4 * 1024 * 1024) -> str:

    try:
        with open(path, "rb") as f:
            return f.read(int(max_bytes)).decode("utf-8", errors="ignore")
    except Exception:
        return ""

def _parse_xmp_absolute_altitude(path) -> float | None:

    try:
        text = _read_metadata_text_head(path)
        m = re.search(r"(?:drone-dji:)?AbsoluteAltitude[^0-9\-\.]*(-?\d+(?:\.\d+)?)", text, re.I)
        if m:
            return float(m.group(1))
    except Exception as _qcv_exc:
        _qcv_suppress(_qcv_exc, "core/_utils_ops.py:85")
    return None

def _photo_covers_full_sphere(meta):
    """Check explicitly declared GPano coverage for an equirectangular photo."""
    try:
        full_width = int(meta.get('FullPanoWidthPixels') or 0)
        full_height = int(meta.get('FullPanoHeightPixels') or 0)
        width = int(meta.get('CroppedAreaImageWidthPixels') or meta.get('ImageWidth') or 0)
        height = int(meta.get('CroppedAreaImageHeightPixels') or meta.get('ImageHeight') or 0)
        left = int(meta.get('CroppedAreaLeftPixels') or 0)
        top = int(meta.get('CroppedAreaTopPixels') or 0)
    except (TypeError, ValueError, OverflowError):
        return False
    return full_width > 0 and full_height > 0 and (width, height) == (full_width, full_height) and left == top == 0


def _parse_xmp_gpano_projection(jpeg_path: str) -> dict:

    out = {}
    try:
        text = _read_metadata_text_head(jpeg_path)

        keys = [
            "ProjectionType", "UsePanoramaViewer",
            "FullPanoWidthPixels", "FullPanoHeightPixels",
            "CroppedAreaImageWidthPixels", "CroppedAreaImageHeightPixels",
            "CroppedAreaLeftPixels", "CroppedAreaTopPixels",
        ]
        for k in keys:
            m = re.search(rf"GPano:{k}\s*>\s*(?P<value>[^<]+)\s*<", text, flags=re.I)
            if not m:
                m = re.search(rf"""GPano:{k}\s*=\s*(?P<quote>['"])(?P<value>.*?)(?P=quote)""",
                              text, flags=re.I)
            if not m:
                continue
            val = m.group('value').strip()
            if k.endswith("Pixels"):
                try:
                    out[k] = int(float(val))
                except (TypeError, ValueError, OverflowError):
                    out[k] = val
            elif k == "UsePanoramaViewer":
                out[k] = val.lower() in ("true", "1", "yes")
            else:
                out[k] = val
    except Exception as _qcv_exc:
        _qcv_suppress(_qcv_exc, "core/_utils_ops.py:114")
    return out

def _rat_to_float(x, default=None):
    try:
        if hasattr(x, "numerator") and hasattr(x, "denominator") and x.denominator != 0:
            return float(x.numerator) / float(x.denominator)
        if isinstance(x, tuple) and len(x) == 2 and x[1]:
            return float(x[0]) / float(x[1])
        if isinstance(x, (int, float)):
            return float(x)
    except Exception as _qcv_exc:
        _qcv_suppress(_qcv_exc, "core/_utils_ops.py:126")
    return default

def _mm_per_unit(res_unit: int) -> float:

    if res_unit == 2:
        return 25.4
    if res_unit == 3:
        return 10.0
    if res_unit == 4:
        return 1.0
    if res_unit == 5:
        return 0.001
    return 0.0

def _sensor_from_fpr(img_w_px, img_h_px, xres, yres, unit) -> tuple:

    mm_per = _mm_per_unit(int(unit or 0))
    if mm_per <= 0:
        return (None, None, None, None)
    xres = _rat_to_float(xres, 0.0) or 0.0
    yres = _rat_to_float(yres, 0.0) or 0.0
    if xres <= 0 or yres <= 0:
        return (None, None, None, None)
    px_pitch_x = mm_per / xres
    px_pitch_y = mm_per / yres
    sw = float(img_w_px) * px_pitch_x
    sh = float(img_h_px) * px_pitch_y
    return (sw, sh, px_pitch_x, px_pitch_y)

def _parse_xmp_relative_altitude(path) -> float | None:

    try:
        text = _read_metadata_text_head(path)
        m = re.search(r"(?:drone-dji:)?RelativeAltitude[^0-9\-\.]*(-?\d+(?:\.\d+)?)", text, re.I)
        if m:
            return float(m.group(1))
    except Exception as _qcv_exc:
        _qcv_suppress(_qcv_exc, "core/_utils_ops.py:164")
    return None

def read_exif(path):

    out = {
        'ImageWidth': None, 'ImageHeight': None,
        'FocalLength': None, 'FocalLength35mmEq': None,
        'SensorWidthMM': None, 'SensorHeightMM': None,
        'PixelPitchMM_X': None, 'PixelPitchMM_Y': None,
        'Azimuth': None, 'AltitudeMSL': None, 'RelativeAltitudeAGL': None,
        'CameraMake': None, 'CameraModel': None,
    }
    try:
        from PIL import Image, ExifTags
        _old_max_pixels = getattr(Image, 'MAX_IMAGE_PIXELS', None)
        try:
            Image.MAX_IMAGE_PIXELS = None
            with Image.open(path) as img:
                out['ImageWidth'], out['ImageHeight'] = img.size


                try:
                    exif = img._getexif() or {}
                except Exception:
                    try:
                        exif = dict(img.getexif().items()) or {}
                    except Exception:
                        exif = {}
        finally:
            try:
                Image.MAX_IMAGE_PIXELS = _old_max_pixels
            except Exception as _qcv_exc:
                _qcv_suppress(_qcv_exc, "core/_utils_ops.py:200")

        TAGS = ExifTags.TAGS
        GPSTAGS = getattr(ExifTags, "GPSTAGS", {})
        name2id = {name: tid for tid, name in TAGS.items()}

        def get(tagname, default=None):
            tid = name2id.get(tagname)
            return exif.get(tid, default)


        out['CameraMake'] = get('Make', None)
        out['CameraModel'] = get('Model', None)


        out['FocalLength'] = _rat_to_float(get('FocalLength', None), None)
        w = get('ExifImageWidth', None) or get('ImageWidth', None)
        h = get('ExifImageHeight', None) or get('ImageLength', None)
        wv = _rat_to_float(w, None); hv = _rat_to_float(h, None)
        if isinstance(wv, (int, float)) and wv > 0: out['ImageWidth'] = int(wv)
        if isinstance(hv, (int, float)) and hv > 0: out['ImageHeight'] = int(hv)
        xres = get('FocalPlaneXResolution', None)
        yres = get('FocalPlaneYResolution', None)
        unit = get('FocalPlaneResolutionUnit', None)
        sw, sh, ppx, ppy = _sensor_from_fpr(out['ImageWidth'] or 0, out['ImageHeight'] or 0, xres, yres, unit)
        out['SensorWidthMM'] = sw; out['SensorHeightMM'] = sh
        out['PixelPitchMM_X'] = ppx; out['PixelPitchMM_Y'] = ppy
        f35 = _rat_to_float(get('FocalLengthIn35mmFilm', None), None)
        if isinstance(f35, (int, float)) and f35 > 0:
            out['FocalLength35mmEq'] = float(f35)
            if (not out['SensorWidthMM']) and out['FocalLength']:
                try:
                    out['SensorWidthMM'] = float(out['FocalLength']) * 36.0 / float(f35)
                except Exception as _qcv_exc:
                    _qcv_suppress(_qcv_exc, "core/_utils_ops.py:240")

        if (out['FocalLength'] and out['SensorWidthMM']):
            try:
                out['FocalLength35mmEq'] = float(out['FocalLength']) * 36.0 / float(out['SensorWidthMM'])
            except Exception as _qcv_exc:
                _qcv_suppress(_qcv_exc, "core/_utils_ops.py:247")

        gps = get('GPSInfo', None)
        if isinstance(gps, dict):
            gps_named = { (GPSTAGS.get(k, k)): v for k, v in gps.items() }

            alt = gps_named.get('GPSAltitude')
            alt_ref = gps_named.get('GPSAltitudeRef')
            alt_m = _rat_to_float(alt, None)
            if isinstance(alt_m, (int, float)):
                if alt_ref in (1, b'\\x01'):
                    alt_m = -abs(float(alt_m))
                out['AltitudeMSL'] = float(alt_m)

            imgdir = gps_named.get('GPSImgDirection')
            az = _rat_to_float(imgdir, None)
            if isinstance(az, (int, float)):
                out['Azimuth'] = float(az) % 360.0


        agl = _parse_xmp_relative_altitude(path)
        if isinstance(agl, (int, float)):
            out['RelativeAltitudeAGL'] = float(agl)

        abs_alt = _parse_xmp_absolute_altitude(path)
        if isinstance(abs_alt, (int, float)) and out['AltitudeMSL'] is None:
            out['AltitudeMSL'] = float(abs_alt)


        gp = _parse_xmp_gpano_projection(path)
        if gp:

            proj = gp.get("ProjectionType")
            if proj:
                out["Projection"] = proj.lower()

            for k in ("UsePanoramaViewer",
                      "FullPanoWidthPixels", "FullPanoHeightPixels",
                      "CroppedAreaImageWidthPixels", "CroppedAreaImageHeightPixels",
                      "CroppedAreaLeftPixels", "CroppedAreaTopPixels"):
                if k in gp:
                    out[k] = gp[k]

    except Exception as _qcv_exc:
        _qcv_suppress(_qcv_exc, "core/_utils_ops.py:303")

    return out

class FmvViewerWindow(QWidget):
    def __init__(self):
        super().__init__()
        self.setWindowTitle(tr('QCALVIEW — Viewer'))
        self.label = QLabel(tr('Preview'))
        self.label.setAlignment(QC.Qt_AlignmentFlag_AlignCenter)
        v = QVBoxLayout(self)
        v.addWidget(self.label, 1)
        self._last_img = None
        self.resize(1000, 600)

    def update_image(self, qimage):
        self._last_img = QImage(qimage)
        self._refresh()

    def sync_pdv_controls(self):
        owner = getattr(self, '_owner', None)
        combo = getattr(self, '_cmb_pdv', None)
        src = getattr(owner, 'cmb_cam_feature', None) if owner is not None else None
        if combo is None or src is None:
            return
        self._pdv_sync_guard = True
        try:
            combo.blockSignals(True)
            combo.clear()
            for i in range(src.count()):
                combo.addItem(tr(src.itemText(i)), src.itemData(i))
            fid = getattr(owner, '_camera_current_fid', None)
            idx = combo.findData(int(fid)) if fid is not None else src.currentIndex()
            if idx >= 0:
                combo.setCurrentIndex(idx)
            combo.blockSignals(False)
        finally:
            try: combo.blockSignals(False)
            except Exception as _qcv_exc: _qcv_suppress(_qcv_exc, "core/_utils_ops.py:343")
            self._pdv_sync_guard = False

    def _on_viewer_pdv_changed(self, index):
        if getattr(self, '_pdv_sync_guard', False):
            return
        owner = getattr(self, '_owner', None)
        combo = getattr(self, '_cmb_pdv', None)
        if owner is None or combo is None or index < 0:
            return
        try:
            fid = combo.itemData(index)
            owner._camera_select_combo_feature_by_fid(int(fid), autoload=True)
            self.sync_pdv_controls()
            self.update_info()
        except Exception as _qcv_exc:
            _qcv_suppress(_qcv_exc, "core/_utils_ops.py:358")

    def _navigate_pdv(self, delta):
        owner = getattr(self, '_owner', None)
        if owner is None:
            return
        try:
            if int(delta) < 0: owner._camera_prev_feature()
            else: owner._camera_next_feature()
            self.sync_pdv_controls()
        except Exception as _qcv_exc:
            _qcv_suppress(_qcv_exc, "core/_utils_ops.py:369")

    def _on_live_toggled(self, checked):
        owner = getattr(self, '_owner', None)
        if owner is not None:
            try:
                owner._camera_set_live_enabled(bool(checked))
            except Exception:
                owner._camera_live_enabled = bool(checked)

    def _refresh_from_owner(self):
        owner = getattr(self, '_owner', None)
        if owner is None:
            return
        try:
            owner._camera_refresh_current_view(force=True)
        except Exception:
            try: owner.force_refresh_now()
            except Exception as _qcv_exc: _qcv_suppress(_qcv_exc, "core/_utils_ops.py:385")

    def resizeEvent(self, ev):
        super().resizeEvent(ev); self._refresh()

    def _refresh(self):
        if self._last_img is None: return
        pix = QPixmap.fromImage(self._last_img)
        self.label.setPixmap(pix.scaled(self.label.size(), QC.Qt_AspectRatioMode_KeepAspectRatio, QC.Qt_TransformationMode_SmoothTransformation))

def _deg(self, spin):
    spin.setRange(-359.0, 359.0); spin.setSingleStep(0.1); spin.setDecimals(2)

def _request_live_preview(self, *_args):



    if bool(getattr(self, '_processing_runtime', False)):
        return False
    if not bool(getattr(self, '_camera_live_enabled', False)):
        return False
    try:
        self.render_preview()
        return True
    except Exception as _qcv_exc:
        _qcv_suppress(_qcv_exc, 'core/_utils_ops.py:live-preview')
        return False

def _begin_render_field_edit(self, widget=None):

    try:
        key = id(widget) if widget is not None else -1
        active = getattr(self, '_render_edit_widgets', None)
        if not isinstance(active, set):
            active = set()
            self._render_edit_widgets = active
        active.add(key)
        self._render_edit_pending = True
        try:
            self.debounce.stop()
        except Exception as _qcv_exc:
            _qcv_suppress(_qcv_exc, "core/_utils_ops.py:423")
        try:
            if hasattr(self, '_hq_render_timer'):
                self._hq_render_timer.stop()
        except Exception as _qcv_exc:
            _qcv_suppress(_qcv_exc, "core/_utils_ops.py:428")
        try:
            sched = getattr(self, 'render_scheduler', None)
            if sched is not None:
                if getattr(sched, 'debounce_timer', None) is not None:
                    sched.debounce_timer.stop()
                if getattr(sched, 'quality_restore_timer', None) is not None:
                    sched.quality_restore_timer.stop()
        except Exception as _qcv_exc:
            _qcv_suppress(_qcv_exc, "core/_utils_ops.py:437")
    except Exception as _qcv_exc:
        _qcv_suppress(_qcv_exc, "core/_utils_ops.py:439")

def _end_render_field_edit(self, widget=None):

    try:
        active = getattr(self, '_render_edit_widgets', None)
        if not isinstance(active, set):
            active = set()
            self._render_edit_widgets = active
        key = id(widget) if widget is not None else -1
        active.discard(key)

        if active:
            return
        pending = bool(getattr(self, '_render_edit_pending', False))
        self._render_edit_pending = False
        if pending and not getattr(self, '_ui_initializing', False):


            try:
                if hasattr(self, '_camera_schedule_autosave'):
                    self._camera_schedule_autosave()
            except Exception as _qcv_exc:
                _qcv_suppress(_qcv_exc, "core/_utils_ops.py:464")
            try:
                if hasattr(self, '_sync_pdv_qml'):
                    self._sync_pdv_qml()
            except Exception as _qcv_exc:
                _qcv_suppress(_qcv_exc, "core/_utils_ops.py:469")
            expensive_names = ('d_yaw', 'd_yaw_offset', 'd_pitch', 'd_roll', 'd_camheight',
                               'd_hfov', 'd_vfov', 'd_maxdist', 'd_focal', 'd_sensorw')
            expensive = any(widget is getattr(self, n, None) for n in expensive_names)
            try:
                pano = str(self.cmb_proj.currentText()).strip().upper() in ('EQUIRECT', 'EQUIRECTANGULAR', 'CYLINDRICAL')
            except Exception:
                pano = False
            self._render_delay_override_ms = 380 if (expensive and pano) else 90
            try:
                self._request_live_preview()
            finally:
                self._render_delay_override_ms = None
    except Exception:
        try:
            self._request_live_preview()
        except Exception as _qcv_exc:
            _qcv_suppress(_qcv_exc, "core/_utils_ops.py:490")

def _connect_change_to_schedule(self, widget):

    if widget is None:
        return

    if isinstance(widget, (QSpinBox, QDoubleSpinBox)):
        try:
            widget.valueChanged.connect(self._request_live_preview)
        except Exception as _qcv_exc:
            _qcv_suppress(_qcv_exc, "core/_utils_ops.py:504")
        try:
            le = widget.lineEdit()
            if le is not None:
                le.textEdited.connect(lambda *_a, w=widget: self._begin_render_field_edit(w))
        except Exception as _qcv_exc:
            _qcv_suppress(_qcv_exc, "core/_utils_ops.py:510")
        try:
            widget.editingFinished.connect(lambda w=widget: self._end_render_field_edit(w))
        except Exception as _qcv_exc:
            _qcv_suppress(_qcv_exc, "core/_utils_ops.py:514")
        return

    if isinstance(widget, QLineEdit):
        try:
            widget.textEdited.connect(lambda *_a, w=widget: self._begin_render_field_edit(w))
        except Exception as _qcv_exc:
            _qcv_suppress(_qcv_exc, "core/_utils_ops.py:521")
        try:
            widget.editingFinished.connect(lambda w=widget: self._end_render_field_edit(w))
        except Exception as _qcv_exc:
            _qcv_suppress(_qcv_exc, "core/_utils_ops.py:525")
        return

    for sig in ('currentIndexChanged', 'toggled', 'valueChanged', 'textChanged'):
        if hasattr(widget, sig):
            try:
                getattr(widget, sig).connect(self._request_live_preview)
                return
            except Exception as _qcv_exc:
                _qcv_suppress(_qcv_exc, "core/_utils_ops.py:536")
                continue

def _on_camera_layer_changed(self, layer):
    for sig, func in self._cam_connections:
        try: sig.disconnect(func)
        except BaseException as _qcv_exc: _qcv_suppress(_qcv_exc, "core/_utils_ops.py:542")
    self._cam_connections.clear()
    self._cam_layer = layer
    if isinstance(layer, QgsVectorLayer):

        try:
            layer.featureAdded.connect(lambda *a, **k: self._request_live_preview()); self._cam_connections.append((layer.featureAdded, self._request_live_preview))
        except BaseException as _qcv_exc: _qcv_suppress(_qcv_exc, "core/_utils_ops.py:551")
        try:
            layer.featureAdded.connect(lambda *a, **k: self._request_live_preview()); self._cam_connections.append((layer.featureAdded, self._request_live_preview))
        except BaseException as _qcv_exc: _qcv_suppress(_qcv_exc, "core/_utils_ops.py:554")
        try:
            layer.featuresDeleted.connect(lambda *a, **k: self._request_live_preview()); self._cam_connections.append((layer.featuresDeleted, self._request_live_preview))
        except BaseException as _qcv_exc: _qcv_suppress(_qcv_exc, "core/_utils_ops.py:557")

def load_photo(self):
    path, _ = QFileDialog.getOpenFileName(self, tr('Choose a photo'), "", tr("Images (*.jpg *.jpeg *.png *.tif *.tiff)"))
    if not path:
        return False
    prev_loading = getattr(self, '_camera_loading_feature', False)
    self._camera_loading_feature = True
    try:
        working_image, source_info = load_working_image(path)
    except Exception as e:
        self._camera_loading_feature = prev_loading
        qcv_log(f"Photo loading failed: {path}: {e}", 'PHOTO/IO', 'CRITICAL')
        try:
            QMessageBox.warning(self, tr('QCALVIEW — image loading'),
                                tr("Unable to load this image.\n\n" + str(e) +
                                "\n\nSee the QCALVIEW log for details."))
        except Exception as _qcv_exc:
            _qcv_suppress(_qcv_exc, "core/_utils_ops.py:574")
        return False
    self.photo_path = path
    self.image = working_image
    self._photo_source_info = dict(source_info or {})
    self._photo_is_proxy = bool(self._photo_source_info.get('proxy', False))
    self._base_cache.clear(); self._z_cache.clear(); self._horizon = None; self._horizon_params = None
    try:
        getattr(self, "_overlay_cache", {}).clear()
    except Exception as _qcv_exc:
        _qcv_suppress(_qcv_exc, "core/_utils_ops.py:584")
    try:
        getattr(self, "_geom_cache", {}).clear()
    except Exception as _qcv_exc:
        _qcv_suppress(_qcv_exc, "core/_utils_ops.py:588")
    try:
        self._layer_cache_versions = {}
    except Exception as _qcv_exc:
        _qcv_suppress(_qcv_exc, "core/_utils_ops.py:592")

    ex = read_exif(path); info = []
    try:
        sw = int(self._photo_source_info.get('width', 0) or 0)
        sh = int(self._photo_source_info.get('height', 0) or 0)
        if not ex.get('ImageWidth') and sw > 0:
            ex['ImageWidth'] = sw
        if not ex.get('ImageHeight') and sh > 0:
            ex['ImageHeight'] = sh
        if bool(self._photo_is_proxy):
            pw = int(self._photo_source_info.get('proxy_width', self.image.width()))
            ph = int(self._photo_source_info.get('proxy_height', self.image.height()))
            info.append(f"Source {sw}×{sh} px · proxy {pw}×{ph}")
        if not ex.get('Projection') and sh > 0 and (float(sw) / float(sh)) >= 3.0:
            info.append('Wide panorama: manual projection retained')
    except Exception as _qcv_exc:
        _qcv_suppress(_qcv_exc, "core/_utils_ops.py:609")

    proj = (ex.get("Projection") or "").lower()
    try:
        current_mode = str(self.cmb_proj.currentText()).strip().upper()
    except Exception:
        current_mode = str(getattr(self, '_projection_mode', 'PINHOLE')).strip().upper()
    mode = current_mode if current_mode in ("PINHOLE", "EQUIRECT", "EQUIRECTANGULAR", "CYLINDRICAL") else "PINHOLE"
    if proj == "equirectangular":
        mode = "EQUIRECT"
    elif proj == "cylindrical":
        mode = "CYLINDRICAL"
    elif proj in ("rectilinear", "pinhole"):
        mode = "PINHOLE"
    updated = False
    for cmb_name in ("cmb_projection", "cmb_proj"):
        cmb = getattr(self, cmb_name, None)
        if cmb is not None:
            try:
                idx = cmb.findText(mode)
                if idx >= 0:
                    cmb.setCurrentIndex(idx)
                else:
                    cmb.setCurrentText(mode)
                updated = True
            except Exception as _qcv_exc:
                _qcv_suppress(_qcv_exc, "core/_utils_ops.py:640")

    if not updated:
        self._projection_mode = mode

    try:
        mode_upper = str(mode).strip().upper()
        is_equirect = mode_upper in ('EQUIRECT', 'EQUIRECTANGULAR')
        auto_full_equirect = is_equirect and _photo_covers_full_sphere(ex)

        self.cb_360.blockSignals(True)
        self.cb_360.setEnabled(is_equirect)
        if not is_equirect:
            self.cb_360.setChecked(False)
        elif auto_full_equirect:
            self.cb_360.setChecked(True)
        self.cb_360.blockSignals(False)

        if is_equirect and auto_full_equirect:
            self.d_hfov.blockSignals(True)
            self.d_vfov.blockSignals(True)
            self.d_hfov.setValue(360.0)
            self.d_vfov.setValue(180.0)
            self.d_hfov.setEnabled(False)
            self.d_vfov.setEnabled(False)
            self.d_hfov.blockSignals(False)
            self.d_vfov.blockSignals(False)
    except Exception:
        try:
            self.cb_360.blockSignals(False)
            self.d_hfov.blockSignals(False)
            self.d_vfov.blockSignals(False)
        except Exception as _qcv_exc:
            _qcv_suppress(_qcv_exc, "core/_utils_ops.py:694")

    focal = ex.get('FocalLength')
    sensor_w = ex.get('SensorWidthMM')
    focal_35 = ex.get('FocalLength35mmEq')

    def _positive(v):
        try:
            v = float(v)
            return math.isfinite(v) and v > 0.0
        except Exception:
            return False

    optics_ok = False
    if _positive(focal) and _positive(sensor_w):
        self.d_focal.setValue(float(focal))
        self.d_sensorw.setValue(float(sensor_w))
        info.append(f"Focale {float(focal):.2f} mm")
        info.append(f"Capteur {float(sensor_w):.2f} mm")
        optics_ok = True
    elif _positive(focal_35):


        self.d_focal.setValue(float(focal_35))
        self.d_sensorw.setValue(36.0)
        info.append(f"35 mm-equivalent focal length {float(focal_35):.2f} mm")
        optics_ok = True
    else:
        optics_ok = False

    if ex.get('RelativeAltitudeAGL') is not None and hasattr(self, 'd_agl'):
        self.d_agl.setValue(ex['RelativeAltitudeAGL'])
        info.append(f"AGL {ex['RelativeAltitudeAGL']:.2f} m")

    if ex.get('AltitudeMSL') is not None and hasattr(self, 'd_alt'):
        self.d_alt.setValue(ex['AltitudeMSL'])
        info.append(f"Alt. MSL {ex['AltitudeMSL']:.2f} m")
    if ex.get('ImageWidth') and ex.get('ImageHeight'):
        self.spin_w.setValue(int(ex['ImageWidth'])); self.spin_h.setValue(int(ex['ImageHeight']))
        info.append(f"{ex['ImageWidth']}×{ex['ImageHeight']} px")
    if ex.get('RelativeAltitudeAGL') is None and ex.get('AltitudeMSL') is None:
        info.append('Elevation not found in metadata')
    self.lbl_info.setText(tr(" | ".join(info) if info else os.path.basename(path)))

    if self.cb_auto_hfov.isChecked() and optics_ok:
        HFOV = hfov_from_focal_sensor(self.d_focal.value(), self.d_sensorw.value())
        self.d_hfov.blockSignals(True); self.d_hfov.setValue(HFOV); self.d_hfov.blockSignals(False)
        vfov = 40.0 if mode == 'CYLINDRICAL' else vfov_from_hfov_ratio(HFOV, self.spin_w.value(), self.spin_h.value())
        self.d_vfov.blockSignals(True); self.d_vfov.setValue(vfov); self.d_vfov.blockSignals(False)
    elif self.cb_auto_hfov.isChecked() and mode == 'PINHOLE':
        self.cb_auto_hfov.blockSignals(True)
        self.cb_auto_hfov.setChecked(False)
        self.cb_auto_hfov.blockSignals(False)
        self.d_hfov.setEnabled(True)
        info.append("HFOV auto indisponible")
        self.lbl_info.setText(tr(" | ".join(info) if info else os.path.basename(path)))

    try:
        self._camera_assign_current_photo_path(path)
    except Exception as _qcv_exc:
        _qcv_suppress(_qcv_exc, "core/_utils_ops.py:762")
    finally:
        self._camera_loading_feature = prev_loading

    if not prev_loading:
        try:
            self._sync_pdv_qml()
        except Exception as _qcv_exc:
            _qcv_suppress(_qcv_exc, "core/_utils_ops.py:post_load_fov_sync")

    self.render_preview()
    try:
        self._camera_schedule_autosave()
    except Exception as _qcv_exc:
        _qcv_suppress(_qcv_exc, "core/_utils_ops.py:770")

    try:
        layer = self.cmb_camera.currentLayer()
        if layer:
            proj_txt = ""
            try:
                proj_txt = str(self.cmb_proj.currentText()).strip().upper()
            except Exception as _qcv_exc:
                _qcv_suppress(_qcv_exc, "core/_utils_ops.py:779")
            is360 = bool(self._is360_mode()) if hasattr(self, '_is360_mode') else (bool(self.cb_360.isChecked()) and proj_txt in ("EQUIRECT", "EQUIRECTANGULAR", "CYLINDRICAL"))
            md = float(self.d_maxdist.value())
            rng = 200.0 if md <= 0 else max(50.0, min(500.0, md/5.0))
            self.update_pdv_qml_vars(
                layer,
                yaw_deg=float(self.d_yaw.value()),
                hfov_deg=(360.0 if is360 else float(self.d_hfov.value())),
                is360=is360,
                range_m=rng,
                pitch_deg=float(self.d_pitch.value())
            )
            layer.triggerRepaint()
            self.iface.mapCanvas().refresh()

    except Exception as _qcv_exc:
        _qcv_suppress(_qcv_exc, "core/_utils_ops.py:795")
    try:
        if hasattr(self, "_update_ui_summary"):
            self._update_ui_summary()
    except Exception as _qcv_exc:
        _qcv_suppress(_qcv_exc, "core/_utils_ops.py:800")
    return True


def _to_pixmap(src) -> QPixmap:
    if isinstance(src, QPixmap):
        return src
    if isinstance(src, QImage):
        return QPixmap.fromImage(src)
    if isinstance(src, (str, bytes)):
        pm = QPixmap()
        pm.load(src) if isinstance(src, str) else pm.loadFromData(src)
        return pm
    return QPixmap()

class _ImageViewer(QDialog):
    imageClicked = pyqtSignal(float, float)
    def __init__(self, parent=None, owner=None, viewer_id=1):
        super().__init__(parent)
        self._owner = owner
        self._viewer_id = int(viewer_id or 1)
        self._pdv_fid = getattr(owner, '_camera_current_fid', None) if owner is not None else None
        self._camera_state = {}
        self._render_generation = -1
        self._source_photo_path = ''
        self._source_photo_signature = None
        self._embedded = False
        self._independent_rect = []
        self._force_close = False
        self.setWindowTitle(tr('QCALVIEW — Viewer'))
        self.setModal(False)
        try:
            self.setWindowFlags(self.windowFlags() | QC.Qt_WindowType_Window | QC.Qt_WindowType_WindowMinMaxButtonsHint | QC.Qt_WindowType_WindowCloseButtonHint)
            self.setSizeGripEnabled(True)
            self.setSizePolicy(QC.QSizePolicy_Policy_Expanding, QC.QSizePolicy_Policy_Expanding)
            self.setMinimumSize(320, 220)
            self.setMaximumSize(16777215, 16777215)
        except Exception as _qcv_exc:
            _qcv_suppress(_qcv_exc, "core/_utils_ops.py:829")
        self._scene = QGraphicsScene(self)
        self._view = QGraphicsView(self._scene, self)
        try:
            self._view.setMinimumSize(160, 120)
            self._view.setMaximumSize(16777215, 16777215)
            self._view.setSizePolicy(QC.QSizePolicy_Policy_Ignored, QC.QSizePolicy_Policy_Ignored)
        except Exception as _qcv_exc:
            _qcv_suppress(_qcv_exc, "core/_utils_ops.py:837")
        self._view.viewport().installEventFilter(self)
        self._view.viewport().setMouseTracking(False)
        self._view.setMouseTracking(False)
        self._view.setDragMode(QC.QGraphicsView_DragMode_ScrollHandDrag)
        self._view.setTransformationAnchor(QC.QGraphicsView_ViewportAnchor_AnchorUnderMouse)
        self._view.setResizeAnchor(QC.QGraphicsView_ViewportAnchor_AnchorUnderMouse)
        self._magnifier_active = False
        self._magnifier_pending = None
        self._magnifier_lens_px = 201
        self._magnifier_native_tile = None
        self._magnifier_last_result = None
        self._magnifier_last_error = None
        self._magnifier = QLabel(self._view.viewport())
        self._magnifier.hide()
        try:
            wa = getattr(Qt, 'WA_TransparentForMouseEvents', None)
            if wa is None:
                wa = getattr(Qt.WidgetAttribute, 'WA_TransparentForMouseEvents')
            self._magnifier.setAttribute(wa, True)
        except Exception as _qcv_exc:
            _qcv_suppress(_qcv_exc, "core/_utils_ops.py:magnifier_mouse_transparency")
        self._magnifier_timer = QTimer(self)
        self._magnifier_timer.setSingleShot(True)
        self._magnifier_timer.timeout.connect(self._render_monoplot_magnifier)
        self._pix = QGraphicsPixmapItem()
        self._pix.setZValue(0)
        self._scene.addItem(tr(self._pix))
        self._pick_markers = []
        self._overlay_pix = QGraphicsPixmapItem()
        self._overlay_pix.setZValue(10)
        self._overlay_pix.setVisible(False)
        self._scene.addItem(tr(self._overlay_pix))


        self._overlay_snapshot = None
        btn_plus = QPushButton(tr("Zoom +"))
        btn_moins = QPushButton(tr("Zoom −"))
        btn_fit = QPushButton(tr('Fit'))
        btn_100 = QPushButton(tr("100 %"))
        btn_capture = QPushButton(tr("Capture…"))
        btn_export_full = QPushButton(tr("Export…"))
        btn_refresh = QPushButton(tr('↻ Refresh'))
        btn_save_pdv = QPushButton(tr('Save viewpoint state'))
        btn_new_view = QPushButton(tr('New view'))
        btn_quad = QPushButton(tr('Quad view'))
        btn_close_view = QPushButton(tr('Close view'))


        btn_save_compact = QPushButton(tr('Save'))
        btn_save_compact.setToolTip(tr('Save viewpoint state'))
        btn_close_compact = QPushButton('×')
        btn_close_compact.setToolTip(tr('Close view'))
        lbl_view_compact = QLabel(f"V{self._viewer_id}")
        try:
            lbl_view_compact.setStyleSheet('font-weight:600;')
        except Exception as _qcv_exc:
            _qcv_suppress(_qcv_exc, 'core/_utils_ops.py:viewer-compact-id-style')
        chk_live = QCheckBox(tr("Live"))
        chk_live.setChecked(bool(getattr(owner, '_camera_live_enabled', False)) if owner is not None else False)
        chk_live.setToolTip(tr('Automatically refreshes the overlay after scene, camera, theme or projected-layer edits. When disabled, use Refresh; changing viewpoint still loads the selected viewpoint immediately.'))
        btn_prev_pdv = QPushButton(tr("◀"))
        btn_next_pdv = QPushButton(tr("▶"))
        cmb_pdv = QComboBox()
        cmb_pdv.setMinimumWidth(150)
        cmb_pdv.setToolTip(tr('Direct access to a viewpoint; ordering follows the order field configured in QCALVIEW.'))
        lbl_pdv = QLabel(tr("Viewpoint"))
        lbl_op = QLabel(tr('Opacity'))
        sld_op = QSlider(QC.Qt_Orientation_Horizontal)
        sld_op.setRange(0, 100)
        sld_op.setValue(100)
        sld_op.setMinimumWidth(60)
        sld_op.setMaximumWidth(140)
        chk_overlay = QCheckBox(tr("Overlay"))
        chk_overlay.setChecked(True)
        info = QLabel(tr('Wheel: zoom · Drag: pan · Shortcuts: +/-/1/F/O'))
        info.setStyleSheet("color: #666;")
        info.setMinimumWidth(0)
        info.setSizePolicy(QC.QSizePolicy_Policy_Ignored, QC.QSizePolicy_Policy_Fixed)

        top = QHBoxLayout()
        top.setSpacing(4)
        top.addWidget(lbl_view_compact)
        for b in (btn_plus, btn_moins, btn_100, btn_fit, btn_capture, btn_export_full, btn_refresh, btn_prev_pdv, btn_next_pdv):
            try:
                b.setMinimumWidth(0)
                b.setSizePolicy(QC.QSizePolicy_Policy_Maximum, QC.QSizePolicy_Policy_Fixed)
            except Exception as _qcv_exc:
                _qcv_suppress(_qcv_exc, "core/_utils_ops.py:viewer-toolbar-size")
            top.addWidget(b)
        top.addSpacing(6)
        top.addWidget(lbl_pdv)
        top.addWidget(cmb_pdv)
        top.addWidget(btn_save_compact)
        top.addWidget(chk_live)
        top.addSpacing(8)
        top.addWidget(chk_overlay)
        top.addWidget(lbl_op)
        top.addWidget(sld_op)
        top.addStretch(1)
        top.addWidget(info)
        top.addWidget(btn_close_compact)

        self._info_panel = QLabel(tr('Information\n—'))
        self._info_panel.setWordWrap(True)
        self._info_panel.setMinimumWidth(110)
        self._info_panel.setMaximumWidth(240)
        self._info_panel.setTextInteractionFlags(QC.Qt_TextInteractionFlag_TextSelectableByMouse)
        try:
            self._info_panel.setMinimumHeight(0)
            self._info_panel.setMaximumHeight(16777215)
            self._info_panel.setSizePolicy(QC.QSizePolicy_Policy_Fixed, QC.QSizePolicy_Policy_Ignored)
        except Exception as _qcv_exc:
            _qcv_suppress(_qcv_exc, "core/_utils_ops.py:viewer-info-size")
        self._info_panel.setStyleSheet("background:#202629; color:#e9eef2; padding:10px; border-radius:6px;")

        lay = QVBoxLayout(self)
        lay.setContentsMargins(6, 6, 6, 6)
        lay.setSpacing(4)
        full_header = QWidget(self)
        multiview_top = QHBoxLayout(full_header)
        multiview_top.setContentsMargins(0, 0, 0, 0)
        multiview_top.setSpacing(4)
        lbl_view_id = QLabel(f"{tr('Viewer')} {self._viewer_id}")
        try:
            lbl_view_id.setStyleSheet('font-weight:600;')
        except Exception as _qcv_exc:
            _qcv_suppress(_qcv_exc, 'core/_utils_ops.py:viewer-id-style')
        multiview_top.addWidget(lbl_view_id)
        multiview_top.addWidget(btn_save_pdv)
        multiview_top.addStretch(1)
        multiview_top.addWidget(btn_new_view)
        multiview_top.addWidget(btn_quad)
        multiview_top.addWidget(btn_close_view)
        lay.addWidget(full_header)
        lay.addLayout(top)
        body = QHBoxLayout()
        body.setContentsMargins(0, 0, 0, 0)
        body.setSpacing(8)
        body.addWidget(self._view, 1)
        body.addWidget(self._info_panel, 0)
        lay.addLayout(body, 1)
        btn_plus.clicked.connect(lambda: self._zoom(1.25))
        btn_moins.clicked.connect(lambda: self._zoom(0.8))
        btn_fit.clicked.connect(self._fit)
        btn_100.clicked.connect(self._reset)
        btn_capture.clicked.connect(self.export_window_capture)
        btn_export_full.clicked.connect(self.export_full_resolution)
        btn_refresh.clicked.connect(self._refresh_from_owner)
        btn_save_pdv.clicked.connect(self._save_viewpoint_state)
        btn_save_compact.clicked.connect(self._save_viewpoint_state)
        btn_new_view.clicked.connect(self._new_view)
        btn_quad.clicked.connect(self._toggle_quad_view)
        btn_close_view.clicked.connect(self.close)
        btn_close_compact.clicked.connect(self.close)
        btn_prev_pdv.clicked.connect(lambda: self._navigate_pdv(-1))
        btn_next_pdv.clicked.connect(lambda: self._navigate_pdv(+1))
        cmb_pdv.currentIndexChanged.connect(self._on_viewer_pdv_changed)
        chk_live.toggled.connect(self._on_live_toggled)

        def _apply_opacity(val):
            self._overlay_pix.setOpacity(val / 100.0)
        sld_op.valueChanged.connect(_apply_opacity)
        _apply_opacity(100)

        def _toggle_overlay(checked):
            self._overlay_pix.setVisible(checked and not self._overlay_pix.pixmap().isNull())
        chk_overlay.toggled.connect(_toggle_overlay)

        QShortcut(QKeySequence("+"), self, activated=lambda: self._zoom(1.25))
        QShortcut(QKeySequence("-"), self, activated=lambda: self._zoom(0.8))
        QShortcut(QKeySequence("1"), self, activated=self._reset)
        QShortcut(QKeySequence("F"), self, activated=self._fit)
        QShortcut(QKeySequence("O"), self, activated=lambda: chk_overlay.toggle())
        QShortcut(QKeySequence("Ctrl+Shift+S"), self, activated=self.export_full_resolution)
        QShortcut(QKeySequence("Ctrl+Alt+S"), self, activated=self.export_window_capture)
        self._sld_op = sld_op
        self._chk_overlay = chk_overlay
        self._cmb_pdv = cmb_pdv
        self._chk_live = chk_live
        self._btn_save_pdv = btn_save_pdv
        self._btn_save_compact = btn_save_compact
        self._btn_new_view = btn_new_view
        self._btn_quad = btn_quad
        self._btn_close_view = btn_close_view
        self._btn_close_compact = btn_close_compact
        self._lbl_view_id = lbl_view_id
        self._lbl_view_compact = lbl_view_compact
        self._lbl_pdv = lbl_pdv
        self._lbl_opacity = lbl_op
        self._viewer_tip_label = info
        self._quad_hide_controls = (
            btn_plus, btn_moins, btn_capture, btn_export_full,
            btn_prev_pdv, btn_next_pdv, chk_live, lbl_pdv, lbl_op, info,
        )
        self._quad_keep_controls = (
            btn_100, btn_fit, btn_refresh, cmb_pdv,
            btn_save_compact, chk_overlay, sld_op, btn_close_compact,
            lbl_view_compact,
        )
        self._full_header_widget = full_header
        self._full_header_controls = (
            lbl_view_id, btn_save_pdv, btn_new_view, btn_quad, btn_close_view,
        )
        self._pdv_sync_guard = False
        self.sync_pdv_controls()
        self._apply_presentation_mode()

        self._scale = 1.0
        self._has_pix = False
        self._settings = QSettings("ArcTan", "QCALVIEW")
        self._geometry_restored = False
        try:
            geom = self._settings.value(f"QCALVIEW/ui/viewer_geometry_{self._viewer_id}", None)
            if geom:
                self.restoreGeometry(geom)
                self._geometry_restored = True
            else:
                self.resize(1100, 700)
                self._geometry_restored = True
        except Exception:
            self.resize(1100, 700)
            self._geometry_restored = True
        try:
            g = self.geometry()
            self._independent_rect = [int(g.x()), int(g.y()), int(g.width()), int(g.height())]
        except Exception as _qcv_exc:
            _qcv_suppress(_qcv_exc, 'core/_utils_ops.py:viewer-initial-geometry')
        self.update_info()

    def sync_pdv_controls(self):
        owner = getattr(self, '_owner', None)
        combo = getattr(self, '_cmb_pdv', None)
        src = getattr(owner, 'cmb_cam_feature', None) if owner is not None else None
        if combo is None or src is None:
            return
        self._pdv_sync_guard = True
        try:
            combo.blockSignals(True)
            combo.clear()
            for i in range(src.count()):
                combo.addItem(tr(src.itemText(i)), src.itemData(i))
            fid = getattr(self, '_pdv_fid', None)
            if fid is None:
                fid = getattr(owner, '_camera_current_fid', None)
            idx = combo.findData(int(fid)) if fid is not None else src.currentIndex()
            if idx >= 0:
                combo.setCurrentIndex(idx)
        finally:
            try:
                combo.blockSignals(False)
            except Exception as _qcv_exc:
                _qcv_suppress(_qcv_exc, "core/_utils_ops.py:1009")
            self._pdv_sync_guard = False

    def _on_viewer_pdv_changed(self, index):
        if getattr(self, '_pdv_sync_guard', False):
            return
        owner = getattr(self, '_owner', None)
        combo = getattr(self, '_cmb_pdv', None)
        if owner is None or combo is None or index < 0:
            return
        fid = combo.itemData(index)
        if fid is None:
            return
        try:
            coord = getattr(owner, '_multiview', None)
            if coord is not None:
                coord.assign_pdv(self, int(fid))
            elif owner._camera_select_combo_feature_by_fid(int(fid), autoload=True):
                self._pdv_fid = getattr(owner, '_camera_last_loaded_fid', None)
            self.sync_pdv_controls()
            self.update_info()
        except Exception as exc:
            try:
                message = tr('Unable to change viewpoint: %1').replace('%1', str(exc))
                owner.iface.messageBar().pushWarning(tr('QCALVIEW'), message)
            except Exception as _qcv_exc:
                _qcv_suppress(_qcv_exc, "core/_utils_ops.py:viewer-pdv-change")

    def _navigate_pdv(self, delta):
        owner = getattr(self, '_owner', None)
        if owner is None:
            return
        try:
            coord = getattr(owner, '_multiview', None)
            if coord is not None:
                coord.navigate(self, delta)
            elif int(delta) < 0:
                owner._camera_prev_feature()
            else:
                owner._camera_next_feature()
            self.sync_pdv_controls()
            self.update_info()
        except Exception as exc:
            try:
                message = tr('Unable to navigate viewpoints: %1').replace('%1', str(exc))
                owner.iface.messageBar().pushWarning(tr('QCALVIEW'), message)
            except Exception as _qcv_exc:
                _qcv_suppress(_qcv_exc, "core/_utils_ops.py:viewer-navigate")

    def _save_viewpoint_state(self):
        owner = getattr(self, '_owner', None)
        if owner is None:
            return
        try:
            coord = getattr(owner, '_multiview', None)
            if coord is not None:
                saved = bool(coord.save_viewer_state(self))
            else:
                saved = bool(owner._camera_save_current_feature())


            try:
                mb = owner.iface.messageBar()
                if saved:
                    mb.pushSuccess(tr('QCALVIEW'), tr('Viewpoint state recorded in the QGIS project. Save the project file (Ctrl+S) to keep it on disk.'))
                else:
                    mb.pushWarning(tr('QCALVIEW'), tr('Viewpoint was not fully saved. Check the PDV status and QCALVIEW log; commit existing QGIS layer edits if necessary.'))
            except Exception as exc:
                _qcv_suppress(exc, 'core/_utils_ops.py:save-viewpoint-notification')
        except Exception as exc:
            _qcv_suppress(exc, 'core/_utils_ops.py:save-viewpoint-state')
            try:
                owner.iface.messageBar().pushWarning(tr('QCALVIEW'), tr(f'Viewpoint save failed: {exc}'))
            except Exception as notify_exc:
                _qcv_suppress(notify_exc, 'core/_utils_ops.py:save-viewpoint-error-notification')

    def _new_view(self):
        owner = getattr(self, '_owner', None)
        coord = getattr(owner, '_multiview', None) if owner is not None else None
        if coord is not None:
            state = coord.capture_viewer_state(self)
            coord.create_viewer(pdv_fid=getattr(self, '_pdv_fid', None), camera_state=state)

    def _toggle_quad_view(self):
        owner = getattr(self, '_owner', None)
        coord = getattr(owner, '_multiview', None) if owner is not None else None
        if coord is not None:
            coord.toggle_quad()

    def set_active(self, active):
        try:
            if active:
                self.setStyleSheet('QDialog { border: 2px solid #4c9aff; }')
            else:
                self.setStyleSheet('')
        except Exception as exc:
            _qcv_suppress(exc, 'core/_utils_ops.py:viewer-active-style')

    def _apply_presentation_mode(self):

        embedded = bool(getattr(self, '_embedded', False))
        try:
            header = getattr(self, '_full_header_widget', None)
            if header is not None:
                header.setVisible(not embedded)
            for widget in tuple(getattr(self, '_full_header_controls', ()) or ()):
                widget.setVisible(not embedded)
            for widget in tuple(getattr(self, '_quad_hide_controls', ()) or ()):
                widget.setVisible(not embedded)
            for widget in tuple(getattr(self, '_quad_keep_controls', ()) or ()):
                widget.setVisible(True)


            for name in ('_btn_save_compact', '_btn_close_compact', '_lbl_view_compact'):
                widget = getattr(self, name, None)
                if widget is not None:
                    widget.setVisible(embedded)
            panel = getattr(self, '_info_panel', None)
            if panel is not None:
                panel.setVisible(not embedded)
            combo = getattr(self, '_cmb_pdv', None)
            if combo is not None:
                if embedded:
                    combo.setMinimumWidth(90)
                    combo.setMaximumWidth(170)
                else:
                    combo.setMinimumWidth(150)
                    combo.setMaximumWidth(16777215)
            slider = getattr(self, '_sld_op', None)
            if slider is not None:
                slider.setMaximumWidth(90 if embedded else 140)
            refresh = None
            for widget in tuple(getattr(self, '_quad_keep_controls', ()) or ()):
                try:
                    if isinstance(widget, QPushButton) and widget.text() in (tr('↻ Refresh'), '↻'):
                        refresh = widget
                        break
                except Exception as exc:
                    _qcv_suppress(exc, 'core/_utils_ops.py:viewer-find-refresh')
            if refresh is not None:
                refresh.setText('↻' if embedded else tr('↻ Refresh'))
                refresh.setToolTip(tr('↻ Refresh'))
        except Exception as exc:
            _qcv_suppress(exc, 'core/_utils_ops.py:viewer-presentation-mode')

    def _set_embedded(self, embedded, parent=None):
        embedded = bool(embedded)
        try:
            if embedded and not self._embedded:
                g = self.geometry()
                if int(g.width()) > 100 and int(g.height()) > 100:
                    self._independent_rect = [int(g.x()), int(g.y()), int(g.width()), int(g.height())]
            self._embedded = embedded
            self.hide()
            if embedded:
                self.setParent(parent)
                self.setWindowFlags(QC.Qt_WindowType_Widget)
                self.setSizeGripEnabled(False)
            else:
                self.setParent(parent)
                self.setWindowFlags(QC.Qt_WindowType_Window | QC.Qt_WindowType_WindowMinMaxButtonsHint | QC.Qt_WindowType_WindowCloseButtonHint)
                self.setSizeGripEnabled(True)
            self._apply_presentation_mode()
            self.show()
            if not embedded:
                vals = list(getattr(self, '_independent_rect', []) or [])
                if len(vals) == 4 and int(vals[2]) > 100 and int(vals[3]) > 100:
                    self.setGeometry(int(vals[0]), int(vals[1]), int(vals[2]), int(vals[3]))
        except Exception as exc:
            _qcv_suppress(exc, 'core/_utils_ops.py:viewer-embed')

    def _on_live_toggled(self, checked):
        owner = getattr(self, '_owner', None)
        if owner is None:
            return
        try:
            owner._camera_set_live_enabled(bool(checked))
        except Exception:
            owner._camera_live_enabled = bool(checked)
        coord = getattr(owner, '_multiview', None)
        if coord is not None:
            for viewer in list(coord.viewers):
                chk = getattr(viewer, '_chk_live', None)
                if chk is None or chk is self._chk_live:
                    continue
                try:
                    old = chk.blockSignals(True)
                    chk.setChecked(bool(checked))
                    chk.blockSignals(old)
                except Exception as exc:
                    _qcv_suppress(exc, 'core/_utils_ops.py:sync-live')

    def _refresh_from_owner(self):
        owner = getattr(self, '_owner', None)
        if owner is None:
            return
        try:
            coord = getattr(owner, '_multiview', None)
            if coord is not None and coord.active_viewer is not self:
                coord.activate_viewer(self, load=True, render=False)
            owner._camera_refresh_current_view(force=True)
        except Exception as exc:
            try:
                owner.force_refresh_now()
            except Exception:
                try:
                    owner.iface.messageBar().pushWarning(tr('QCALVIEW'), tr(f'Refresh failed: {exc}'))
                except Exception as _qcv_exc:
                    _qcv_suppress(_qcv_exc, 'core/_utils_ops.py:viewer-refresh')

    def resizeEvent(self, ev):
        try:
            super().resizeEvent(ev)
        except Exception as _qcv_exc:
            _qcv_suppress(_qcv_exc, "core/_utils_ops.py:1077")

        try:
            if not self._embedded:
                self._settings.setValue(f"QCALVIEW/ui/viewer_geometry_{self._viewer_id}", self.saveGeometry())
                coord = getattr(getattr(self, '_owner', None), '_multiview', None)
                if coord is not None:
                    coord.schedule_persist()
        except Exception as _qcv_exc:
            _qcv_suppress(_qcv_exc, 'core/_utils_ops.py:viewer-resize')

    def closeEvent(self, ev):
        try:
            if not self._embedded:
                self._settings.setValue(f"QCALVIEW/ui/viewer_geometry_{self._viewer_id}", self.saveGeometry())
        except Exception as _qcv_exc:
            _qcv_suppress(_qcv_exc, "core/_utils_ops.py:viewer-close-geometry")
        owner = getattr(self, '_owner', None)
        coord = getattr(owner, '_multiview', None) if owner is not None else None
        if coord is not None and not bool(getattr(self, '_force_close', False)):
            try:
                coord.remove_viewer(self)
            except Exception as exc:
                _qcv_suppress(exc, 'core/_utils_ops.py:viewer-close-remove')
        super().closeEvent(ev)

    def update_info(self):
        owner = getattr(self, "_owner", None)
        if owner is None:
            self._info_panel.setText(tr('Information\n—'))
            return
        try:
            is_active = self is getattr(getattr(owner, '_multiview', None), 'active_viewer', None) or getattr(owner, 'viewer', None) is self
            state = dict(getattr(self, '_camera_state', {}) or {})
            if is_active:
                try:
                    from ._camera_layer_ops import _camera_collect_ui_state
                    state = dict(_camera_collect_ui_state(owner) or state)
                    self._camera_state = dict(state)
                except Exception as _qcv_exc:
                    _qcv_suppress(_qcv_exc, 'core/_utils_ops.py:viewer-info-state')
            photo_path = state.get('qcv_img') or (getattr(owner, 'photo_path', '') if is_active else '')
            photo = os.path.basename(str(photo_path or '')) or '—'
            pdv = self._cmb_pdv.currentText().strip() if getattr(self, '_cmb_pdv', None) is not None else '—'
            yaw = float(state.get('qcv_yaw', owner.d_yaw.value() if is_active else 0.0))
            pitch = float(state.get('qcv_pitch', owner.d_pitch.value() if is_active else 0.0))
            roll = float(state.get('qcv_roll', owner.d_roll.value() if is_active else 0.0))
            hfov = float(state.get('qcv_hfov', owner.d_hfov.value() if is_active else 0.0))
            vfov = float(state.get('qcv_vfov', owner.d_vfov.value() if is_active else 0.0))
            hcam = float(state.get('qcv_alt', owner.d_camheight.value() if is_active else 0.0))
            absolute = bool(int(state.get('qcv_altabs', owner.cb_alt_absolute.isChecked() if is_active else 0) or 0))
            hcam_label = tr('Camera absolute Z' if absolute else 'Camera height')
            proj = str(state.get('qcv_proj', owner.cmb_proj.currentText() if is_active else '—'))
            x = y = None
            crs_authid = ''
            try:
                layer = owner.cmb_camera.currentLayer() if getattr(owner, 'cmb_camera', None) is not None else None
                fid = getattr(self, '_pdv_fid', None)
                feat = layer.getFeature(int(fid)) if layer is not None and fid is not None else None
                if feat is not None and feat.isValid() and not feat.geometry().isEmpty():
                    pt = feat.geometry().asPoint()
                    x, y = float(pt.x()), float(pt.y())
                    crs_authid = str(layer.crs().authid() or '')
            except Exception as _qcv_exc:
                _qcv_suppress(_qcv_exc, 'core/_utils_ops.py:viewer-info-xy')
            xy = 'X : —\nY : —' if x is None or y is None else f"X : {x:,.2f}\nY : {y:,.2f}".replace(',', ' ')
            if crs_authid:
                xy += f"\n{tr('CRS')} : {crs_authid}"
            self.setWindowTitle(f"{tr('QCALVIEW — Viewer')} {self._viewer_id} — {pdv}")
            info_html = (f"<b>{tr('Information')}</b><br>"
                f"{escape(xy).replace(chr(10), '<br>')}<br>"
                f"{hcam_label} : {hcam:.2f} m<br>"
                f"{tr('Azimuth')} : {yaw:.1f}°<br>"
                f"{tr('Pitch')} : {pitch:.1f}°<br>"
                f"{tr('Roll')} : {roll:.1f}°<br>"
                f"HFOV : {hfov:.1f}°<br>"
                f"VFOV : {vfov:.1f}°<br>"
                f"{tr('Projection')} : {escape(proj)}<br>"
                f"{tr('Image')} : {escape(photo)}<br>"
                f"{tr('Viewpoint')} : {escape(pdv)}")
            self._info_panel.setText(info_html)
            try:
                self._lbl_view_compact.setToolTip(info_html)
            except Exception as _qcv_exc:
                _qcv_suppress(_qcv_exc, 'core/_utils_ops.py:viewer-compact-tooltip')
        except Exception:
            self._info_panel.setText(tr('Information<br>—'))

    def _save_image_dialog(self, title, default_name):
        path, _ = QFileDialog.getSaveFileName(
            self,
            tr(title),
            default_name,
            tr("PNG (*.png);;JPEG (*.jpg *.jpeg);;TIFF (*.tif *.tiff)")
        )
        return path

    def _save_qimage(self, img: QImage, path: str):
        if img is None or img.isNull() or not path:
            return False
        ext = os.path.splitext(path)[1].lower()
        fmt = {
            ".png": "PNG",
            ".jpg": "JPG",
            ".jpeg": "JPG",
            ".tif": "TIFF",
            ".tiff": "TIFF",
        }.get(ext, "PNG")
        if fmt == "PNG" and not ext:
            path += ".png"
        return img.save(path, fmt)

    def export_window_capture(self):
        path = self._save_image_dialog('Export window capture', "qcalview_capture.png")
        if not path:
            return
        shot = self.grab()
        if not shot.isNull():
            shot.save(path)

    def export_full_resolution(self):
        owner = getattr(self, "_owner", None)
        try:
            coord = getattr(owner, '_multiview', None) if owner is not None else None
            if coord is not None and coord.active_viewer is not self:
                coord.activate_viewer(self, load=True, render=False)
        except Exception as _qcv_exc:
            _qcv_suppress(_qcv_exc, 'core/_utils_ops.py:viewer-export-activate')
        validator = getattr(owner, '_validate_terrain_layer', None) if owner is not None else None
        if callable(validator) and not validator(notify=True, purpose='export'):
            return
        path = self._save_image_dialog('Export full-resolution image with overlays', "qcalview_export.png")
        if not path:
            return

        try:
            if owner is not None:
                W = int(owner.spin_w.value())
                H = int(owner.spin_h.value())
            else:
                pm = self._pix.pixmap()
                W = int(pm.width()) if not pm.isNull() else 0
                H = int(pm.height()) if not pm.isNull() else 0
            if W <= 0 or H <= 0:
                return

            show_overlay = bool(getattr(self, '_chk_overlay', None) and self._chk_overlay.isChecked())
            if owner is not None and show_overlay:


                from ._export_ops import _render_current_export_image
                composed = _render_current_export_image(owner, mode='composite')
                if composed is None:
                    return
            else:
                if owner is not None:
                    if getattr(owner, '_qcv_render_owner', None) is not None:
                        qcv_log('Viewer export aborted: renderer is busy.', 'RENDER', 'WARNING')
                        return
                    base = owner._get_base_scaled(W, H)
                else:
                    base_pm = self._pix.pixmap()
                    if base_pm.isNull():
                        return
                    base = base_pm.toImage()
                if base is None or base.isNull():
                    return
                composed = QImage(base)
                if owner is None and show_overlay:
                    overlay_pm = self._overlay_pix.pixmap()
                    if not overlay_pm.isNull():
                        painter = QPainter(composed)
                        try:
                            painter.drawImage(0, 0, overlay_pm.toImage())
                        finally:
                            painter.end()

            ok_saved = self._save_qimage(composed, path)
            if ok_saved and owner is not None:
                try:
                    from ._export_ops import _write_metadata_with_exiftool
                    from ._camera_layer_ops import _camera_layer, _camera_current_feature, _camera_set_status
                    ok_meta, err_meta = _write_metadata_with_exiftool(owner, path, _camera_layer(owner), _camera_current_feature(owner))
                    if not ok_meta:
                        _camera_set_status(owner, err_meta or 'Metadata write failed.', '#c44')
                except Exception as _qcv_exc:
                    _qcv_suppress(_qcv_exc, "core/_utils_ops.py:1226")
        except Exception as _qcv_exc:
            _qcv_suppress(_qcv_exc, "core/_utils_ops.py:1228")

    def set_pixmap(self, pm: QPixmap):
        if pm.isNull():
            return
        try:
            pm.setDevicePixelRatio(1.0)
        except Exception as _qcv_exc:
            _qcv_suppress(_qcv_exc, "core/_utils_ops.py:1236")


        keep_transform = self._view.transform()
        keep_center = self._view.mapToScene(self._view.viewport().rect().center())
        old_pm = self._pix.pixmap()
        if not old_pm.isNull() and (old_pm.width() != pm.width() or old_pm.height() != pm.height()):
            self.clear_pick_markers()

        self._pix.setPixmap(pm)
        self._pix.setOffset(0, 0)
        self._scene.setSceneRect(QRectF(pm.rect()))

        if not self._has_pix:

            self._reset()
            self._has_pix = True
        else:

            self._view.setTransform(keep_transform)
            self._view.centerOn(keep_center)


    def update_image(self, image_or_path):
        pm = _to_pixmap(image_or_path)
        if not pm.isNull():
            self.set_pixmap(pm)

    def update_overlay(self, overlay):
        pm = _to_pixmap(overlay)
        if pm.isNull():
            self.clear_overlay(); return
        try:


            self._overlay_snapshot = pm.toImage().copy()
        except Exception as _qcv_exc:
            self._overlay_snapshot = None
            _qcv_suppress(_qcv_exc, 'core/_utils_ops.py:overlay-snapshot')
        try:
            pm.setDevicePixelRatio(1.0)
        except Exception as _qcv_exc:
            _qcv_suppress(_qcv_exc, "core/_utils_ops.py:1268")

        base_pm = self._pix.pixmap()
        self._overlay_pix.setPixmap(pm)
        self._overlay_pix.setOffset(0, 0)
        try:
            self._overlay_pix.setTransformationMode(QC.Qt_TransformationMode_SmoothTransformation)
        except Exception as _qcv_exc:
            _qcv_suppress(_qcv_exc, "core/_utils_ops.py:1276")
        try:
            if (not base_pm.isNull()) and pm.width() > 0 and pm.height() > 0:
                sx = float(base_pm.width()) / float(pm.width())
                sy = float(base_pm.height()) / float(pm.height())
                tr = QTransform()
                tr.scale(sx, sy)
                self._overlay_pix.setTransform(tr)
            else:
                self._overlay_pix.setTransform(QTransform())
        except Exception as _qcv_exc:
            _qcv_suppress(_qcv_exc, "core/_utils_ops.py:1287")
        self._overlay_pix.setVisible(self._chk_overlay.isChecked())
        self.clear_pick_markers()
        owner = getattr(self, '_owner', None)
        if owner is not None and hasattr(owner, '_monoplot_refresh_viewer_markers'):
            try:
                owner._monoplot_refresh_viewer_markers()
            except Exception as _qcv_exc:
                _qcv_suppress(_qcv_exc, "core/_utils_ops.py:update_overlay_monoplot_markers")
        self.update_info()

    def clear_overlay(self):
        self._overlay_snapshot = None
        self._overlay_pix.setPixmap(QPixmap())
        self._overlay_pix.setVisible(False)
        owner = getattr(self, '_owner', None)
        if owner is not None and hasattr(owner, '_monoplot_refresh_viewer_markers'):
            try:
                owner._monoplot_refresh_viewer_markers()
            except Exception as _qcv_exc:
                _qcv_suppress(_qcv_exc, "core/_utils_ops.py:clear_overlay_monoplot_markers")

    def _magnifier_source_dimensions(self):
        owner = getattr(self, '_owner', None)
        if owner is None:
            return 0, 0
        info = getattr(owner, '_photo_source_info', {}) or {}
        try:
            width = int(info.get('width', 0) or 0)
            height = int(info.get('height', 0) or 0)
        except Exception:
            width = height = 0
        if width <= 0 or height <= 0:
            try:
                width = int(owner.spin_w.value())
                height = int(owner.spin_h.value())
            except Exception:
                width = height = 0
        return max(0, width), max(0, height)

    def _magnifier_native_patch(self, pixel_x, pixel_y):
        owner = getattr(self, '_owner', None)
        path = str(getattr(owner, 'photo_path', '') or '') if owner is not None else ''
        src_w, src_h = self._magnifier_source_dimensions()
        if not path or src_w <= 0 or src_h <= 0:
            raise PhotoReadError(tr('Native photo source unavailable.'))

        px = max(0, min(src_w - 1, int(pixel_x)))
        py = max(0, min(src_h - 1, int(pixel_y)))
        lens = int(self._magnifier_lens_px)
        half = lens // 2
        wanted_x0 = px - half
        wanted_y0 = py - half
        wanted_x1 = wanted_x0 + lens
        wanted_y1 = wanted_y0 + lens
        ix0 = max(0, wanted_x0)
        iy0 = max(0, wanted_y0)
        ix1 = min(src_w, wanted_x1)
        iy1 = min(src_h, wanted_y1)

        cache = getattr(self, '_magnifier_native_tile', None)
        cache_ok = False
        if isinstance(cache, dict):
            cache_ok = (
                cache.get('path') == path
                and int(cache.get('src_w', 0)) == src_w
                and int(cache.get('src_h', 0)) == src_h
                and int(cache.get('x0', 0)) <= ix0
                and int(cache.get('y0', 0)) <= iy0
                and int(cache.get('x1', 0)) >= ix1
                and int(cache.get('y1', 0)) >= iy1
                and isinstance(cache.get('image'), QImage)
                and not cache.get('image').isNull()
            )

        if not cache_ok:
            tile_size = max(1024, lens * 4)
            tile_w = min(src_w, tile_size)
            tile_h = min(src_h, tile_size)
            tile_x0 = max(0, min(px - tile_w // 2, src_w - tile_w))
            tile_y0 = max(0, min(py - tile_h // 2, src_h - tile_h))
            tile = read_qimage_region(path, tile_x0, tile_y0, tile_w, tile_h)
            cache = {
                'path': path,
                'src_w': src_w,
                'src_h': src_h,
                'x0': int(tile_x0),
                'y0': int(tile_y0),
                'x1': int(tile_x0 + tile.width()),
                'y1': int(tile_y0 + tile.height()),
                'image': tile,
            }
            self._magnifier_native_tile = cache

        tile = cache['image']
        patch = QImage(lens, lens, QC.QImage_Format_Format_ARGB32_Premultiplied)
        patch.fill(QColor(38, 42, 45, 255))
        copy_w = max(0, ix1 - ix0)
        copy_h = max(0, iy1 - iy0)
        if copy_w > 0 and copy_h > 0:
            src_x = int(ix0 - int(cache['x0']))
            src_y = int(iy0 - int(cache['y0']))
            dst_x = int(ix0 - wanted_x0)
            dst_y = int(iy0 - wanted_y0)
            clipped = tile.copy(src_x, src_y, copy_w, copy_h)
            painter = QPainter(patch)
            painter.drawImage(dst_x, dst_y, clipped)
            painter.end()
        return patch

    def _position_monoplot_magnifier(self, cursor_pos):
        label = getattr(self, '_magnifier', None)
        if label is None:
            return
        viewport = self._view.viewport()
        margin = 14
        x = int(cursor_pos.x()) + 22
        y = int(cursor_pos.y()) + 22
        if x + label.width() + margin > viewport.width():
            x = int(cursor_pos.x()) - label.width() - 22
        if y + label.height() + margin > viewport.height():
            y = int(cursor_pos.y()) - label.height() - 22
        x = max(margin, min(x, max(margin, viewport.width() - label.width() - margin)))
        y = max(margin, min(y, max(margin, viewport.height() - label.height() - margin)))
        label.move(x, y)

    def _render_monoplot_magnifier(self):
        if not bool(getattr(self, '_magnifier_active', False)):
            self._magnifier.hide()
            return
        pending = getattr(self, '_magnifier_pending', None)
        owner = getattr(self, '_owner', None)
        if pending is None or owner is None:
            self._magnifier.hide()
            return
        scene_x, scene_y, cursor_pos = pending
        try:
            uv = owner._viewer_click_to_full_uv(float(scene_x), float(scene_y))
            probe = owner._monoplot_image_probe_info(*uv) if uv is not None else None
        except Exception:
            probe = None
        if not isinstance(probe, dict):
            self._magnifier.hide()
            return

        lens = int(self._magnifier_lens_px)
        panel_h = 48
        outer_w = max(lens + 8, 268)
        outer_h = lens + panel_h + 8
        canvas = QPixmap(outer_w, outer_h)
        canvas.fill(QColor(20, 24, 27, 235))
        painter = QPainter(canvas)
        painter.setRenderHint(QC.QPainter_RenderHint_SmoothPixmapTransform, False)
        lens_x = (outer_w - lens) // 2
        lens_y = 4
        patch = None
        try:
            patch = self._magnifier_native_patch(probe['pixel_x'], probe['pixel_y'])
            self._magnifier_last_error = None
        except Exception as exc:
            err = str(exc or tr('Native source read failed'))
            if err != self._magnifier_last_error:
                qcv_log(f"Loupe monoplotting: {err}", 'MONOPLOT/MAGNIFIER', 'WARNING')
                self._magnifier_last_error = err
        if patch is not None and not patch.isNull():
            painter.drawImage(lens_x, lens_y, patch)
        else:
            painter.fillRect(lens_x, lens_y, lens, lens, QColor(50, 54, 57, 255))
            painter.setPen(QColor(225, 230, 234, 255))
            painter.drawText(QRect(lens_x + 8, lens_y + 8, lens - 16, lens - 16),
                             QC.Qt_AlignmentFlag_AlignCenter,
                             tr('Native source unavailable'))

        painter.setPen(QPen(QColor(240, 244, 247, 230), 1))
        painter.drawRect(lens_x, lens_y, lens - 1, lens - 1)
        cx = lens_x + lens // 2
        cy = lens_y + lens // 2
        painter.setPen(QPen(QColor(0, 0, 0, 220), 3))
        painter.drawLine(cx - 11, cy, cx + 11, cy)
        painter.drawLine(cx, cy - 11, cx, cy + 11)
        painter.setPen(QPen(QColor(255, 255, 255, 245), 1))
        painter.drawLine(cx - 11, cy, cx + 11, cy)
        painter.drawLine(cx, cy - 11, cx, cy + 11)

        distance_text = ''
        last = getattr(self, '_magnifier_last_result', None)
        if isinstance(last, dict):
            current_path = str(getattr(owner, 'photo_path', '') or '')
            current_fid = getattr(owner, '_camera_current_fid', None)
            if (last.get('photo_path') == current_path
                    and last.get('pdv_fid') == current_fid
                    and int(last.get('pixel_x', -1)) == int(probe['pixel_x'])
                    and int(last.get('pixel_y', -1)) == int(probe['pixel_y'])):
                try:
                    distance_text = f" · D {float(last['dist_m']):.1f} m"
                except Exception:
                    distance_text = ''
        painter.setFont(QFont('Arial', 9))
        painter.setPen(QColor(235, 239, 242, 255))
        text_y = lens_y + lens + 17
        painter.drawText(8, text_y,
                         f"100 % · X {int(probe['pixel_x'])} · Y {int(probe['pixel_y'])}")
        painter.drawText(8, text_y + 19,
                         f"Az {float(probe['az_deg']):.2f}° · El {float(probe['elev_deg']):+.2f}°{distance_text}")
        painter.end()

        self._magnifier.setFixedSize(canvas.size())
        self._magnifier.setPixmap(canvas)
        self._position_monoplot_magnifier(cursor_pos)
        self._magnifier.show()
        self._magnifier.raise_()

    def set_monoplot_magnifier_active(self, active):
        active = bool(active)
        self._magnifier_active = active
        self._view.viewport().setMouseTracking(active)
        self._view.setMouseTracking(active)
        if not active:
            self._magnifier_pending = None
            self._magnifier.hide()
            try:
                self._magnifier_timer.stop()
            except Exception as _qcv_exc:
                _qcv_suppress(_qcv_exc, "core/_utils_ops.py:magnifier_stop_timer")

    def set_magnifier_intersection_result(self, u, v, dist_m):
        try:
            owner = getattr(self, '_owner', None)
            probe = owner._monoplot_image_probe_info(float(u), float(v)) if owner is not None else None
            if not isinstance(probe, dict):
                return
            self._magnifier_last_result = {
                'photo_path': str(getattr(owner, 'photo_path', '') or ''),
                'pdv_fid': getattr(owner, '_camera_current_fid', None),
                'pixel_x': int(probe['pixel_x']),
                'pixel_y': int(probe['pixel_y']),
                'dist_m': float(dist_m),
            }
            if self._magnifier_active and self._magnifier_pending is not None:
                self._render_monoplot_magnifier()
        except Exception as _qcv_exc:
            _qcv_suppress(_qcv_exc, "core/_utils_ops.py:magnifier_result")

    def wheelEvent(self, ev):
        factor = 1.25 if ev.angleDelta().y() > 0 else 0.8
        viewport_pos = None
        try:
            viewport_pos = ev.position().toPoint()
        except Exception:
            try:
                viewport_pos = ev.pos()
            except Exception:
                viewport_pos = None
        self._zoom(factor, viewport_pos=viewport_pos)
        try:
            ev.accept()
        except Exception as _qcv_exc:
            _qcv_suppress(_qcv_exc, "core/_utils_ops.py:1510")

    def set_image_pick_active(self, active):
        active = bool(active)
        self._view.setDragMode(QC.QGraphicsView_DragMode_NoDrag if active else QC.QGraphicsView_DragMode_ScrollHandDrag)
        owner = getattr(self, '_owner', None)
        mode = getattr(owner, '_image_pick_mode', None) if owner is not None else None
        self.set_monoplot_magnifier_active(active and mode == 'monoplot_ground')

    def add_pick_marker(self, x, y, text=None):
        try:
            px = float(x)
            py = float(y)
            color = QColor(50, 120, 255, 235)
            pen = QPen(color)
            pen.setWidth(2)
            pen.setCosmetic(True)
            h = self._scene.addLine(px - 7.0, py, px + 7.0, py, pen)
            v = self._scene.addLine(px, py - 7.0, px, py + 7.0, pen)
            h.setZValue(30)
            v.setZValue(30)
            items = [h, v]
            if text:
                group = QGraphicsItemGroup()
                label = QGraphicsSimpleTextItem(str(text), group)
                label.setFont(QFont('Arial', 9))
                label.setBrush(QBrush(QColor(20, 70, 180, 255)))
                br = label.boundingRect()
                bg = QGraphicsRectItem(-4.0, -2.0, float(br.width()) + 8.0, float(br.height()) + 4.0, group)
                bg.setPen(QPen(QColor(50, 120, 255, 190)))
                bg.setBrush(QBrush(QColor(255, 255, 255, 205)))
                bg.setZValue(-1)
                group.setPos(px + 10.0, py - float(br.height()) - 10.0)
                group.setZValue(31)
                try:
                    flag = getattr(getattr(QGraphicsItem, 'GraphicsItemFlag', QGraphicsItem), 'ItemIgnoresTransformations')
                    group.setFlag(flag, True)
                except Exception as _qcv_exc:
                    _qcv_suppress(_qcv_exc, "core/_utils_ops.py:add_pick_marker_flag")
                self._scene.addItem(group)
                items.append(group)
            self._pick_markers.extend(items)
        except Exception as _qcv_exc:
            _qcv_suppress(_qcv_exc, "core/_utils_ops.py:add_pick_marker")

    def clear_pick_markers(self):
        items = list(getattr(self, '_pick_markers', []) or [])
        self._pick_markers = []
        for item in items:
            try:
                self._scene.removeItem(item)
            except Exception as _qcv_exc:
                _qcv_suppress(_qcv_exc, "core/_utils_ops.py:clear_pick_markers")

    def eventFilter(self, obj, ev):
        if obj is self._view.viewport() and ev.type() == QC.QEvent_Type_MouseButtonDblClick:
            owner = getattr(self, '_owner', None)
            coord = getattr(owner, '_multiview', None) if owner is not None else None
            if coord is not None:
                coord.activate_viewer(self, load=True, render=False)
                coord.toggle_viewer_maximize(self)
                return True
        if obj is self._view.viewport() and ev.type() == QC.QEvent_Type_MouseButtonPress:
            owner = getattr(self, '_owner', None)
            coord = getattr(owner, '_multiview', None) if owner is not None else None
            if coord is not None and coord.active_viewer is not self:


                stale = int(getattr(self, '_render_generation', -1)) != int(getattr(coord, 'scene_generation', 0))
                coord.activate_viewer(self, load=True, render=stale)
        if obj is self._view.viewport() and ev.type() == QC.QEvent_Type_Wheel:
            self.wheelEvent(ev)
            return True
        if obj is self._view.viewport() and ev.type() == QC.QEvent_Type_MouseMove:
            if bool(getattr(self, '_magnifier_active', False)):
                try:
                    sp = self._view.mapToScene(ev.pos())
                    lp = self._pix.mapFromScene(sp)
                    br = self._pix.boundingRect()
                    if br.contains(lp):
                        cursor_pos = QPoint(int(ev.pos().x()), int(ev.pos().y()))
                        self._magnifier_pending = (float(lp.x()), float(lp.y()), cursor_pos)
                        if not self._magnifier_timer.isActive():
                            self._magnifier_timer.start(35)
                    else:
                        self._magnifier_pending = None
                        self._magnifier.hide()
                except Exception as _qcv_exc:
                    _qcv_suppress(_qcv_exc, "core/_utils_ops.py:magnifier_mouse_move")
            return super().eventFilter(obj, ev)
        if obj is self._view.viewport() and ev.type() == QC.QEvent_Type_Leave:
            if bool(getattr(self, '_magnifier_active', False)):
                self._magnifier_pending = None
                self._magnifier.hide()
            return super().eventFilter(obj, ev)
        if obj is self._view.viewport() and ev.type() == QC.QEvent_Type_MouseButtonPress:
            try:
                if ev.button() == QC.Qt_MouseButton_LeftButton:
                    sp = self._view.mapToScene(ev.pos())
                    lp = self._pix.mapFromScene(sp)
                    br = self._pix.boundingRect()
                    active = bool(getattr(getattr(self, "_owner", None), "_image_pick_mode", None))
                    if br.contains(lp):
                        self.imageClicked.emit(float(lp.x()), float(lp.y()))
                        if active:
                            return True
            except Exception as _qcv_exc:
                _qcv_suppress(_qcv_exc, "core/_utils_ops.py:viewer_click")
        return super().eventFilter(obj, ev)


    def _zoom(self, factor, viewport_pos=None):
        self._scale *= factor
        if viewport_pos is None:
            self._view.scale(factor, factor)
            return
        try:
            scene_before = self._view.mapToScene(viewport_pos)
            previous_anchor = self._view.transformationAnchor()
            self._view.setTransformationAnchor(QC.QGraphicsView_ViewportAnchor_NoAnchor)
            try:
                self._view.scale(factor, factor)
                scene_after = self._view.mapToScene(viewport_pos)
                delta = scene_after - scene_before
                self._view.translate(delta.x(), delta.y())
            finally:
                self._view.setTransformationAnchor(previous_anchor)
        except Exception:
            self._view.scale(factor, factor)

    def _reset(self):

        self._view.resetTransform()
        self._scale = 1.0

    def _fit(self):

        br = self._pix.boundingRect()
        if br.isNull():
            return
        self._view.fitInView(br, QC.Qt_AspectRatioMode_KeepAspectRatio)
        self._scale = 1.0


def open_viewer(self):
    coord = getattr(self, '_multiview', None)
    if coord is not None:
        viewer = coord.active_viewer
        if viewer is None or viewer not in coord.viewers:
            viewer = coord.create_viewer()
        elif coord.mode == 'quad':
            coord.show_quad()
        else:
            viewer._set_embedded(False, self.iface.mainWindow())
            viewer.show()
            viewer.raise_()
            viewer.activateWindow()
        return viewer

    src = getattr(self, "image", None) or getattr(self, "photo_path", None)
    if src is None:
        try:
            src = self._make_schematic_base(int(self.spin_w.value()), int(self.spin_h.value()), for_export=False)
        except Exception:
            src = None
    if src is None:
        return
    if not getattr(self, 'viewer', None):
        self.viewer = _ImageViewer(self.iface.mainWindow(), owner=self)
    if getattr(self, 'viewer', None) is not None and not getattr(self, '_viewer_click_connected', False):
        try:
            self.viewer.imageClicked.connect(self._on_viewer_image_clicked)
            self._viewer_click_connected = True
        except Exception as _qcv_exc:
            _qcv_suppress(_qcv_exc, 'core/_utils_ops.py:viewer-click-connect')
    self.viewer.update_image(src)
    self.viewer.set_image_pick_active(bool(getattr(self, "_image_pick_mode", None)))
    ov = getattr(self, "overlay_image", None) or getattr(self, "overlay_path", None)
    if ov is not None:
        self.viewer.update_overlay(ov)
    else:
        self.viewer.clear_overlay()
    self.viewer.update_info()
    self.viewer.show()
    self.viewer.raise_()
    self.viewer.activateWindow()


def _normalize_qt_pen_style(val):
    try:
        if val in (QC.Qt_PenStyle_NoPen, QC.Qt_PenStyle_SolidLine, QC.Qt_PenStyle_DashLine, QC.Qt_PenStyle_DotLine, QC.Qt_PenStyle_DashDotLine, QC.Qt_PenStyle_DashDotDotLine, QC.Qt_PenStyle_CustomDashLine):
            return val
    except Exception as _qcv_exc:
        _qcv_suppress(_qcv_exc, "core/_utils_ops.py:1380")
    try:
        ival = enum_int(val)
        mapping = {
            enum_int(QC.Qt_PenStyle_NoPen): QC.Qt_PenStyle_NoPen,
            enum_int(QC.Qt_PenStyle_SolidLine): QC.Qt_PenStyle_SolidLine,
            enum_int(QC.Qt_PenStyle_DashLine): QC.Qt_PenStyle_DashLine,
            enum_int(QC.Qt_PenStyle_DotLine): QC.Qt_PenStyle_DotLine,
            enum_int(QC.Qt_PenStyle_DashDotLine): QC.Qt_PenStyle_DashDotLine,
            enum_int(QC.Qt_PenStyle_DashDotDotLine): QC.Qt_PenStyle_DashDotDotLine,
            enum_int(QC.Qt_PenStyle_CustomDashLine): QC.Qt_PenStyle_CustomDashLine,
        }
        return mapping.get(ival, QC.Qt_PenStyle_SolidLine)
    except Exception:
        return QC.Qt_PenStyle_SolidLine

def _parse_qcolor_component(value):

    try:
        txt = str(value).strip()
        match = re.fullmatch(r"([+-]?)(\d+)(?:\.(\d*))?", txt)
        if match is None:
            return None
        number = int(match.group(2))
        if match.group(1) == "-":
            number = -number
        return max(0, min(255, number))
    except Exception:
        return None

def _parse_qcolor_value(val, default=None):
    if isinstance(val, QColor):
        return QColor(val)
    if val is None:
        return QColor(default) if default is not None else None
    try:
        txt = str(val).strip()
        if not txt:
            return QColor(default) if default is not None else None
        txt = txt.split(',rgb:')[0]
        parts = [part.strip() for part in txt.split(',') if part.strip()]
        if len(parts) >= 3:
            channels = [_parse_qcolor_component(part) for part in parts[:4]]
            if all(channel is not None for channel in channels[:3]):
                alpha = channels[3] if len(channels) >= 4 and channels[3] is not None else 255
                return QColor(channels[0], channels[1], channels[2], alpha)
        c = QColor(txt)
        if c.isValid():
            return c
    except Exception as _qcv_exc:
        _qcv_suppress(_qcv_exc, "core/_utils_ops.py:_parse_qcolor_value")
    return QColor(default) if default is not None else None

def _float_prop(props, keys, default=None):
    if isinstance(keys, str):
        keys = [keys]
    for k in keys:
        try:
            if k in props and props[k] not in (None, ''):
                return float(str(props[k]).replace(',', '.'))
        except Exception as _qcv_exc:
            _qcv_suppress(_qcv_exc, "core/_utils_ops.py:1427")
    return default


def _str_prop(props, keys, default=''):
    if isinstance(keys, str):
        keys = [keys]
    for k in keys:
        try:
            if k in props and props[k] not in (None, ''):
                return str(props[k])
        except Exception as _qcv_exc:
            _qcv_suppress(_qcv_exc, "core/_utils_ops.py:1439")
    return default


def _parse_dash_pattern_value(value):
    if value in (None, ''):
        return []
    if isinstance(value, (list, tuple)):
        raw = list(value)
    else:
        raw = re.split(r'[;,\s]+', str(value).strip())
    out = []
    for item in raw:
        try:
            v = float(item)
            if math.isfinite(v) and v > 0.0:
                out.append(v)
        except Exception as _qcv_exc:
            _qcv_suppress(_qcv_exc, "core/_utils_ops.py:1776")
            continue
    if len(out) < 2:
        return []
    if len(out) % 2:
        out = out[:-1]
    return out


def _qgis_line_pen_style(sl, props=None, default=QC.Qt_PenStyle_SolidLine):
    props = props or {}
    dash_pattern = []
    try:
        use_custom = bool(sl.useCustomDashPattern()) if hasattr(sl, 'useCustomDashPattern') else False
    except Exception:
        use_custom = False
    if not use_custom:
        raw = str(props.get('use_custom_dash', props.get('use_custom_dash_pattern', '')) or '').strip().lower()
        use_custom = raw in ('1', 'true', 'yes')
    if use_custom:
        try:
            dash_pattern = _parse_dash_pattern_value(list(sl.customDashVector())) if hasattr(sl, 'customDashVector') else []
        except Exception:
            dash_pattern = []
        if not dash_pattern:
            dash_pattern = _parse_dash_pattern_value(props.get('customdash', props.get('custom_dash', '')))
        if dash_pattern:
            return QC.Qt_PenStyle_CustomDashLine, dash_pattern
    try:
        if hasattr(sl, 'penStyle') and callable(getattr(sl, 'penStyle', None)):
            style = _normalize_qt_pen_style(sl.penStyle())
            if style != QC.Qt_PenStyle_CustomDashLine:
                return style, []
    except Exception as _qcv_exc:
        _qcv_suppress(_qcv_exc, "core/_utils_ops.py:1809")
    text = _str_prop(props, ['line_style', 'outline_style', 'style'], '')
    return _pen_style_from_text(text, default), []


def _pen_style_from_text(txt, default=QC.Qt_PenStyle_SolidLine):
    t = (txt or '').strip().lower()
    mapping = {
        'no': QC.Qt_PenStyle_NoPen, 'none': QC.Qt_PenStyle_NoPen,
        'solid': QC.Qt_PenStyle_SolidLine,
        'dash': QC.Qt_PenStyle_DashLine, 'dashed': QC.Qt_PenStyle_DashLine,
        'dot': QC.Qt_PenStyle_DotLine, 'dotted': QC.Qt_PenStyle_DotLine,
        'dash dot': QC.Qt_PenStyle_DashDotLine, 'dashdot': QC.Qt_PenStyle_DashDotLine,
        'dash dot dot': QC.Qt_PenStyle_DashDotDotLine, 'dashdotdot': QC.Qt_PenStyle_DashDotDotLine,
    }
    return mapping.get(t, default)

def _mm_to_px_estimate(mm):
    try:
        return max(1.0, float(mm) * 3.78)
    except Exception:
        return 4.0

def _crop_nontransparent_qimage(img, alpha_threshold=6, pad=0):
    if img is None or img.isNull():
        return None
    try:
        src = img.convertToFormat(QC.QImage_Format_Format_RGBA8888)
        nbytes = int(src.width()) * int(src.height()) * 4
        ptr = src.constBits() if hasattr(src, 'constBits') else src.bits()
        if hasattr(ptr, 'asstring'):
            raw = ptr.asstring(nbytes)
        else:
            if hasattr(ptr, 'setsize'):
                ptr.setsize(nbytes)
            raw = bytes(ptr)
        if len(raw) < nbytes:
            return src
        arr = np.frombuffer(raw[:nbytes], np.uint8).copy().reshape((src.height(), src.width(), 4))
        ys, xs = np.where(arr[:, :, 3] > int(alpha_threshold))
        if xs.size == 0 or ys.size == 0:
            return src
        x0 = max(0, int(xs.min()) - int(pad))
        y0 = max(0, int(ys.min()) - int(pad))
        x1 = min(src.width() - 1, int(xs.max()) + int(pad))
        y1 = min(src.height() - 1, int(ys.max()) + int(pad))
        return src.copy(x0, y0, max(1, x1 - x0 + 1), max(1, y1 - y0 + 1))
    except Exception:
        return img

def _render_symbol_preview_tile(sym, size=96):
    if sym is None:
        return None
    side = max(48, int(size or 96))
    img = None
    try:
        if hasattr(sym, 'bigSymbolPreviewImage'):
            img = sym.bigSymbolPreviewImage()
    except Exception:
        img = None
    if img is None or img.isNull():
        try:
            img = QImage(side, side, QC.QImage_Format_Format_ARGB32_Premultiplied)
            img.fill(QColor(0, 0, 0, 0))
            p = QPainter(img)
            try:
                if hasattr(sym, 'drawPreviewIcon'):
                    sym.drawPreviewIcon(p, QSize(side, side))
            finally:
                p.end()
        except Exception:
            img = None
    if img is None or img.isNull():
        return None
    try:
        img = img.convertToFormat(QC.QImage_Format_Format_RGBA8888)
    except Exception as _qcv_exc:
        _qcv_suppress(_qcv_exc, "core/_utils_ops.py:1519")
    img = _crop_nontransparent_qimage(img, alpha_threshold=6, pad=1) or img
    try:
        if img.width() > 12 and img.height() > 12:
            img = img.copy(1, 1, max(1, img.width() - 2), max(1, img.height() - 2))
    except Exception as _qcv_exc:
        _qcv_suppress(_qcv_exc, "core/_utils_ops.py:1525")
    return img


def _texture_key_from_image(img):
    if img is None or img.isNull():
        return None
    try:
        ck = int(img.cacheKey())
    except Exception:
        ck = id(img)
    return (ck, int(img.width()), int(img.height()))

def _symbol_layer_props_safe(sl):
    try:
        return sl.properties() or {}
    except Exception:
        return {}

def _extract_first_line_symbol_props(sym):
    out = {}
    if sym is None:
        return out
    try:
        n = int(sym.symbolLayerCount())
    except Exception:
        n = 0
    for i in range(n):
        try:
            sl = sym.symbolLayer(i)
        except Exception:
            sl = None
        if sl is None:
            continue
        props = _symbol_layer_props_safe(sl)
        lname = ((getattr(sl, 'layerType', lambda: '')() or '') + ' ' + sl.__class__.__name__).lower()
        if 'simpleline' in lname or 'markerline' in lname:
            out.update(props)
            return out
    return out

def _extract_first_marker_symbol_props(sym):
    out = {}
    if sym is None:
        return out
    try:
        n = int(sym.symbolLayerCount())
    except Exception:
        n = 0
    for i in range(n):
        try:
            sl = sym.symbolLayer(i)
        except Exception:
            sl = None
        if sl is None:
            continue
        props = _symbol_layer_props_safe(sl)
        lname = ((getattr(sl, 'layerType', lambda: '')() or '') + ' ' + sl.__class__.__name__).lower()
        if 'simplemarker' in lname or 'svgmarker' in lname:
            out.update(props)
            return out
    return out

def _extract_qgis_fill_style_from_symbol(sym, default_fill, default_line, default_width):
    fill_style = {
        'kind': 'simple',
        'color': QColor(default_fill),
        'outline_color': QColor(default_line),
        'outline_width': float(default_width),
        'pen_style': QC.Qt_PenStyle_SolidLine,
    }
    if sym is None:
        return fill_style

    try:
        nsl = int(sym.symbolLayerCount())
    except Exception:
        nsl = 0

    for i in range(nsl):
        try:
            sl = sym.symbolLayer(i)
        except Exception:
            sl = None
        if sl is None:
            continue
        try:
            props = sl.properties() or {}
        except Exception:
            props = {}
        lname = ((getattr(sl, 'layerType', lambda: '')() or '') + ' ' + sl.__class__.__name__).lower()

        if 'simplefill' in lname:

            try:
                fc = sl.color() if hasattr(sl, 'color') else None
            except Exception:
                fc = None
            if fc is None or not fc.isValid():
                fc = _parse_qcolor_value(props.get('color'), fill_style.get('color'))

            try:
                oc = sl.strokeColor() if hasattr(sl, 'strokeColor') else None
            except Exception:
                oc = None
            if oc is None or not oc.isValid():
                oc = _parse_qcolor_value(props.get('outline_color'), fill_style.get('outline_color'))

            try:
                ow = float(sl.strokeWidth()) if hasattr(sl, 'strokeWidth') else None
            except Exception:
                ow = None
            if ow is None or (not math.isfinite(ow)) or ow < 0:
                ow = _float_prop(
                    props,
                    ['outline_width', 'border_width', 'stroke_width'],
                    fill_style.get('outline_width', default_width),
                )

            try:
                ps = _normalize_qt_pen_style(sl.strokeStyle()) if hasattr(sl, 'strokeStyle') else None
            except Exception:
                ps = None
            if ps is None:
                ps = _pen_style_from_text(
                    _str_prop(props, ['outline_style', 'line_style'], 'solid'),
                    QC.Qt_PenStyle_SolidLine,
                )

            try:
                brush_style = sl.brushStyle() if hasattr(sl, 'brushStyle') else None
                style_name = 'nobrush' if brush_style == QC.Qt_BrushStyle_NoBrush else 'solid'
            except Exception:
                style_name = _str_prop(props, 'style', 'solid')

            fill_style = {
                'kind': 'simple',
                'color': QColor(fc or default_fill),
                'outline_color': QColor(oc or default_line),
                'outline_width': float(ow if ow is not None else default_width),
                'pen_style': ps,
                'style_name': style_name,
            }
            continue

        if 'gradientfill' in lname:
            c1 = _parse_qcolor_value(props.get('color1'), fill_style.get('color')) or QColor(default_fill)
            c2 = _parse_qcolor_value(props.get('color2'), QColor(max(0, c1.red()-40), max(0, c1.green()-40), max(0, c1.blue()-40), c1.alpha()))
            angle = _float_prop(props, ['angle', 'gradient_angle'], 0.0) or 0.0
            gtype = _str_prop(props, ['gradient_type', 'type'], 'linear').lower()
            fill_style = {
                'kind': 'gradient',
                'color1': QColor(c1),
                'color2': QColor(c2),
                'angle_deg': float(angle),
                'gradient_type': gtype,
                'outline_color': QColor(fill_style.get('outline_color', default_line)),
                'outline_width': float(fill_style.get('outline_width', default_width)),
                'pen_style': fill_style.get('pen_style', QC.Qt_PenStyle_SolidLine),
            }
            continue

        if 'linepatternfill' in lname:
            bg = QColor(fill_style.get('color', default_fill))
            try:
                subsym = sl.subSymbol() if hasattr(sl, 'subSymbol') else None
            except Exception:
                subsym = None
            sub_props = _extract_first_line_symbol_props(subsym)
            line_color = (_parse_qcolor_value(sub_props.get('line_color'), None) or
                          _parse_qcolor_value(sub_props.get('color'), None) or
                          _parse_qcolor_value(props.get('line_color'), None) or
                          _parse_qcolor_value(props.get('color'), fill_style.get('outline_color')) or QColor(default_line))
            angle = _float_prop(props, ['lineAngle', 'angle'], 45.0) or 45.0
            spacing = _float_prop(props, ['distance', 'lineDistance', 'spacing'], 2.0) or 2.0
            lw = (_float_prop(sub_props, ['line_width', 'width'], None) or
                  _float_prop(props, ['line_width', 'width', 'outline_width'], 0.26) or 0.26)
            pen_style = _pen_style_from_text(_str_prop(sub_props, ['line_style'], _str_prop(props, ['line_style'], 'solid')), QC.Qt_PenStyle_SolidLine)
            fill_style = {
                'kind': 'line_pattern',
                'bg_color': bg,
                'line_color': QColor(line_color),
                'spacing_px': _mm_to_px_estimate(spacing),
                'line_width_px': _mm_to_px_estimate(lw),
                'angle_deg': float(angle),
                'outline_color': QColor(fill_style.get('outline_color', default_line)),
                'outline_width': float(fill_style.get('outline_width', default_width)),
                'pen_style': pen_style,
            }
            continue

        if 'pointpatternfill' in lname:
            bg = QColor(fill_style.get('color', default_fill))
            try:
                subsym = sl.subSymbol() if hasattr(sl, 'subSymbol') else None
            except Exception:
                subsym = None
            sub_props = _extract_first_marker_symbol_props(subsym)
            pt_color = (_parse_qcolor_value(sub_props.get('color'), None) or
                        _parse_qcolor_value(props.get('color'), fill_style.get('outline_color')) or QColor(default_line))
            dx = _float_prop(props, ['distance_x', 'distanceX', 'horizontal_distance'], 3.0) or 3.0
            dy = _float_prop(props, ['distance_y', 'distanceY', 'vertical_distance'], dx) or dx
            size = (_float_prop(sub_props, ['size'], None) or _float_prop(props, ['point_size', 'size'], 1.2) or 1.2)
            shape = _str_prop(sub_props, ['name', 'shape'], _str_prop(props, ['name', 'shape', 'point_shape'], 'circle')).lower()
            fill_style = {
                'kind': 'point_pattern',
                'bg_color': bg,
                'point_color': QColor(pt_color),
                'spacing_x_px': _mm_to_px_estimate(dx),
                'spacing_y_px': _mm_to_px_estimate(dy),
                'point_size_px': _mm_to_px_estimate(size),
                'shape': shape,
                'outline_color': QColor(fill_style.get('outline_color', default_line)),
                'outline_width': float(fill_style.get('outline_width', default_width)),
                'pen_style': fill_style.get('pen_style', QC.Qt_PenStyle_SolidLine),
            }
            continue

    try:
        kind = str(fill_style.get('kind', 'simple') or 'simple').lower()
        style_name = str(fill_style.get('style_name', 'solid') or 'solid').lower()
        use_preview_texture = (kind in ('gradient', 'line_pattern', 'point_pattern')) or (kind == 'simple' and style_name not in ('solid', 'nobrush', 'no_brush', 'none'))
        if use_preview_texture:
            tex = _render_symbol_preview_tile(sym, size=112)
            if tex is not None and (not tex.isNull()):
                fill_style['texture_img'] = tex
                fill_style['texture_key'] = _texture_key_from_image(tex)
                fill_style['texture_mode'] = 'stretch' if kind == 'gradient' else 'tile'
    except Exception as _qcv_exc:
        _qcv_suppress(_qcv_exc, "core/_utils_ops.py:1720")

    return fill_style

def _renderer_name(renderer):
    try:
        return str(renderer.type() or '').lower()
    except Exception:
        return str(renderer.__class__.__name__).lower() if renderer is not None else ''

def _safe_symbol_from_renderer(renderer, feat=None, layer=None):

    if renderer is None:
        return None, None
    try:
        name = _renderer_name(renderer)

        if feat is not None and ('categorized' in name or isinstance(renderer, QgsCategorizedSymbolRenderer)):
            attr = None
            try:
                attr = renderer.classAttribute()
            except Exception:
                attr = None
            val = None
            if attr:
                try:
                    val = feat[attr]
                except Exception:
                    val = None
            try:
                for cat in renderer.categories():
                    cval = cat.value()
                    if val == cval or str(val) == str(cval):
                        sym = cat.symbol()
                        return sym, cat
            except Exception as _qcv_exc:
                _qcv_suppress(_qcv_exc, "core/_utils_ops.py:safe_symbol_categorized")

        if feat is not None and ('graduated' in name or isinstance(renderer, QgsGraduatedSymbolRenderer)):
            attr = None
            try:
                attr = renderer.classAttribute()
            except Exception:
                attr = None
            val = None
            if attr:
                try:
                    val = feat[attr]
                except Exception:
                    val = None
            if val is not None:
                try:
                    fval = float(val)
                    for rng in renderer.ranges():
                        try:
                            if rng.lowerValue() <= fval <= rng.upperValue():
                                sym = rng.symbol()
                                return sym, rng
                        except Exception as _qcv_exc:
                            _qcv_suppress(_qcv_exc, "core/_utils_ops.py:safe_symbol_graduated_range")
                            continue
                except Exception as _qcv_exc:
                    _qcv_suppress(_qcv_exc, "core/_utils_ops.py:safe_symbol_graduated")

        if hasattr(renderer, 'symbol'):
            try:
                sym = renderer.symbol()
                return sym, renderer
            except Exception as _qcv_exc:
                _qcv_suppress(_qcv_exc, "core/_utils_ops.py:safe_symbol_single")
    except Exception as _qcv_exc:
        _qcv_suppress(_qcv_exc, "core/_utils_ops.py:safe_symbol")
    return None, None

def _extract_qgis_layer_style(self, layer, feat=None, fallback=None):

    fallback = fallback or LayerStyle(layer=layer)
    color = QColor(getattr(fallback, 'color', QColor(0, 255, 0, 255)))
    fill_color = QColor(getattr(fallback, 'fill_color', color))
    width = float(getattr(fallback, 'width', 2.0) or 2.0)
    pen_style = _normalize_qt_pen_style(getattr(fallback, 'pen_style', QC.Qt_PenStyle_SolidLine))
    dash_pattern = list(getattr(fallback, 'qgis_dash_pattern', []) or [])
    opacity = _opacity_factor(getattr(fallback, 'opacity', 1.0), 1.0)
    fill_polygons = bool(getattr(fallback, 'fill_polygons', True))
    fill_style = getattr(fallback, 'qgis_fill_style', None)

    if layer is None:
        return dict(color=color, fill_color=fill_color, width=width, pen_style=pen_style, dash_pattern=dash_pattern, opacity=opacity, fill_polygons=fill_polygons, fill_style=fill_style)

    try:
        renderer = layer.renderer()
    except Exception:
        renderer = None

    sym = None
    symbol_owner = None
    if renderer is not None:
        sym, symbol_owner = _safe_symbol_from_renderer(renderer, feat=feat, layer=layer)

    if sym is None:
        return dict(color=color, fill_color=fill_color, width=width, pen_style=pen_style, dash_pattern=dash_pattern, opacity=opacity, fill_polygons=fill_polygons, fill_style=fill_style)

    opacity = _qgis_style_opacity(layer, renderer=renderer, symbol=sym, fallback=opacity)

    try:
        c0 = sym.color()
        if c0 is not None:
            color = QColor(c0)
    except Exception as _qcv_exc:
        _qcv_suppress(_qcv_exc, "core/_utils_ops.py:1829")

    try:
        if hasattr(sym, 'width') and callable(getattr(sym, 'width', None)):
            w = float(sym.width())
            if math.isfinite(w) and w > 0:
                width = w
    except Exception as _qcv_exc:
        _qcv_suppress(_qcv_exc, "core/_utils_ops.py:1837")

    try:
        if hasattr(sym, 'size') and callable(getattr(sym, 'size', None)):
            s = float(sym.size())
            if math.isfinite(s) and s > 0:
                width = max(width, s * 0.35)
    except Exception as _qcv_exc:
        _qcv_suppress(_qcv_exc, "core/_utils_ops.py:1845")

    try:
        nsl = int(sym.symbolLayerCount())
    except Exception:
        nsl = 0

    for i in range(nsl):
        try:
            sl = sym.symbolLayer(i)
        except Exception:
            sl = None
        if sl is None:
            continue
        lname = ((getattr(sl, 'layerType', lambda: '')() or '') + ' ' + sl.__class__.__name__).lower()
        try:
            if 'simpleline' in lname:
                color = QColor(sl.color())
            elif hasattr(sl, 'strokeColor') and callable(getattr(sl, 'strokeColor', None)):
                sc = sl.strokeColor()
                if sc is not None:
                    color = QColor(sc)
            elif hasattr(sl, 'color') and callable(getattr(sl, 'color', None)):
                sc = sl.color()
                if sc is not None:
                    color = QColor(sc)
        except Exception as _qcv_exc:
            _qcv_suppress(_qcv_exc, "core/_utils_ops.py:1869")
        try:
            if hasattr(sl, 'fillColor') and callable(getattr(sl, 'fillColor', None)):
                fc = sl.fillColor()
                if fc is not None and fc.isValid():
                    fill_color = QColor(fc)
                    fill_polygons = True
        except Exception as _qcv_exc:
            _qcv_suppress(_qcv_exc, "core/_utils_ops.py:1877")
        try:
            if hasattr(sl, 'brushStyle') and callable(getattr(sl, 'brushStyle', None)):
                bsty = sl.brushStyle()
                if bsty == QC.Qt_BrushStyle_NoBrush:
                    fill_polygons = False
        except Exception as _qcv_exc:
            _qcv_suppress(_qcv_exc, "core/_utils_ops.py:1884")
        try:
            if 'simpleline' in lname:
                w = float(sl.width())
                if math.isfinite(w) and w >= 0:
                    width = w
            elif hasattr(sl, 'strokeWidth') and callable(getattr(sl, 'strokeWidth', None)):
                w = float(sl.strokeWidth())
                if math.isfinite(w) and w >= 0:
                    width = max(0.0, w)
            elif hasattr(sl, 'width') and callable(getattr(sl, 'width', None)):
                w = float(sl.width())
                if math.isfinite(w) and w >= 0:
                    width = max(0.0, w)
        except Exception as _qcv_exc:
            _qcv_suppress(_qcv_exc, "core/_utils_ops.py:1895")
        try:
            props = _symbol_layer_props_safe(sl)
            if 'simpleline' in lname or hasattr(sl, 'penStyle'):
                candidate_style, candidate_dash = _qgis_line_pen_style(sl, props, pen_style)
                pen_style = candidate_style
                dash_pattern = list(candidate_dash or [])
            elif hasattr(sl, 'strokeStyle'):
                pen_style = _normalize_qt_pen_style(sl.strokeStyle())
        except Exception as _qcv_exc:
            _qcv_suppress(_qcv_exc, "core/_utils_ops.py:qgis_line_pen")

    if isinstance(sym, QgsLineSymbol):
        # QGIS lines supply a stroke, with no independent fill for extrusion walls.
        fill_color = QColor(color)
    try:
        fill_style = _extract_qgis_fill_style_from_symbol(sym, fill_color, color, width)
    except Exception:
        fill_style = fill_style

    try:
        fk = str((fill_style or {}).get('kind', 'simple')).lower()
        if fk in ('simple', 'gradient', 'line_pattern', 'point_pattern'):
            fill_polygons = True
    except Exception as _qcv_exc:
        _qcv_suppress(_qcv_exc, "core/_utils_ops.py:1912")


    _ = symbol_owner
    return dict(color=color, fill_color=fill_color, width=width, pen_style=pen_style, dash_pattern=dash_pattern, opacity=opacity, fill_polygons=fill_polygons, fill_style=fill_style)


def _extract_qgis_label_settings(layer):
    out = {
        'enabled': False,
        'is_expression': False,
        'expr': '',
        'field_name': None,
        'size': 12,
        'text_color': QColor(20, 20, 20, 255),
        'bg': False,
        'bg_color': QColor(255, 255, 255, 220),
    }
    if layer is None:
        return out
    try:
        if not bool(layer.labelsEnabled()):
            return out
    except Exception:
        return out
    try:
        labeling = layer.labeling()
        settings = labeling.settings() if labeling is not None and hasattr(labeling, 'settings') else None
    except Exception:
        settings = None
    if settings is None:
        return out

    out['enabled'] = True
    try:
        expr = str(getattr(settings, 'fieldName', '') or '')
        out['expr'] = expr
    except Exception:
        expr = ''
    try:
        is_expr = bool(getattr(settings, 'isExpression', False))
    except Exception:
        is_expr = False
    out['is_expression'] = is_expr
    out['field_name'] = None if is_expr else (expr or None)

    try:
        fmt = settings.format() if hasattr(settings, 'format') else None
    except Exception:
        fmt = None
    if fmt is not None:
        try:
            c = fmt.color()
            if c is not None:
                out['text_color'] = QColor(c)
        except Exception as _qcv_exc:
            _qcv_suppress(_qcv_exc, "core/_utils_ops.py:1966")
        try:
            sz = float(fmt.size())
            if math.isfinite(sz) and sz > 0:
                out['size'] = max(6, int(round(sz)))
        except Exception as _qcv_exc:
            _qcv_suppress(_qcv_exc, "core/_utils_ops.py:1972")
        try:
            bg = fmt.background()
            if bg is not None and hasattr(bg, 'enabled') and bg.enabled():
                out['bg'] = True
                try:
                    fc = bg.fillColor()
                    if fc is not None:
                        out['bg_color'] = QColor(fc)
                except Exception as _qcv_exc:
                    _qcv_suppress(_qcv_exc, "core/_utils_ops.py:1982")
        except Exception as _qcv_exc:
            _qcv_suppress(_qcv_exc, "core/_utils_ops.py:1984")
    return out

def _sync_layer_labels_from_qgis(self, sty):
    if not bool(getattr(sty, 'use_qgis_labels', True)):
        return sty
    try:
        qlbl = _extract_qgis_label_settings(getattr(sty, 'layer', None))
        sty.show_labels = bool(qlbl.get('enabled', False))
        sty.qgis_label_is_expression = bool(qlbl.get('is_expression', False))
        sty.qgis_label_expr = str(qlbl.get('expr', '') or '')
        if sty.qgis_label_is_expression:
            sty.label_field = None
            sty.label_text = sty.qgis_label_expr
        else:
            sty.label_field = qlbl.get('field_name')
            sty.label_text = ''
        sty.label_size = int(qlbl.get('size', getattr(sty, 'label_size', 12)))
        sty.label_text_color = QColor(qlbl.get('text_color', getattr(sty, 'label_text_color', QColor(20,20,20,255))))
        sty.label_bg = bool(qlbl.get('bg', False))
        sty.label_bg_color = QColor(qlbl.get('bg_color', getattr(sty, 'label_bg_color', QColor(255,255,255,220))))
        sty.label_halo = False
    except Exception as _qcv_exc:
        _qcv_suppress(_qcv_exc, "core/_utils_ops.py:2008")
    return sty

def _sync_layer_style_from_qgis(self, sty, feat=None):
    if not bool(getattr(sty, 'use_qgis_style', True)):
        return sty
    try:
        lyr = getattr(sty, 'layer', None)
        theme_style_name = str(getattr(sty, 'qgis_theme_style_name', '') or '')
        if theme_style_name and '_temporarily_extract_style_from_named_qgis_style' in globals():
            qsty = _temporarily_extract_style_from_named_qgis_style(self, lyr, theme_style_name, sty, feat=feat)
        else:
            qsty = _extract_qgis_layer_style(self, lyr, feat=feat, fallback=sty)
        sty.color = qsty['color']
        sty.fill_color = qsty['fill_color']
        sty.width = qsty['width']
        sty.pen_style = qsty['pen_style']
        sty.qgis_dash_pattern = list(qsty.get('dash_pattern', []) or [])
        sty.opacity = _opacity_factor(qsty.get('opacity', getattr(sty, 'opacity', 1.0)), 1.0)
        sty.fill_polygons = qsty['fill_polygons']
        sty.qgis_fill_style = qsty.get('fill_style')
        try:
            if str((sty.qgis_fill_style or {}).get('kind', 'simple')).lower() in ('gradient', 'line_pattern', 'point_pattern', 'simple'):
                sty.fill_polygons = True
        except Exception as _qcv_exc:
            _qcv_suppress(_qcv_exc, "core/_utils_ops.py:2033")
    except Exception as _qcv_exc:
        _qcv_suppress(_qcv_exc, "core/_utils_ops.py:2035")
    return sty


def sync_all_layer_styles_from_qgis(self):
    changed = False
    for sty in getattr(self, 'layer_styles', []):
        before = (
            sty.color.rgba() if getattr(sty, 'color', None) else None,
            getattr(getattr(sty, 'fill_color', None), 'rgba', lambda: None)(),
            float(getattr(sty, 'width', 0.0) or 0.0),
            float(getattr(sty, 'opacity', 1.0) or 1.0),
            enum_int(getattr(sty, 'pen_style', QC.Qt_PenStyle_SolidLine)),
            tuple(float(v) for v in (getattr(sty, 'qgis_dash_pattern', []) or [])),
            bool(getattr(sty, 'fill_polygons', True)),
            repr(getattr(sty, 'qgis_fill_style', None)),
            bool(getattr(sty, 'show_labels', False)),
            getattr(sty, 'label_field', None),
            getattr(sty, 'label_text', ''),
            int(getattr(sty, 'label_size', 0) or 0),
            getattr(getattr(sty, 'label_text_color', None), 'rgba', lambda: None)(),
            bool(getattr(sty, 'label_bg', False)),
            getattr(getattr(sty, 'label_bg_color', None), 'rgba', lambda: None)(),
        )
        if bool(getattr(sty, 'use_qgis_style', True)):
            _sync_layer_style_from_qgis(self, sty, feat=None)
        if bool(getattr(sty, 'use_qgis_labels', True)):
            _sync_layer_labels_from_qgis(self, sty)
        after = (
            sty.color.rgba() if getattr(sty, 'color', None) else None,
            getattr(getattr(sty, 'fill_color', None), 'rgba', lambda: None)(),
            float(getattr(sty, 'width', 0.0) or 0.0),
            float(getattr(sty, 'opacity', 1.0) or 1.0),
            enum_int(getattr(sty, 'pen_style', QC.Qt_PenStyle_SolidLine)),
            tuple(float(v) for v in (getattr(sty, 'qgis_dash_pattern', []) or [])),
            bool(getattr(sty, 'fill_polygons', True)),
            repr(getattr(sty, 'qgis_fill_style', None)),
            bool(getattr(sty, 'show_labels', False)),
            getattr(sty, 'label_field', None),
            getattr(sty, 'label_text', ''),
            int(getattr(sty, 'label_size', 0) or 0),
            getattr(getattr(sty, 'label_text_color', None), 'rgba', lambda: None)(),
            bool(getattr(sty, 'label_bg', False)),
            getattr(getattr(sty, 'label_bg_color', None), 'rgba', lambda: None)(),
        )
        changed = changed or (before != after)
    return changed

def _ensure_qgis_layer_visible(self, layer):

    if layer is None:
        return False
    try:
        root = QgsProject.instance().layerTreeRoot()
        node = root.findLayer(layer.id()) if root is not None else None
        if node is None:
            return False
        try:
            node.setItemVisibilityChecked(True)
        except Exception as _qcv_exc:
            _qcv_suppress(_qcv_exc, "core/_utils_ops.py:2502")
        parent = node.parent()
        guard = 0
        while parent is not None and guard < 64:
            try:
                if hasattr(parent, 'setItemVisibilityChecked'):
                    parent.setItemVisibilityChecked(True)
            except Exception as _qcv_exc:
                _qcv_suppress(_qcv_exc, "core/_utils_ops.py:2510")
            try:
                parent = parent.parent()
            except Exception:
                parent = None
            guard += 1
        try:
            self.iface.mapCanvas().refresh()
        except Exception as _qcv_exc:
            _qcv_suppress(_qcv_exc, "core/_utils_ops.py:2519")
        return True
    except Exception as exc:
        _qcv_suppress(exc, "core/_utils_ops.py:ensure_qgis_layer_visible")
        return False


def _apply_theme_to_qgis_canvas(self, theme_name):

    name = str(theme_name or '').strip()
    if not name or name.startswith('—'):
        return False
    try:
        coll = _qgis_theme_collection()
        if coll is None or not coll.hasMapTheme(name):
            return False
        root = QgsProject.instance().layerTreeRoot()
        model = None
        try:
            view = self.iface.layerTreeView()
            model = view.layerTreeModel() if view is not None else None
        except Exception:
            model = None
        if root is None or model is None:
            return False
        prev = getattr(self, '_suspend_theme_auto_apply', False)
        self._suspend_theme_auto_apply = True
        try:
            coll.applyTheme(name, root, model)
        finally:
            self._suspend_theme_auto_apply = prev
        try:
            self.iface.mapCanvas().refresh()
        except Exception as _qcv_exc:
            _qcv_suppress(_qcv_exc, "core/_utils_ops.py:2553")
        return True
    except Exception as exc:
        _qcv_suppress(exc, "core/_utils_ops.py:apply_theme_to_qgis_canvas")
        return False


def _qgis_theme_collection():
    try:
        return QgsProject.instance().mapThemeCollection()
    except Exception:
        return None

def _update_qgis_theme_from_current_state(self, theme_name):



    name = str(theme_name or '').strip()
    if not name or name.startswith('—'):
        return False
    try:
        coll = _qgis_theme_collection()
        if coll is None or not coll.hasMapTheme(name):
            return False
        root = QgsProject.instance().layerTreeRoot()
        view = self.iface.layerTreeView()
        model = view.layerTreeModel() if view is not None else None
        if root is None or model is None:
            return False
        state = QgsMapThemeCollection.createThemeFromCurrentState(root, model)
        coll.update(name, state)
        QgsProject.instance().setDirty(True)
        return True
    except Exception as exc:
        _qcv_suppress(exc, "core/_utils_ops.py:update_qgis_theme_native")
        return False

def refresh_qgis_themes(self):

    combo = getattr(self, 'cmb_qgis_theme', None)
    if combo is None:
        return
    current = combo.currentData()
    if current is None:
        try:
            current = combo.currentText()
        except Exception:
            current = ''
    combo.blockSignals(True)
    try:
        combo.clear()
        combo.addItem(tr('— no theme —'), '')
        coll = _qgis_theme_collection()
        names = []
        if coll is not None:
            try:
                names = list(coll.mapThemes())
            except Exception:
                names = []
        for name in names:


            if str(name).startswith('__QCALVIEW_PDV__'):
                continue
            combo.addItem(tr(str(name)), str(name))
        idx = combo.findData(current)
        if idx < 0 and current:
            idx = combo.findText(str(current))
        combo.setCurrentIndex(idx if idx >= 0 else 0)
    finally:
        combo.blockSignals(False)

def _ordered_theme_vector_layers(theme_name, camera_layer=None):

    coll = _qgis_theme_collection()
    if coll is None or not theme_name:
        return [], {}
    try:
        visible_ids = set(str(x) for x in coll.mapThemeVisibleLayerIds(theme_name))
    except Exception:
        visible_ids = set()
        try:
            visible_layers = coll.mapThemeVisibleLayers(theme_name)
            visible_ids = set(str(lyr.id()) for lyr in visible_layers if lyr is not None)
        except Exception as _qcv_exc:
            _qcv_suppress(_qcv_exc, "core/_utils_ops.py:2139")


    try:
        style_overrides = _camera_theme_style_names(None, theme_name)
    except Exception:
        style_overrides = {}
    try:
        ordered = list(coll.masterLayerOrder())
    except Exception:
        try:
            ordered = list(QgsProject.instance().layerTreeRoot().layerOrder())
        except Exception:
            try:
                ordered = [lyr for lyr in QgsProject.instance().mapLayers().values()]
            except Exception:
                ordered = []
    cam_id = None
    try:
        cam_id = camera_layer.id() if camera_layer is not None else None
    except Exception:
        cam_id = None
    out = []
    for lyr in ordered:
        if not isinstance(lyr, QgsVectorLayer):
            continue
        try:
            lid = lyr.id()
        except Exception as _qcv_exc:
            _qcv_suppress(_qcv_exc, "core/_utils_ops.py:2166")
            continue
        if lid not in visible_ids:
            continue
        if cam_id and lid == cam_id:
            continue
        try:
            if QgsWkbTypes.geometryType(lyr.wkbType()) == QC.QgsWkbTypes_GeometryType_NullGeometry:
                continue
        except Exception as _qcv_exc:
            _qcv_suppress(_qcv_exc, "core/_utils_ops.py:2175")
        out.append(lyr)
    return out, style_overrides


def _temporarily_extract_style_from_named_qgis_style(self, layer, style_name, fallback, feat=None):



    if not style_name:
        return _extract_qgis_layer_style(self, layer, feat=feat, fallback=fallback)
    if layer is None or not layer.isValid():
        raise RuntimeError('Cannot inspect the style of a removed QGIS layer')
    manager = layer.styleManager()
    if manager is None:
        raise RuntimeError('QGIS layer has no style manager')
    if str(style_name) not in {str(n) for n in manager.styles()}:
        raise ValueError(f'Unknown QGIS named style: {style_name}')
    previous = str(manager.currentStyle())
    if previous == str(style_name):
        return _extract_qgis_layer_style(self, layer, feat=feat, fallback=fallback)
    project = QgsProject.instance()
    was_dirty = bool(project.isDirty())
    manager_block = layer_block = None
    mode = None
    try:
        manager_block = manager.blockSignals(True)
        layer_block = layer.blockSignals(True)
        use_override = callable(getattr(manager, 'setOverrideStyle', None)) \
            and callable(getattr(manager, 'restoreOverrideStyle', None))
        if use_override:
            if not bool(manager.setOverrideStyle(str(style_name))):
                raise RuntimeError(f'Unable to inspect QGIS override style {style_name!r}')
            mode = 'override'
        else:
            if not bool(manager.setCurrentStyle(str(style_name))):
                raise RuntimeError(f'Unable to inspect QGIS named style {style_name!r}')
            mode = 'current'
        return _extract_qgis_layer_style(self, layer, feat=feat, fallback=fallback)
    finally:
        try:
            if mode == 'override':
                if not manager.restoreOverrideStyle():
                    qcv_log(f'Unable to restore temporary QGIS style for {layer.name()!r}', 'QGIS-STYLE', 'CRITICAL')
            elif mode == 'current':
                if not manager.setCurrentStyle(previous):
                    qcv_log(f'Unable to restore native style {previous!r} for {layer.name()!r}', 'QGIS-STYLE', 'CRITICAL')
        except Exception as exc:
            _qcv_suppress(exc, 'core/_utils_ops.py:restore_named_qgis_style')
        finally:
            if layer_block is not None:
                try:
                    layer.blockSignals(layer_block)
                except Exception as exc:
                    _qcv_suppress(exc, 'core/_utils_ops.py:restore_layer_signals')
            if manager_block is not None:
                try:
                    manager.blockSignals(manager_block)
                except Exception as exc:
                    _qcv_suppress(exc, 'core/_utils_ops.py:restore_style_signals')
            try:
                if project.isDirty() != was_dirty:
                    project.setDirty(was_dirty)
            except Exception as exc:
                _qcv_suppress(exc, 'core/_utils_ops.py:restore_style_dirty_flag')

def apply_qgis_theme_to_overlays(self, scope='pdv'):

    scope = str(scope or 'pdv').strip().lower()
    as_base = (scope == 'base')
    combo = getattr(self, 'cmb_qgis_theme', None)
    theme_name = ''
    if combo is not None:
        try:
            theme_name = str(combo.currentData() or combo.currentText() or '').strip()
        except Exception:
            theme_name = ''
    if not theme_name or theme_name.startswith('—'):
        if as_base:
            try:
                if hasattr(self, '_project_set_base_theme'):
                    self._project_set_base_theme('', [])
                fid = getattr(self, '_camera_current_fid', None)
                if fid is not None and hasattr(self, '_camera_restore_visual_state'):
                    self._camera_restore_visual_state(int(fid))
                else:
                    self.layer_styles = []
                    self._refresh_layer_list_labels(-1)
                _queue_overlay_style_refresh(self)
            except Exception as _qcv_exc:
                _qcv_suppress(_qcv_exc, 'core/_utils_ops.py:clear-base-theme')
        return


    previous_theme = str(getattr(self, '_qcv_applied_theme_name', '') or '').strip()
    if (previous_theme and previous_theme != theme_name
            and not bool(getattr(self, '_processing_runtime', False))):
        try:
            _overlay_store_theme_avr_styles(self, previous_theme, getattr(self, 'layer_styles', []) or [])
        except Exception as _qcv_exc:
            _qcv_suppress(_qcv_exc, 'core/_utils_ops.py:save-outgoing-theme-avr')

    try:
        self._settings.setValue('QCALVIEW/theme_name', theme_name)
    except Exception as _qcv_exc:
        _qcv_suppress(_qcv_exc, "core/_utils_ops.py:2217")

    camera_layer = None
    try:
        camera_layer = self.cmb_camera.currentLayer()
    except Exception:
        camera_layer = None

    layers, style_overrides = _ordered_theme_vector_layers(theme_name, camera_layer=camera_layer)
    try:
        max_layers = int(getattr(self, '_settings', None).value("QCALVIEW/limits/max_overlay_layers", 20))
        if max_layers > 0:
            layers = list(layers)[:max_layers]
    except Exception as _qcv_exc:
        _qcv_suppress(_qcv_exc, "core/_utils_ops.py:2231")
    new_styles = []
    for lyr in layers:
        try:
            sty = LayerStyle(layer=lyr)
            sty.qgis_theme_name = theme_name
            sty.qgis_theme_style_name = str(style_overrides.get(lyr.id(), '') or '')
            try:
                if sty.qgis_theme_style_name:
                    qsty = _temporarily_extract_style_from_named_qgis_style(self, lyr, sty.qgis_theme_style_name, sty)
                    sty.color = qsty['color']
                    sty.fill_color = qsty['fill_color']
                    sty.width = qsty['width']
                    sty.pen_style = qsty['pen_style']
                    sty.qgis_dash_pattern = list(qsty.get('dash_pattern', []) or [])
                    sty.opacity = _opacity_factor(qsty.get('opacity', getattr(sty, 'opacity', 1.0)), 1.0)
                    sty.fill_polygons = qsty['fill_polygons']
                    sty.qgis_fill_style = qsty.get('fill_style')
                else:
                    _sync_layer_style_from_qgis(self, sty, feat=None)
            except Exception:
                _sync_layer_style_from_qgis(self, sty, feat=None)
            _sync_layer_labels_from_qgis(self, sty)
            try:
                _global_fallback = _overlay_read_global_styles(self).get(str(lyr.id()))
                _overlay_apply_theme_avr_style(self, sty, theme_name, fallback_data=_global_fallback)
            except Exception as _qcv_exc:
                _qcv_suppress(_qcv_exc, 'core/_utils_ops.py:theme-avr-restore')
            new_styles.append(sty)
            _watch_overlay_layer(self, lyr)
        except Exception as _qcv_exc:
            _qcv_suppress(_qcv_exc, "core/_utils_ops.py:2256")
            continue


    theme_ids = set()
    for _sty in list(new_styles):
        try:
            _lid = str(_sty.layer.id())
            theme_ids.add(_lid)
            _overlay_store_global_style(self, _sty)
        except Exception as _qcv_exc:
            _qcv_suppress(_qcv_exc, "core/_utils_ops.py:theme-global-style")
    try:
        _theme_controlled_ids = set(_camera_theme_controlled_layer_ids(self))
    except Exception:
        _theme_controlled_ids = set()
    _explicit_global_ids = set(_overlay_read_forced_global_layer_ids(self))
    for _lid in _overlay_read_global_layer_ids(self):
        if _lid in theme_ids:
            continue


        if str(_lid) in _theme_controlled_ids and str(_lid) not in _explicit_global_ids:
            continue
        try:
            _lyr = QgsProject.instance().mapLayer(str(_lid))
            if not isinstance(_lyr, QgsVectorLayer):
                continue
            _sty = LayerStyle(layer=_lyr)
            _overlay_apply_global_style(self, _sty)
            _overlay_apply_theme_avr_style(self, _sty, theme_name, fallback_data=_overlay_read_global_styles(self).get(str(_lid)))
            new_styles.append(_sty)
            _watch_overlay_layer(self, _lyr)
        except Exception as _qcv_exc:
            _qcv_suppress(_qcv_exc, "core/_utils_ops.py:theme-global-merge")

    if as_base:
        try:
            if hasattr(self, '_project_set_base_theme'):
                self._project_set_base_theme(theme_name, [str(lyr.id()) for lyr in layers if lyr is not None])
        except Exception as _qcv_exc:
            _qcv_suppress(_qcv_exc, 'core/_utils_ops.py:base-theme-project-state')


        restored = False
        try:
            fid = getattr(self, '_camera_current_fid', None)
            if fid is not None and hasattr(self, '_camera_restore_visual_state'):
                restored = bool(self._camera_restore_visual_state(int(fid)))
        except Exception as _qcv_exc:
            _qcv_suppress(_qcv_exc, 'core/_utils_ops.py:base-theme-restore-current')
        if not restored:
            self.layer_styles = new_styles
            try:
                self._refresh_layer_list_labels(0 if self.layer_styles else -1)
            except Exception as _qcv_exc:
                _qcv_suppress(_qcv_exc, "core/_utils_ops.py:2825")


        if not bool(getattr(self, '_processing_runtime', False)):
            try:
                _overlay_autosave_current_visual_state(self)
            except Exception as _qcv_exc:
                _qcv_suppress(_qcv_exc, 'core/_utils_ops.py:r13-theme-state-sanitize')
    else:
        self.layer_styles = new_styles
        try:
            self._refresh_layer_list_labels(0 if self.layer_styles else -1)
        except Exception as _qcv_exc:
            _qcv_suppress(_qcv_exc, "core/_utils_ops.py:2262")
        _overlay_autosave_current_visual_state(self)

    try:
        getattr(self, '_overlay_cache', {}).clear()
        getattr(self, '_geom_cache', {}).clear()
    except Exception as _qcv_exc:
        _qcv_suppress(_qcv_exc, "core/_utils_ops.py:2267")
    try:
        if bool(getattr(self, 'cb_theme_apply_to_qgis', None) and self.cb_theme_apply_to_qgis.isChecked()):
            _apply_theme_to_qgis_canvas(self, theme_name)
    except Exception as _qcv_exc:
        _qcv_suppress(_qcv_exc, "core/_utils_ops.py:theme_apply_canvas")
    self._qcv_applied_theme_name = theme_name
    _queue_overlay_style_refresh(self)


def _queue_overlay_style_refresh(self, delay_ms=15):

    try:
        if hasattr(self, '_overlay_cache') and isinstance(self._overlay_cache, dict):
            self._overlay_cache.clear()
    except Exception as _qcv_exc:
        _qcv_suppress(_qcv_exc, "core/_utils_ops.py:2277")
    try:
        if hasattr(self, '_geom_cache') and isinstance(self._geom_cache, dict):
            self._geom_cache.clear()
    except Exception as _qcv_exc:
        _qcv_suppress(_qcv_exc, "core/_utils_ops.py:2282")

    try:
        timer = getattr(self, '_style_refresh_timer', None)
        if timer is None:
            timer = QTimer(self)
            timer.setSingleShot(True)
            timer.timeout.connect(self._request_live_preview)
            self._style_refresh_timer = timer
        else:
            timer.stop()
        timer.start(max(0, int(delay_ms)))
    except Exception:


        try:
            QTimer.singleShot(max(0, int(delay_ms)), self._request_live_preview)
        except Exception as _qcv_exc:
            _qcv_suppress(_qcv_exc, "core/_utils_ops.py:2300")

_THEME_AUTO_SYNC_ENTRY = 'theme_auto_sync'
_THEME_APPLY_TO_QGIS_ENTRY = 'theme_apply_to_qgis'

def _read_project_bool_entry(key: str, default=False) -> bool:
    try:
        raw, found = QgsProject.instance().readEntry('QCALVIEW', str(key), '')
        if not found:
            return bool(default)
        if isinstance(raw, bool):
            return bool(raw)
        return str(raw).strip().lower() in ('1', 'true', 'yes', 'on')
    except Exception:
        return bool(default)

def _write_project_bool_entry(key: str, value: bool) -> bool:
    try:

        return bool(QgsProject.instance().writeEntry(
            'QCALVIEW', str(key), 'true' if bool(value) else 'false'
        ))
    except Exception as _qcv_exc:
        _qcv_suppress(_qcv_exc, 'core/_utils_ops.py:write_project_bool_entry')
        return False

def _set_checked_silently(widget, checked: bool):
    if widget is None:
        return
    old_block = widget.blockSignals(True)
    try:
        widget.setChecked(bool(checked))
    finally:
        widget.blockSignals(old_block)

def _on_qgis_theme_auto_sync_toggled(self, checked: bool, persist=True):


    if bool(persist) and not bool(getattr(self, '_processing_runtime', False)):
        _write_project_bool_entry(_THEME_AUTO_SYNC_ENTRY, bool(checked))

    coll = _qgis_theme_collection()
    if coll is None:
        return
    if not hasattr(self, '_qgis_theme_sync_connected'):
        self._qgis_theme_sync_connected = False

    def _sync_if_current(*_args):
        try:


            if getattr(self, '_suspend_theme_auto_apply', False):
                return
            self.refresh_qgis_themes()
            if bool(getattr(self, 'cb_theme_auto_sync', None) and self.cb_theme_auto_sync.isChecked()):
                self.apply_qgis_theme_to_overlays(scope='base')
        except Exception as _qcv_exc:
            _qcv_suppress(_qcv_exc, "core/_utils_ops.py:theme_auto_sync_callback")

    if checked and not getattr(self, '_ui_initializing', False) and not getattr(self, '_suspend_theme_auto_apply', False):
        try:
            QTimer.singleShot(0, lambda: self.apply_qgis_theme_to_overlays(scope='base'))
        except Exception as _qcv_exc:
            _qcv_suppress(_qcv_exc, "core/_utils_ops.py:theme_auto_sync_apply")
    if checked and not self._qgis_theme_sync_connected:
        for sig_name in ('mapThemesChanged', 'mapThemeChanged'):
            try:
                getattr(coll, sig_name).connect(_sync_if_current)
            except Exception as _qcv_exc:
                _qcv_suppress(_qcv_exc, "core/_utils_ops.py:theme_auto_sync_connect")
        self._qgis_theme_sync_connected = True

def _on_qgis_theme_apply_to_qgis_toggled(self, checked: bool):
    if bool(getattr(self, '_processing_runtime', False)):
        return
    _write_project_bool_entry(_THEME_APPLY_TO_QGIS_ENTRY, bool(checked))

def _restore_qgis_theme_settings(self):

    auto = _read_project_bool_entry(_THEME_AUTO_SYNC_ENTRY, False)
    apply_canvas = _read_project_bool_entry(_THEME_APPLY_TO_QGIS_ENTRY, False)
    try:
        project_theme = self._project_base_theme_name() if hasattr(self, '_project_base_theme_name') else ''
        theme_name = str(project_theme or self._settings.value('QCALVIEW/theme_name', '') or '')
    except Exception:
        theme_name = ''


    try:
        _set_checked_silently(getattr(self, 'cb_theme_auto_sync', None), auto)
    except Exception as _qcv_exc:
        _qcv_suppress(_qcv_exc, "core/_utils_ops.py:restore_theme_auto_sync")
    try:
        _set_checked_silently(getattr(self, 'cb_theme_apply_to_qgis', None), apply_canvas)
    except Exception as _qcv_exc:
        _qcv_suppress(_qcv_exc, "core/_utils_ops.py:restore_theme_apply_canvas")
    try:
        if theme_name and getattr(self, 'cmb_qgis_theme', None) is not None:
            idx = self.cmb_qgis_theme.findData(theme_name)
            if idx >= 0:
                self.cmb_qgis_theme.setCurrentIndex(idx)
                if auto and not getattr(self, '_ui_initializing', False) and not getattr(self, '_suspend_theme_auto_apply', False):
                    QTimer.singleShot(0, lambda: self.apply_qgis_theme_to_overlays(scope='base'))
    except Exception as _qcv_exc:
        _qcv_suppress(_qcv_exc, "core/_utils_ops.py:restore_theme_settings")

def _prune_missing_overlay_layers(self):
    changed = False
    kept = []
    for sty in list(getattr(self, 'layer_styles', []) or []):
        lyr = getattr(sty, 'layer', None)
        try:
            lid = lyr.id() if lyr is not None else None
        except Exception:
            lid = None
        proj_layer = QgsProject.instance().mapLayer(lid) if lid else None
        if proj_layer is None:
            changed = True
            continue
        if proj_layer is not lyr:
            sty.layer = proj_layer
            changed = True
        kept.append(sty)
    if changed:
        self.layer_styles = kept
        _refresh_layer_list_labels(self)
    return changed

def _on_project_layers_removed(self, *args):
    changed = _prune_missing_overlay_layers(self)
    if changed:
        try:
            getattr(self, '_overlay_cache', {}).clear()
        except Exception as _qcv_exc:
            _qcv_suppress(_qcv_exc, "core/_utils_ops.py:2389")
        try:
            self._request_live_preview()
        except Exception as _qcv_exc:
            _qcv_suppress(_qcv_exc, "core/_utils_ops.py:2393")

def _overlay_layer_preflight(self, layer):
    try:
        count = int(layer.featureCount())
    except Exception:
        count = -1
    try:
        gtype = QgsWkbTypes.geometryType(layer.wkbType())
    except Exception:
        gtype = QC.QgsWkbTypes_GeometryType_UnknownGeometry

    warn_limit = 20000
    block_limit = 80000
    if gtype == QC.QgsWkbTypes_GeometryType_PolygonGeometry:
        warn_limit = 15000
        block_limit = 60000
    elif gtype == QC.QgsWkbTypes_GeometryType_LineGeometry:
        warn_limit = 25000
        block_limit = 90000
    try:
        user_block = int(getattr(self, '_settings', None).value("QCALVIEW/limits/max_features_per_layer", block_limit))
        if user_block > 0:
            block_limit = user_block
            warn_limit = max(1, int(block_limit * 0.6))
    except Exception as _qcv_exc:
        _qcv_suppress(_qcv_exc, "core/_utils_ops.py:2422")

    level = 'ok'
    if count >= 0 and count >= warn_limit:
        level = 'warn'
    if count >= 0 and count >= block_limit:
        level = 'block'
    return {
        'count': count,
        'geom_type': gtype,
        'warn_limit': warn_limit,
        'block_limit': block_limit,
        'level': level,
    }

def _cache_keys_for_layer(layer_id):
    return [layer_id]

def _invalidate_overlay_layer_cache(self, layer_id):
    try:
        self._layer_cache_versions[layer_id] = int(self._layer_cache_versions.get(layer_id, 0)) + 1
    except Exception as _qcv_exc:
        _qcv_suppress(_qcv_exc, "core/_utils_ops.py:2446")
    try:
        to_drop = [k for k in getattr(self, '_geom_cache', {}).keys() if isinstance(k, tuple) and k and k[0] == layer_id]
        for k in to_drop:
            self._geom_cache.pop(k, None)
    except Exception as _qcv_exc:
        _qcv_suppress(_qcv_exc, "core/_utils_ops.py:2452")
    try:
        getattr(self, '_overlay_cache', {}).clear()
    except Exception as _qcv_exc:
        _qcv_suppress(_qcv_exc, "core/_utils_ops.py:2456")

def _watch_overlay_layer(self, layer):
    if not isinstance(layer, QgsVectorLayer):
        return
    hooks = getattr(self, '_overlay_layer_hooks', None)
    if hooks is None:
        self._overlay_layer_hooks = {}
        hooks = self._overlay_layer_hooks
    if layer.id() in hooks:
        return

    callbacks = []

    def _mk_cb():

        def _on_overlay_changed(*a, _lid=layer.id(), **k):
            _invalidate_overlay_layer_cache(self, _lid)
            try:
                mv = getattr(self, '_multiview', None)
                if mv is not None and mv.has_viewers():


                    if mv.internal:
                        return
                    mv.notify_scene_changed(reason='overlay-layer')


                    timer = getattr(self, '_camera_live_refresh_timer', None)
                    if timer is not None:
                        timer.start(140)
                    else:
                        QTimer.singleShot(140, lambda: getattr(self, '_camera_refresh_current_view', lambda **_: None)(force=False))
                    return
            except Exception as _qcv_exc:
                _qcv_suppress(_qcv_exc, 'core/_utils_ops.py:multiview-overlay-change')
            if not bool(getattr(self, '_camera_live_enabled', False)):
                return
            try:
                timer = getattr(self, '_camera_live_refresh_timer', None)
                if timer is not None:
                    timer.start(250)
                else:
                    QTimer.singleShot(250, lambda: getattr(self, '_camera_refresh_current_view', lambda **_: None)(force=False))
            except Exception as _qcv_exc:
                _qcv_suppress(_qcv_exc, "core/_utils_ops.py:2488")
        return _on_overlay_changed

    for sig_name in ('geometryChanged', 'featureAdded', 'featuresDeleted', 'attributeValueChanged', 'committedGeometriesChanges', 'committedFeaturesAdded', 'committedFeaturesRemoved', 'dataChanged', 'rendererChanged'):
        sig = getattr(layer, sig_name, None)
        if sig is None:
            continue
        cb = _mk_cb()
        try:
            sig.connect(cb)
            callbacks.append((sig, cb))
        except Exception as _qcv_exc:
            _qcv_suppress(_qcv_exc, "core/_utils_ops.py:2500")
    hooks[layer.id()] = callbacks


def _heavy_layer_message(name, count, level):
    if count < 0:
        return (
            f"Layer '{name}' may be heavy for interactive rendering in QCALVIEW.\n\n"
            "Auto depth will limit the rendering range where possible. "
            "If performance drops, filter the layer or reduce its extent."
        )
    if level == 'block':
        return (
            f"Layer '{name}' contains approximately {count:,} features.\n\n"
            "QCALVIEW may become very slow or freeze the machine during interactive preview.\n"
            "Reduce the extent, apply a filter, or simplify the layer before adding it."
        ).replace(',', ' ')
    return (
        f"Layer '{name}' contains approximately {count:,} features.\n\n"
        "It will be added, but the preview may be limited automatically "
        "(profondeur auto, coupure des labels, simplification)."
    ).replace(',', ' ')


def _add_overlay_layer_object(self, lyr, apply_all_pdvs=False):

    if not lyr:
        return False

    try:
        for existing in getattr(self, 'layer_styles', []):
            if getattr(existing, 'layer', None) is lyr or (getattr(getattr(existing, 'layer', None), 'id', lambda: None)() == lyr.id()):
                if bool(apply_all_pdvs):
                    _overlay_set_layer_global(self, existing, True)
                _overlay_store_global_style(self, existing)
                _overlay_autosave_current_visual_state(self)
                try:
                    if bool(getattr(self, 'cb_theme_apply_to_qgis', None) and self.cb_theme_apply_to_qgis.isChecked()):
                        _ensure_qgis_layer_visible(self, lyr)
                except Exception as _qcv_exc:
                    _qcv_suppress(_qcv_exc, "core/_utils_ops.py:3115")
                self._refresh_layer_list_labels()
                try:
                    self._request_live_preview()
                except Exception as _qcv_exc:
                    _qcv_suppress(_qcv_exc, "core/_utils_ops.py:3120")
                return True
    except Exception as _qcv_exc:
        _qcv_suppress(_qcv_exc, "core/_utils_ops.py:existing-overlay")

    try:
        max_layers = int(getattr(self, '_settings', None).value("QCALVIEW/limits/max_overlay_layers", 20))
        if max_layers > 0 and len(getattr(self, 'layer_styles', []) or []) >= max_layers:
            try:
                QMessageBox.warning(self, tr('QCALVIEW — limit reached'), tr(f"Maximum number of projected layers reached ({max_layers}). Adjust this limit in Settings > Rendering limits."))
            except Exception as _qcv_exc:
                _qcv_suppress(_qcv_exc, "core/_utils_ops.py:max-overlay")
            return False
    except Exception as _qcv_exc:
        _qcv_suppress(_qcv_exc, "core/_utils_ops.py:max-overlay-read")

    preflight = _overlay_layer_preflight(self, lyr)
    level = preflight.get('level', 'ok')
    if level == 'block' and bool(getattr(self, 'cb_block_heavy_layers', None) and self.cb_block_heavy_layers.isChecked()):
        try:
            QMessageBox.warning(self, tr('QCALVIEW — layer too heavy'), tr(_heavy_layer_message(lyr.name(), preflight.get('count', -1), level)))
        except Exception as _qcv_exc:
            _qcv_suppress(_qcv_exc, "core/_utils_ops.py:heavy-block")
        try:
            self.lbl_render_budget.setText(tr('Add blocked: layer is too heavy for interactive preview'))
        except Exception as _qcv_exc:
            _qcv_suppress(_qcv_exc, "core/_utils_ops.py:heavy-label")
        return False
    elif level == 'warn':
        try:
            QMessageBox.information(self, tr('QCALVIEW — large layer'), tr(_heavy_layer_message(lyr.name(), preflight.get('count', -1), level)))
        except Exception as _qcv_exc:
            _qcv_suppress(_qcv_exc, "core/_utils_ops.py:heavy-warn")

    sty = LayerStyle(layer=lyr)
    _sync_layer_style_from_qgis(self, sty, feat=None)
    _sync_layer_labels_from_qgis(self, sty)

    _overlay_apply_global_style(self, sty)
    self.layer_styles.append(sty)
    _watch_overlay_layer(self, lyr)
    _overlay_store_global_style(self, sty)
    if bool(apply_all_pdvs):
        _overlay_set_layer_global(self, sty, True)
    try:
        if bool(getattr(self, 'cb_theme_apply_to_qgis', None) and self.cb_theme_apply_to_qgis.isChecked()):
            _ensure_qgis_layer_visible(self, lyr)
    except Exception as _qcv_exc:
        _qcv_suppress(_qcv_exc, "core/_utils_ops.py:add-overlay-show-qgis")
    self._refresh_layer_list_labels(len(self.layer_styles)-1)
    try:
        _invalidate_overlay_layer_cache(self, lyr.id())
    except Exception as _qcv_exc:
        _qcv_suppress(_qcv_exc, "core/_utils_ops.py:add-overlay-cache")


    _overlay_autosave_current_visual_state(self)
    self._request_live_preview()
    return True


def add_layer(self):

    lyr = self.cmb_src.currentLayer()
    apply_all = bool(getattr(self, 'cb_add_layer_all_pdvs', None) and self.cb_add_layer_all_pdvs.isChecked())
    return _add_overlay_layer_object(self, lyr, apply_all_pdvs=apply_all)


def add_layer_object(self, lyr, apply_all_pdvs=False):

    return _add_overlay_layer_object(self, lyr, apply_all_pdvs=bool(apply_all_pdvs))


def _on_layer_table_double_clicked(self, row, column=0):

    try:
        row = int(row)
    except Exception:
        return
    if row < 0 or row >= len(getattr(self, 'layer_styles', []) or []):
        return
    try:
        self.list_layers.setCurrentCell(row, max(0, int(column)))
        self.list_layers.selectRow(row)
    except Exception as _qcv_exc:
        _qcv_suppress(_qcv_exc, "core/_utils_ops.py:table-double-click")
    self.edit_style()


def remove_layer(self):
    row = self.list_layers.currentRow()
    if 0 <= row < len(self.layer_styles):
        sty = self.layer_styles[row]
        lyr = getattr(sty, 'layer', None)
        lid = ''
        try:
            lid = str(lyr.id()) if lyr is not None else ''
        except Exception:
            lid = ''
        if lid and _overlay_is_layer_global(self, lid):


            _overlay_remove_layer_globally(self, lid)
        self.layer_styles.pop(row)
        self._refresh_layer_list_labels(min(row, len(self.layer_styles)-1))
        _overlay_autosave_current_visual_state(self)
        self._request_live_preview()

def current_style(self):
    row = self.list_layers.currentRow()
    if row < 0 or row >= len(self.layer_styles): return None, -1
    return self.layer_styles[row], row

def move_up(self):
    sty, idx = self.current_style()
    if sty and idx > 0:
        self.layer_styles.insert(idx-1, self.layer_styles.pop(idx))
        self._refresh_layer_list_labels(idx-1)
        _overlay_autosave_current_visual_state(self)
        self._request_live_preview()

def move_down(self):
    sty, idx = self.current_style()
    if sty and idx < len(self.layer_styles)-1:
        self.layer_styles.insert(idx+1, self.layer_styles.pop(idx))
        self._refresh_layer_list_labels(idx+1)
        _overlay_autosave_current_visual_state(self)
        self._request_live_preview()

def _finite_uv(self, uv):
    if not uv:
        return None
    try:
        u, v = float(uv[0]), float(uv[1])
        if not (math.isfinite(u) and math.isfinite(v)):
            return None

        try:
            proj_txt = str(self.cmb_proj.currentText()).strip().upper()
            is360 = bool(self._is360_mode()) if hasattr(self, '_is360_mode') else (bool(self.cb_360.isChecked()) and proj_txt in ("EQUIRECT", "EQUIRECTANGULAR", "CYLINDRICAL"))
        except Exception:
            is360 = False

        if is360:
            try:
                W = int(getattr(self, "_overlay_w", self.spin_w.value()))
                H = int(getattr(self, "_overlay_h", self.spin_h.value()))
                if W > 0:
                    u = u % W
                v = min(float(H), max(0.0, v))
            except Exception as _qcv_exc:
                _qcv_suppress(_qcv_exc, "core/_utils_ops.py:2665")

        return (u, v)
    except Exception:
        return None

def _safe_line(self, painter, uv1, uv2):
    if uv1 is None or uv2 is None:
        return False
    try:
        def _coords(uv):
            if hasattr(uv, "x") and callable(getattr(uv, "x", None)):
                return float(uv.x()), float(uv.y())
            return float(uv[0]), float(uv[1])

        dev = painter.device() if hasattr(painter, "device") else None
        W = int(dev.width())  if (dev is not None and hasattr(dev, "width"))  else int(getattr(self, "_last_overlay_w", 0) or 0)
        H = int(dev.height()) if (dev is not None and hasattr(dev, "height")) else int(getattr(self, "_last_overlay_h", 0) or 0)

        u1, v1 = _coords(uv1)
        u2, v2 = _coords(uv2)
        def _clip_y(u, v):
            if H > 0:
                if v < 0.0:   v = 0.0
                elif v > H:   v = float(H)
            return u, v

        u1, v1 = _clip_y(u1, v1)
        u2, v2 = _clip_y(u2, v2)

        if W <= 0:
            painter.drawLine(int(u1), int(v1), int(u2), int(v2))
            return True

        try:
            proj_txt = str(self.cmb_proj.currentText()).strip().upper() if hasattr(self, 'cmb_proj') else ''
            wrap360 = bool(self._is360_mode()) if hasattr(self, '_is360_mode') else (bool(getattr(self, 'cb_360', None) and self.cb_360.isChecked()) and proj_txt in ('EQUIRECT', 'EQUIRECTANGULAR', 'CYLINDRICAL'))
        except Exception:
            wrap360 = False

        du = abs(u2 - u1)
        if wrap360 and du > (W * 0.5):
            if u2 > u1:
                segs = [(u1, v1, u2 - W, v2), (u1 + W, v1, u2, v2)]
            else:
                segs = [(u1, v1, u2 + W, v2), (u1 - W, v1, u2, v2)]
            for x1, y1, x2, y2 in segs:
                painter.drawLine(int(x1), int(y1), int(x2), int(y2))
        else:
            painter.drawLine(int(u1), int(v1), int(u2), int(v2))
        return True
    except Exception:
        return False

def _azimuth_deg(self, dx, dy):
    ang = math.degrees(math.atan2(dx, dy))
    if ang < 0: ang += 360.0
    return ang

def _elev_deg(self, dz, horiz):
    return math.degrees(math.atan2(dz, max(horiz, 1e-9)))

def _make_z_sampler(self, dem_layer, cam_crs, *, interpolate=False):



    if not isinstance(dem_layer, QgsRasterLayer) or not dem_layer.isValid():
        return None, None
    dem_crs = dem_layer.crs()
    tr = None if dem_crs == cam_crs else QgsCoordinateTransform(
        cam_crs, dem_crs, QgsProject.instance()
    )
    try:
        from qgis.PyQt import sip
    except ImportError:
        sip = None
    source_layer = dem_layer
    from qgis.core import Qgis
    owned_provider = None
    # QGIS 4: keep raster provider access tied to the live layer on its owning thread.
    # Avoid an independently owned SIP clone in this compatibility path.
    if int(Qgis.QGIS_VERSION_INT) < 40000:
        try:
            provider = source_layer.dataProvider()
            if provider is not None and callable(getattr(provider, 'clone', None)):
                owned_provider = provider.clone()
        except (RuntimeError, AttributeError, TypeError) as exc:
            _qcv_suppress(exc, 'core/_utils_ops.py:dem_provider_clone')

    cache = {}
    status = {'invalid_samples': 0, 'owned_provider': owned_provider is not None}
    _CACHE_MAX = 65536

    def _provider_for_sample():
        try:
            if sip is not None and sip.isdeleted(source_layer):
                return None
            if not source_layer.isValid():
                return None
            if owned_provider is not None:
                live = owned_provider
            else:
                from qgis.PyQt.QtCore import QThread
                if QThread.currentThread() != source_layer.thread():
                    raise RuntimeError('Raster sampling must run on the layer owning thread')
                live = source_layer.dataProvider()
            if live is None or (sip is not None and sip.isdeleted(live)):
                return None
            return live
        except (RuntimeError, AttributeError, TypeError):
            return None

    def _invalid(reason):
        status['invalid_samples'] += 1
        if status['invalid_samples'] == 1:
            qcv_log('DEM provider unavailable or NoData encountered (ground altitude uses 0 m fallback); '
                    + str(reason), 'TERRAIN', 'WARNING')
        return 0.0, False

    def _provider_elevation(live, point):
        result = live.sample(point, 1)
        if not isinstance(result, (tuple, list)) or len(result) < 2 or not result[1]:
            return float('nan')
        return float(result[0])

    nx, ny = source_layer.width(), source_layer.height()
    extent = source_layer.extent()
    cell_w = extent.width() / nx if nx > 0 else 0.
    cell_h = extent.height() / ny if ny > 0 else 0.
    use_grid = interpolate and cell_w > 0. and cell_h > 0.

    @lru_cache(maxsize=_CACHE_MAX)
    def _node_elevation(col, row):
        live = _provider_for_sample()
        if live is None:
            return float('nan')
        return _provider_elevation(live, QgsPointXY(
            extent.xMinimum() + (col + .5) * cell_w,
            extent.yMaximum() - (row + .5) * cell_h))

    def _interpolated_elevation(point):
        col = (point.x() - extent.xMinimum()) / cell_w
        row = (extent.yMaximum() - point.y()) / cell_h
        if not (0. <= col < nx and 0. <= row < ny):
            return float('nan')
        nearest = _node_elevation(int(col), int(row))
        if not math.isfinite(nearest):
            return float('nan')
        u = min(max(0., col - .5), nx - 1)
        v = min(max(0., row - .5), ny - 1)
        x, y = int(u), int(v)
        x1, y1 = min(x + 1, nx - 1), min(y + 1, ny - 1)
        fx, fy = u - x, v - y
        area = ((x, y, (1 - fx) * (1 - fy)), (x1, y, fx * (1 - fy)),
                (x, y1, (1 - fx) * fy), (x1, y1, fx * fy))
        elevation = 0.
        for column, row, weight in area:
            if weight:
                value = _node_elevation(column, row)
                if not math.isfinite(value):
                    return nearest
                elevation += weight * value
        return elevation

    def _sample_xy_cam_uncached_with_validity(x, y):
        try:
            x, y = float(x), float(y)
            if not (math.isfinite(x) and math.isfinite(y)):
                return _invalid('non-finite point coordinates')
            live = _provider_for_sample()
            if live is None:
                return _invalid('raster provider unavailable')
            p_cam = QgsPointXY(x, y)
            p_dem = p_cam if tr is None else tr.transform(p_cam)
            z = _interpolated_elevation(p_dem) if use_grid else _provider_elevation(live, p_dem)
            if not math.isfinite(z):
                return _invalid('provider returned NoData or non-finite elevation')
            return z, True
        except (RuntimeError, ValueError, TypeError, OverflowError) as exc:
            return _invalid(f'{type(exc).__name__}: {exc}')

    def _sample_xy_cam_uncached(x, y):
        return _sample_xy_cam_uncached_with_validity(x, y)[0]

    def _sample_xy_cam(x, y):
        x = float(x); y = float(y)
        if not (math.isfinite(x) and math.isfinite(y)):
            return _invalid('non-finite point coordinates')[0]
        key = (round(x, 1), round(y, 1))
        if key in cache:
            return cache[key]
        z, valid = _sample_xy_cam_uncached_with_validity(x, y)
        if len(cache) >= _CACHE_MAX:
            cache.clear()

        if valid:
            cache[key] = z
        return z

    def sample_z_single(pt_xy_cam):
        try:
            return _sample_xy_cam(pt_xy_cam.x(), pt_xy_cam.y())
        except (AttributeError, TypeError):
            try:
                return _sample_xy_cam(pt_xy_cam[0], pt_xy_cam[1])
            except (IndexError, ValueError, TypeError, RuntimeError) as exc:
                return _invalid(f'point coordinate: {exc}')[0]

    def _coerce_points_array(points_xy_cam):
        try:
            if isinstance(points_xy_cam, np.ndarray):
                pts = np.asarray(points_xy_cam, dtype=np.float64)
                if pts.ndim == 1:
                    pts = pts.reshape(1, -1)
            else:
                vals = []
                for pt in points_xy_cam:
                    try:
                        vals.append((float(pt.x()), float(pt.y())))
                    except (AttributeError, TypeError):
                        vals.append((float(pt[0]), float(pt[1])))
                pts = np.asarray(vals, dtype=np.float64)
        except (ValueError, TypeError, IndexError):
            return np.empty((0, 2), dtype=np.float64)
        if pts.size == 0 or pts.ndim != 2 or pts.shape[1] < 2:
            return np.empty((0, 2), dtype=np.float64)
        return pts

    def sample_z_batch(points_xy_cam):
        pts = _coerce_points_array(points_xy_cam)
        if pts.size == 0:
            return np.empty((0,), dtype=np.float64)
        out = np.empty(int(pts.shape[0]), dtype=np.float64)
        for i in range(int(pts.shape[0])):
            out[i] = _sample_xy_cam(pts[i, 0], pts[i, 1])
        return out

    def sample_z_batch_uncached(points_xy_cam):
        pts = _coerce_points_array(points_xy_cam)
        if pts.size == 0:
            return np.empty((0,), dtype=np.float64)
        out = np.empty(int(pts.shape[0]), dtype=np.float64)
        for i in range(int(pts.shape[0])):
            out[i] = _sample_xy_cam_uncached(pts[i, 0], pts[i, 1])
        return out

    def sample_z_terrain(points_xy_cam):
        pts = _coerce_points_array(points_xy_cam)
        out = np.full(len(pts), np.nan, dtype=np.float64)
        for i, (x, y) in enumerate(pts[:, :2]):
            z, valid = _sample_xy_cam_uncached_with_validity(x, y)
            if valid:
                out[i] = z
        return out

    def sample_z_checked(pt):
        try:
            return _sample_xy_cam_uncached_with_validity(float(pt.x()), float(pt.y()))
        except (AttributeError, TypeError):
            return _sample_xy_cam_uncached_with_validity(float(pt[0]), float(pt[1]))

    sample_z_single.sample_checked = sample_z_checked
    sample_z_single.batch = sample_z_batch
    sample_z_single.batch_uncached = sample_z_batch_uncached
    sample_z_single.batch_terrain = sample_z_terrain
    sample_z_single.xy = _sample_xy_cam
    sample_z_single.xy_uncached = _sample_xy_cam_uncached
    sample_z_single.clear_cache = cache.clear
    sample_z_single.status = status
    sample_z_single._qcv_unified_ground_sampler = True
    return sample_z_single, tr

def _style_item_text(sty):
    try:
        name = sty.layer.name() if getattr(sty, 'layer', None) else '(layer)'
    except Exception:
        name = '(layer)'
    tags = []
    if getattr(sty, 'enable_25d', True):
        tags.append('2,5D')
    if getattr(sty, 'show_labels', False):
        tags.append('labels QGIS' if getattr(sty, 'use_qgis_labels', True) else 'labels')
    if getattr(sty, 'use_qgis_style', True):
        tags.append('style QGIS')
    if bool(getattr(sty, 'schematic_enabled', False)) and str(getattr(sty, 'schematic_symbol_id', '') or ''):
        tags.append('AVR:' + str(getattr(sty, 'schematic_symbol_id', '')))
    if bool(getattr(sty, '_budget_warning', False)):
        tags.append('limited budget')
    return f"{name} — {', '.join(tags)}" if tags else name


def _watch_qgis_3d_settings(self):

    hooks = getattr(self, '_qcv_3d_watchers', None)
    if hooks is None:
        hooks = set()
        self._qcv_3d_watchers = hooks
    import weakref
    owner = weakref.ref(self)
    for style in tuple(getattr(self,'layer_styles',()) or ()):
        lyr = getattr(style,'layer',None)
        if lyr is None:
            continue
        try:
            lid = str(lyr.id())
        except (AttributeError, RuntimeError):
            continue
        if lid in hooks:
            continue
        def _changed(*_unused, _lid=lid):
            panel = owner()
            if panel is None:
                return
            for name in ('_feature_style_cache','_geom_cache','_render_cache','_overlay_cache'):
                cache = getattr(panel,name,None)
                if isinstance(cache,dict):
                    cache.clear()
            if isinstance(getattr(panel,'_layer_cache_versions',None),dict):
                panel._layer_cache_versions[_lid] = panel._layer_cache_versions.get(_lid,0) + 1
            try:

                panel._request_live_preview()
            except (AttributeError, RuntimeError):
                pass
            if not bool(getattr(panel, '_qcv_3d_list_refresh_pending', False)):
                panel._qcv_3d_list_refresh_pending = True
                def _refresh():
                    target=owner()
                    if target is None:
                        return
                    target._qcv_3d_list_refresh_pending = False
                    try:
                        target._refresh_layer_list_labels()
                    except (AttributeError, RuntimeError):
                        pass
                QTimer.singleShot(90,_refresh)
        any_connected=False
        ep = None
        try:
            ep=lyr.elevationProperties()
        except (AttributeError, RuntimeError):
            pass
        for target,signal in ((ep,'changed'),(lyr,'renderer3DChanged'),
                              (lyr,'styleChanged'),(lyr,'willBeDeleted')):
            try:
                s=getattr(target,signal)
                s.connect(_changed)
                any_connected=True
            except (AttributeError, TypeError, RuntimeError):
                pass
        if any_connected:
            hooks.add(lid)


def _update_height_field_warning(self, *_args):
    """Non-modal warning for every visible layer with a missing height field."""
    widget = getattr(self, 'lbl_height_field_warning', None)
    if widget is None:
        return
    try:
        configured_global = str(self.txt_hfield.text() or '').strip()
        missing = []
        for style in (getattr(self, 'layer_styles', None) or []):
            if not getattr(style, 'visible', True) or not getattr(style, 'enable_25d', True):
                continue
            layer = getattr(style, 'layer', None)
            if layer is None:
                continue
            issue = height_field_issue(style, configured_global, layer)
            if issue is not None:
                missing.append((layer.name(), issue[1], not str(getattr(style, 'height_field_override', '') or '').strip()))
        if not missing:
            widget.setVisible(False)
            widget.setText('')
            widget.setToolTip('')
            self.txt_hfield.setStyleSheet('')
            self.txt_hfield.setToolTip(tr('Empty: constant height. Configured fields are checked separately for every layer.'))
            return
        widget.setText(tr('Height attribute not found: default heights will be used for %1 layer(s).').replace('%1', str(len(missing))))
        widget.setToolTip('\n'.join(f"{name}: {field}" for name, field, _shared in missing))
        widget.setVisible(True)
        # Only highlight the shared field control if it is the invalid source.
        shared_invalid = any(shared and field == configured_global
                             for _name, field, shared in missing)
        self.txt_hfield.setStyleSheet('border: 1px solid #c77d14;' if shared_invalid else '')
        self.txt_hfield.setToolTip(widget.toolTip())
    except (AttributeError, RuntimeError, TypeError, ValueError) as exc:
        qcv_log(f'Field validation could not refresh: {exc}', '2.5D/HEIGHT', 'WARNING')


def _refresh_layer_list_labels(self, current_row=None):
    try:
        _watch_qgis_3d_settings(self)
    except (AttributeError, RuntimeError):
        pass
    try:
        if current_row is None:
            current_row = self.list_layers.currentRow()


        if hasattr(self.list_layers, 'setRowCount') and hasattr(self.list_layers, 'setItem'):
            rows = getattr(self, 'layer_styles', [])
            try:
                self.list_layers.blockSignals(True)
            except Exception as _qcv_exc:
                _qcv_suppress(_qcv_exc, "core/_utils_ops.py:2871")
            self.list_layers.setRowCount(0)
            for i, sty in enumerate(rows):
                try:
                    if not hasattr(sty, 'visible'):
                        sty.visible = True
                except Exception as _qcv_exc:
                    _qcv_suppress(_qcv_exc, "core/_utils_ops.py:2878")
                self.list_layers.insertRow(i)
                lyr = getattr(sty, 'layer', None)
                try:
                    name = lyr.name() if lyr else '(layer)'
                except (AttributeError, RuntimeError):
                    name = '(layer)'
                visible = QTableWidgetItem(tr(''))
                visible.setTextAlignment(QC.Qt_AlignmentFlag_AlignCenter)
                visible.setFlags((visible.flags() | QC.Qt_ItemFlag_ItemIsUserCheckable | QC.Qt_ItemFlag_ItemIsEnabled | QC.Qt_ItemFlag_ItemIsSelectable) & ~QC.Qt_ItemFlag_ItemIsEditable)
                visible.setCheckState(QC.Qt_CheckState_Checked if bool(getattr(sty, 'visible', True)) else QC.Qt_CheckState_Unchecked)
                visible.setToolTip(tr('Temporarily show/hide this layer in QCALVIEW without changing the QGIS theme'))
                self.list_layers.setItem(i, 0, visible)
                _name_item = QTableWidgetItem(tr(str(name)))
                _scope_global = False
                try:
                    _scope_global = _overlay_is_layer_global(self, getattr(sty, 'layer', None))
                    _name_item.setToolTip(tr(
                        'Presence: all viewpoints' if _scope_global
                        else 'Presence: current viewpoint'
                    ))
                except Exception:
                    _scope_global = False
                _height_issue = height_field_issue(sty, self.txt_hfield.text().strip(), lyr)
                if _height_issue is not None:
                    _name_item.setToolTip(tr('Height field "%1" not found: default height will be used.').replace('%1', _height_issue[1]))
                    _name_item.setForeground(QBrush(QColor(172, 88, 8)))
                self.list_layers.setItem(i, 1, _name_item)

                _native_3d_spec = None
                if str(getattr(sty,'geometry_source','custom')) == 'qgis':
                    try:
                        from ._qgis3d_bridge import read_layer_spec
                        _native_3d_spec = read_layer_spec(sty.layer)
                    except (ValueError, AttributeError, RuntimeError, TypeError):
                        pass
                h = (_native_3d_spec['extrusion_height'] if _native_3d_spec is not None
                     else getattr(sty, 'default_height_override', None))
                if h is None:
                    try:
                        h = float(getattr(self, 'd_hdefault', None).value())
                    except Exception:
                        h = 0.0
                _height_item = QTableWidgetItem(tr(f"{float(h):.2f} m"))
                if _height_issue is not None:
                    _height_item.setToolTip(tr('Height field "%1" not found: default height will be used.').replace('%1', _height_issue[1]))
                    _height_item.setForeground(QBrush(QColor(172, 88, 8)))
                else:
                    _used_height_field = configured_height_field(sty, self.txt_hfield.text().strip())
                    if _used_height_field:
                        _height_item.setToolTip(tr('Attribute "%1" takes priority; %2 m is the fallback height.').replace('%1', _used_height_field).replace('%2', f'{float(h):.2f}'))
                        _height_item.setText(tr(f"{float(h):.2f} m*"))
                self.list_layers.setItem(i, 2, _height_item)

                mode = []
                if _scope_global:
                    mode.append(tr('All viewpoints'))
                if getattr(sty, 'fill_polygons', True):
                    mode.append('Fill')
                if getattr(sty, 'enable_25d', True):
                    mode.append('2,5D')
                if _native_3d_spec is not None:
                    mode.append('3D QGIS: '+str(_native_3d_spec['altitude_mode']))
                    mode.append('Extr:'+str(_native_3d_spec['extrusion_mode']))
                else:
                    if getattr(sty,'geometry_source','custom') == 'qgis':
                        mode.append('3D QGIS: indisponible')
                    if getattr(sty, 'altitude_mode', 'terrain') != 'terrain':
                        mode.append('Z:' + str(getattr(sty, 'altitude_mode', 'terrain')))
                    if getattr(sty, 'extrusion_mode', 'up') != 'up':
                        mode.append('Extr:' + str(getattr(sty, 'extrusion_mode', 'up')))
                if getattr(sty, 'show_labels', False):
                    mode.append('Labels')
                if bool(getattr(sty, 'schematic_enabled', False)) and str(getattr(sty, 'schematic_symbol_id', '') or ''):
                    mode.append('AVR:' + str(getattr(sty, 'schematic_symbol_id', '')))
                self.list_layers.setItem(i, 3, QTableWidgetItem(tr(' + '.join(mode) if mode else 'Edges')))

                op = getattr(sty, 'opacity', 1.0)
                try:
                    op_pct = int(round(float(op) * 100.0))
                except Exception:
                    op_pct = 100
                self.list_layers.setItem(i, 4, QTableWidgetItem(tr(f"{op_pct:d} %")))

                qstyle = 'QGIS' if getattr(sty, 'use_qgis_style', True) else 'Manuel'
                try:
                    sw = QWidget()
                    hb = QHBoxLayout(sw)
                    hb.setContentsMargins(2, 1, 2, 1)
                    hb.setSpacing(4)
                    def _rgba_css(col, fallback):
                        try:
                            c = col if isinstance(col, QColor) else QColor(col)
                            if not c.isValid():
                                c = QColor(fallback)
                            return f"rgba({c.red()},{c.green()},{c.blue()},{max(0.0, min(1.0, c.alphaF())):.3f})"
                        except Exception:
                            return fallback
                    for _label, _col in (("Rempl.", getattr(sty, 'fill_color', getattr(sty, 'color', QColor(0, 255, 0, 255)))), ("Trait", getattr(sty, 'color', QColor(0, 255, 0, 255)))):
                        box = QLabel()
                        box.setFixedSize(26, 12)
                        box.setToolTip(tr(_label))
                        box.setStyleSheet(f"background:{_rgba_css(_col, '#00ff00')}; border:1px solid rgba(120,120,120,160);")
                        hb.addWidget(box)
                    txt = QLabel(tr(qstyle))
                    txt.setMinimumWidth(0)
                    hb.addWidget(txt)
                    hb.addStretch(1)
                    self.list_layers.setCellWidget(i, 5, sw)
                except Exception:
                    self.list_layers.setItem(i, 5, QTableWidgetItem(tr(qstyle)))


                if _scope_global:
                    try:
                        _global_bg = QColor(218, 238, 255, 255)
                        for _col in range(self.list_layers.columnCount()):
                            _it = self.list_layers.item(i, _col)
                            if _it is not None:
                                _it.setBackground(QBrush(_global_bg))
                        _cell = self.list_layers.cellWidget(i, 5)
                        if _cell is not None:
                            _cell.setStyleSheet("background-color: rgb(218, 238, 255);")
                    except Exception as _qcv_exc:
                        _qcv_suppress(_qcv_exc, "core/_utils_ops.py:global_row_tint")
            if current_row is not None and current_row >= 0 and current_row < len(rows):
                self.list_layers.selectRow(current_row)
            try:
                self.list_layers.blockSignals(False)
            except Exception as _qcv_exc:
                _qcv_suppress(_qcv_exc, "core/_utils_ops.py:2951")
            _update_height_field_warning(self)
            return


        self.list_layers.clear()
        for sty in getattr(self, 'layer_styles', []):
            self.list_layers.addItem(tr(_style_item_text(sty)))
        if current_row is not None and current_row >= 0 and current_row < self.list_layers.count():
            self.list_layers.setCurrentRow(current_row)
    except Exception as _qcv_exc:
        _qcv_suppress(_qcv_exc, "core/_utils_ops.py:2961")


def _on_layer_table_item_changed(self, item):

    try:
        if item is None or int(item.column()) != 0:
            return
        row = int(item.row())
        styles = getattr(self, 'layer_styles', []) or []
        if row < 0 or row >= len(styles):
            return
        styles[row].visible = (item.checkState() == QC.Qt_CheckState_Checked)
        _update_height_field_warning(self)
        try:
            if (styles[row].visible and bool(getattr(self, 'cb_theme_apply_to_qgis', None)
                                             and self.cb_theme_apply_to_qgis.isChecked())):
                _ensure_qgis_layer_visible(self, getattr(styles[row], 'layer', None))
        except Exception as _qcv_exc:
            _qcv_suppress(_qcv_exc, "core/_utils_ops.py:overlay_visibility_qgis")
        try:
            getattr(self, '_overlay_cache', {}).clear()
            getattr(self, '_geom_cache', {}).clear()
        except Exception as _qcv_exc:
            _qcv_suppress(_qcv_exc, "core/_utils_ops.py:2979")
        _overlay_autosave_current_visual_state(self)
        try:
            self._request_live_preview()
        except Exception as _qcv_exc:
            _qcv_suppress(_qcv_exc, "core/_utils_ops.py:2983")
    except Exception as _qcv_exc:
        _qcv_suppress(_qcv_exc, "core/_utils_ops.py:2985")

def _pick_style_color(button, current, parent, title):
    col = QColorDialog.getColor(current, parent, title)
    if col.isValid():
        current = col
    button.setStyleSheet(f"background:{current.name(QC.QColor_NameFormat_HexArgb)};")
    return current


def edit_style(self):
    sty, idx = self.current_style()
    if not sty:
        return
    _plugin_dir = os.path.dirname(os.path.dirname(__file__))
    dlg = QDialog(self)
    from ._camera_layer_ops import _camera_current_feature
    ui_path = os.path.join(_plugin_dir, 'ui', 'layer_style_dialog.ui')
    uic.loadUi(ui_path, dlg)
    dlg.setWindowTitle(tr(f"Style — {sty.layer.name() if getattr(sty, 'layer', None) else 'layer'}"))
    cb_use_qgis_style=dlg.cbUseQgisStyle; btn_color=dlg.btnColor; sp_width=dlg.spWidth; sp_opacity=dlg.spOpacity
    cb_fill_poly=dlg.cbFillPoly; btn_fill_color=dlg.btnFillColor; cb_fill_walls=dlg.cbFillWalls
    cb_25d=dlg.cb25d; le_hfield=dlg.leHField; sp_hdef=dlg.spHDef
    from ._qgis3d_bridge import read_layer_spec, vertical_diagnostics, _camera_vertical_authid
    cmb_geometry_source = QComboBox(dlg)
    cmb_geometry_source.setObjectName('cmbGeometrySource_4041')
    cmb_geometry_source.addItem(tr('QGIS — Hériter d’Élévation / Vue 3D'), 'qgis')
    cmb_geometry_source.addItem(tr('QCALVIEW — Paramètres personnalisés'), 'custom')
    _src = str(getattr(sty,'geometry_source','custom') or 'custom')
    cmb_geometry_source.setCurrentIndex(max(0,cmb_geometry_source.findData(_src)))
    dlg.form25d.insertRow(0, QLabel(tr('Source de géométrie 3D'),dlg), cmb_geometry_source)
    scope = QComboBox(dlg)
    scope.addItem(tr('Project'), 'project')
    scope.addItem(tr('Current viewpoint'), 'viewpoint')
    if _camera_current_feature(self) is None:
        scope.model().item(1).setEnabled(False)
    elif getattr(sty, '_qcv_local_only', False):
        scope.setCurrentIndex(1)
    dlg.form25d.insertRow(0, QLabel(tr('Style scope'), dlg), scope)

    lbl_qgis_elevation = QLabel(dlg)
    lbl_qgis_elevation.setWordWrap(True)
    lbl_qgis_elevation.setTextInteractionFlags(QC.Qt_TextInteractionFlag_TextSelectableByMouse)
    dlg.form25d.insertRow(1, QLabel(tr('Paramètres effectifs'),dlg), lbl_qgis_elevation)
    btn_open_layer3d = QPushButton(tr('Ouvrir les propriétés QGIS de la couche…'), dlg)
    dlg.form25d.insertRow(2, btn_open_layer3d)
    def _update_layer_spec_summary():
        try:
            s = read_layer_spec(sty.layer)
            h = float(s['extrusion_height'])
            if s['extrusion_is_dynamic']:
                extrusion = tr('Data-defined extrusion')
            elif h != 0:
                extrusion = tr('Extrusion %1 m').replace('%1', f'{h:g}')
            else:
                extrusion = tr('sans extrusion')
            z_labels = {'geometry_z': tr('Z absolu des sommets 3D'),
                        'absolute_z_value': tr('Absolute altitude'),
                        'relative_z': tr('Z des sommets relatif au MNT'),
                        'terrain': tr('Terrain MNT/MNS (historique)')}
            binding = f" · {tr('Terrain binding')} {tr(s['binding'])}" if s['altitude_mode'] in ('terrain', 'relative_z') else ''
            label = f"{s['source']} · {z_labels.get(s['altitude_mode'], s['altitude_mode'])}{binding} · {extrusion}"
            label += tr(f" | échelle Z {s['z_scale']:g} | décalage {s['z_offset']:g} m")
            label += '\n' + vertical_diagnostics(sty.layer, _camera_vertical_authid())
            if s['warnings']:
                label += '\n' + '; '.join(map(str,s['warnings']))
            lbl_qgis_elevation.setText(label)
        except (AttributeError, TypeError, ValueError, RuntimeError) as exc:
            lbl_qgis_elevation.setText(tr('Impossible de lire les paramètres 3D QGIS : ') + str(exc))
    _update_layer_spec_summary()
    def _show_qgis_layer_properties(*_):
        try:
            self.iface.showLayerProperties(sty.layer)
        except (AttributeError, RuntimeError, TypeError):
            pass
        _update_layer_spec_summary()
    btn_open_layer3d.clicked.connect(_show_qgis_layer_properties)
    def _update_geometry_source_controls(*_):
        inherited = cmb_geometry_source.currentData() == 'qgis'
        for widget in (cb_25d, le_hfield, sp_hdef, dlg.cmbAltitudeMode,
                       dlg.leAbsoluteZField, dlg.cmbExtrusionMode):
            widget.setEnabled(not inherited)
        lbl_qgis_elevation.setVisible(inherited)
        _update_layer_spec_summary()
    cmb_geometry_source.currentIndexChanged.connect(_update_geometry_source_controls)

    cmb_z_mode=dlg.cmbAltitudeMode; le_z_field=dlg.leAbsoluteZField; cmb_extrusion=dlg.cmbExtrusionMode
    for title, key in ((tr('Terrain MNT/MNS (historique)'), 'terrain'),
                       (tr('Z absolu des sommets 3D'), 'geometry_z'),
                       (tr('Z des sommets relatif au MNT'), 'relative_z'),
                       (tr('Z absolu depuis un attribut'), 'attribute_z')):
        cmb_z_mode.addItem(title, key)
    for title, key in ((tr('Vers le haut (+ hauteur)'), 'up'),
                       (tr('Vers le bas (- hauteur)'), 'down'),
                       (tr('Direction from the attribute sign'), 'signed'),
                       (tr('Jusqu’au terrain MNT'), 'to_ground'),
                       (tr('Aucune extrusion : surface 3D'), 'none')):
        cmb_extrusion.addItem(title, key)
    _selected_z = cmb_z_mode.findData(str(getattr(sty, 'altitude_mode', 'terrain')))
    cmb_z_mode.setCurrentIndex(max(0, _selected_z))
    _selected_extrude = cmb_extrusion.findData(str(getattr(sty, 'extrusion_mode', 'up')))
    cmb_extrusion.setCurrentIndex(max(0, _selected_extrude))
    le_z_field.setText(str(getattr(sty, 'absolute_z_field', '') or ''))
    le_z_field.setToolTip(tr('Champ scalaire : même altitude absolue pour tous les sommets de cet objet.'))
    dlg.lblGeomZHint.setStyleSheet('color: #666;')
    def _update_3d_widgets(*_args):
        z_mode = str(cmb_z_mode.currentData() or 'terrain')
        le_z_field.setEnabled(z_mode == 'attribute_z' and cmb_geometry_source.currentData() != 'qgis')
        dlg.lblZField.setEnabled(z_mode == 'attribute_z')
        is_3d = z_mode in ('geometry_z', 'relative_z', 'attribute_z')
        if is_3d and cmb_extrusion.currentData() == 'to_ground':
            dlg.lblGeomZHint.setText(tr('To ground: polygon roof vertices retain their Z; wall feet follow the selected DEM.'))
        else:
            dlg.lblGeomZHint.setText(tr('Native Z is preserved; no vertical CRS transformation is applied.'))
    cmb_z_mode.currentIndexChanged.connect(_update_3d_widgets)
    cmb_extrusion.currentIndexChanged.connect(_update_3d_widgets)
    _update_3d_widgets()
    _update_geometry_source_controls()
    cb_schematic=dlg.cbSchematic; cmb_schematic_type=dlg.cmbSchematicType; cmb_schematic_family=dlg.cmbSchematicFamily
    cmb_schematic=dlg.cmbSchematic; btn_library=dlg.btnLibrary; btn_params=dlg.btnParams; btn_models=dlg.btnModels; btn_occ_height=dlg.btnOccHeight

    btn_color.setStyleSheet(f"background:{sty.color.name(QC.QColor_NameFormat_HexArgb)};")
    sp_width.setValue(float(sty.width))
    sp_opacity.setValue(int(round(100.0 * _opacity_factor(getattr(sty, 'opacity', 1.0), 1.0))))
    cb_fill_poly.setChecked(bool(getattr(sty, 'fill_polygons', True)))
    _fill_col = getattr(sty, 'fill_color', sty.color)
    btn_fill_color.setStyleSheet(f"background:{_fill_col.name(QC.QColor_NameFormat_HexArgb)};")
    cb_fill_walls.setChecked(bool(getattr(sty, 'fill_walls', True)))
    cb_use_qgis_style.setChecked(bool(getattr(sty, 'use_qgis_style', True)))
    cb_25d.setChecked(bool(getattr(sty, 'enable_25d', True)))
    le_hfield.setText(tr(getattr(sty, 'height_field_override', '') or ''))
    lbl_height_validation = QLabel(dlg)
    lbl_height_validation.setWordWrap(True)
    lbl_height_validation.setStyleSheet('color: #a14800; font-weight: 600;')
    dlg.form25d.addRow(lbl_height_validation)
    def _validate_layer_height_field(*_args):
        if cmb_geometry_source.currentData() == 'qgis':
            lbl_height_validation.setVisible(False)
            return
        from types import SimpleNamespace
        simulated = SimpleNamespace(
            geometry_source='custom',
            height_field_override=le_hfield.text().strip(),
            layer=sty.layer)
        global_name = self.txt_hfield.text().strip()
        issue = height_field_issue(simulated, global_name)
        fallback_h = sp_hdef.value() or self.d_hdefault.value()
        if issue is None:
            field_in_use = configured_height_field(simulated, global_name)
            if field_in_use:
                lbl_height_validation.setStyleSheet('color: #446176;')
                lbl_height_validation.setText(tr('Attribute "%1" takes priority; %2 m is the fallback height.').replace('%1', field_in_use).replace('%2', f'{fallback_h:g}'))
                lbl_height_validation.setVisible(True)
            else:
                lbl_height_validation.setText('')
                lbl_height_validation.setVisible(False)
            return
        lbl_height_validation.setStyleSheet('color: #a14800; font-weight: 600;')
        lbl_height_validation.setText(tr('Height field "%1" is absent from this layer. Default: %2 m.').replace('%1', issue[1]).replace('%2', f'{fallback_h:g}'))
        lbl_height_validation.setVisible(True)
    le_hfield.textChanged.connect(_validate_layer_height_field)
    cmb_geometry_source.currentIndexChanged.connect(_validate_layer_height_field)
    sp_hdef.valueChanged.connect(_validate_layer_height_field)
    _validate_layer_height_field()
    sp_hdef.setValue(float(getattr(sty, 'default_height_override', 0.0) or 0.0))
    cb_schematic.setChecked(bool(getattr(sty, 'schematic_enabled', False)))

    _gtype_current = QgsWkbTypes.geometryType(sty.layer.wkbType()) if getattr(sty, 'layer', None) is not None else None
    _geom_name = {QC.QgsWkbTypes_GeometryType_PointGeometry:'point', QC.QgsWkbTypes_GeometryType_LineGeometry:'line', QC.QgsWkbTypes_GeometryType_PolygonGeometry:'polygon'}.get(_gtype_current, '')
    try:
        dlg.lblGeometryHint.setText(tr({
            'point': 'Point layer: point objects and compatible symbols only.',
            'line': 'Line layer: aligned vegetation/hedges and linear objects (including fences).',
            'polygon': 'Polygon layer: area distribution for compatible objects; fences follow the outer perimeter only.',
        }.get(_geom_name, 'Available families are filtered by layer geometry.')))
    except Exception as _qcv_exc:
        _qcv_suppress(_qcv_exc, "core/_utils_ops.py:3036")
    _initial_symbol_id = str(getattr(sty, 'schematic_symbol_id', '') or '')
    _lib0 = get_symbol_library(_plugin_dir)
    _def0 = _lib0.get(_initial_symbol_id) if _initial_symbol_id else None
    _derived_type, _derived_family = symbol_taxonomy(_def0)
    _initial_type = str(getattr(sty, 'schematic_type', '') or _derived_type or 'vegetation')
    _initial_family = str(getattr(sty, 'schematic_family', '') or _derived_family or 'all')
    populate_type_combo(cmb_schematic_type, _initial_type, _geom_name)
    populate_family_combo(cmb_schematic_family, str(cmb_schematic_type.currentData() or _initial_type), _initial_family, _geom_name)
    _sym_lib = populate_symbol_combo(cmb_schematic, _plugin_dir, _initial_symbol_id, _geom_name, str(cmb_schematic_type.currentData() or ''), str(cmb_schematic_family.currentData() or 'all'))
    _schematic_params_work = dict(getattr(sty, 'schematic_params', {}) or {})
    _schematic_assets_work = list(getattr(sty, 'schematic_asset_paths', []) or [])[:3]
    _schematic_params_symbol_id = str(getattr(sty, 'schematic_symbol_id', '') or '')
    _schematic_params_by_symbol = {_schematic_params_symbol_id: dict(_schematic_params_work)} if _schematic_params_symbol_id else {}

    def _current_type():
        return str(cmb_schematic_type.currentData() or '')

    def _current_family():
        return str(cmb_schematic_family.currentData() or 'all')

    def _current_symbol_def():
        try:
            return _sym_lib.get(str(cmb_schematic.currentData() or ''))
        except Exception:
            return None

    def _update_model_button():
        count = len(_schematic_assets_work or [])
        btn_models.setText(tr(f"Models ({count}/3)…" if count else 'Models (0/3)…'))

    def _update_schematic_controls():
        enabled = bool(cb_schematic.isChecked())
        for w in (cmb_schematic_type, cmb_schematic_family, cmb_schematic, btn_library):
            w.setEnabled(enabled)
        has_symbol = bool(cmb_schematic.currentData())
        btn_params.setEnabled(enabled and has_symbol)
        d = _current_symbol_def()
        _gen = str(d.get('generator','')) if d else ''
        btn_models.setEnabled(enabled and _gen in ('billboard_svg','vegetation_adaptive'))
        is_vegetation_barrier = bool(d and _gtype_current == QC.QgsWkbTypes_GeometryType_LineGeometry and _gen in ('vegetation_ribbon', 'vegetation_adaptive'))
        btn_occ_height.setEnabled(enabled and is_vegetation_barrier)
        _update_model_button()

    def _switch_schematic_params():
        nonlocal _schematic_params_work, _schematic_params_symbol_id
        new_id = str(cmb_schematic.currentData() or '')
        if new_id == _schematic_params_symbol_id:
            _update_schematic_controls()
            return
        if _schematic_params_symbol_id:
            _schematic_params_by_symbol[_schematic_params_symbol_id] = dict(_schematic_params_work or {})
        _schematic_params_symbol_id = new_id
        _schematic_params_work = dict(_schematic_params_by_symbol.get(new_id, {}) or {})
        _update_schematic_controls()

    def _repopulate_symbols(prefer_id=''):
        nonlocal _sym_lib
        current_id = str(prefer_id or cmb_schematic.currentData() or '')
        _sym_lib = populate_symbol_combo(
            cmb_schematic, _plugin_dir, current_id, _geom_name, _current_type(), _current_family()
        )
        _switch_schematic_params()

    def _on_type_changed(*_):
        nonlocal _schematic_assets_work
        old_family = _current_family()
        populate_family_combo(cmb_schematic_family, _current_type(), old_family, _geom_name)
        _schematic_assets_work = filter_assets_for_context(
            _schematic_assets_work, _plugin_dir, _current_type(), _current_family()
        )
        _repopulate_symbols()

    def _on_family_changed(*_):
        nonlocal _schematic_assets_work
        _schematic_assets_work = filter_assets_for_context(
            _schematic_assets_work, _plugin_dir, _current_type(), _current_family()
        )
        _repopulate_symbols()

    def _browse_schematic():
        browse_symbol_library(
            dlg, cmb_schematic, _plugin_dir, _geom_name, _current_type(), _current_family()
        )
        _switch_schematic_params()

    def _edit_schematic_params():
        nonlocal _schematic_params_work
        d = _current_symbol_def()
        if d:
            _schematic_params_work = edit_symbol_params(dlg, d, _schematic_params_work)
            if _schematic_params_symbol_id:
                _schematic_params_by_symbol[_schematic_params_symbol_id] = dict(_schematic_params_work or {})

    def _select_models():
        nonlocal _schematic_assets_work
        _schematic_assets_work = select_symbol_assets(
            dlg, _plugin_dir, _schematic_assets_work, _current_type(), _current_family()
        )[:3]
        _update_model_button()

    def _calc_occ_height():
        self._render_suspend_count = int(getattr(self, '_render_suspend_count', 0) or 0) + 1
        self._render_resume_requested = False
        try:
            try:
                if hasattr(self, '_hq_render_timer'):
                    self._hq_render_timer.stop()
            except Exception as _qcv_exc:
                _qcv_suppress(_qcv_exc, "core/_utils_ops.py:3154")
            try:
                scheduler = getattr(self, 'render_scheduler', None)
                if scheduler is not None:
                    for timer_name in ('debounce_timer', 'quality_restore_timer'):
                        timer = getattr(scheduler, timer_name, None)
                        if timer is not None:
                            timer.stop()
            except Exception as _qcv_exc:
                _qcv_suppress(_qcv_exc, "core/_utils_ops.py:3163")
            try:
                if hasattr(self, 'debounce'):
                    self.debounce.stop()
            except Exception as _qcv_exc:
                _qcv_suppress(_qcv_exc, "core/_utils_ops.py:3168")

            result_field = calculate_hedge_occlusion_dialog(
                self, getattr(sty, 'layer', None), le_hfield.text().strip() or 'qcv_h_req',
                hedge_symbol_id=str(cmb_schematic.currentData() or ''),
                hedge_params=dict(_schematic_params_work or {}),
            )
            if result_field:
                le_hfield.setText(tr(result_field))
                cb_25d.setChecked(True)
        finally:
            self._render_suspend_count = max(0, int(getattr(self, '_render_suspend_count', 1) or 1) - 1)
            if self._render_suspend_count == 0:
                self._render_resume_requested = False
                try:
                    QTimer.singleShot(0, self._request_live_preview)
                except Exception as _qcv_exc:
                    _qcv_suppress(_qcv_exc, "core/_utils_ops.py:3185")
    cb_schematic.toggled.connect(_update_schematic_controls)
    cmb_schematic_type.currentIndexChanged.connect(_on_type_changed)
    cmb_schematic_family.currentIndexChanged.connect(_on_family_changed)
    cmb_schematic.currentIndexChanged.connect(_switch_schematic_params)
    btn_library.clicked.connect(_browse_schematic)
    btn_params.clicked.connect(_edit_schematic_params)
    btn_models.clicked.connect(_select_models)
    btn_occ_height.clicked.connect(_calc_occ_height)
    _update_schematic_controls()
    cb_labels=dlg.cbLabels; cb_use_qgis_labels=dlg.cbUseQgisLabels; le_field=dlg.leField; le_text=dlg.leText
    sp_size=dlg.spSize; cmb_pos=dlg.cmbPos; cmb_anchor=dlg.cmbAnchor; sp_offx=dlg.spOffX; sp_offy=dlg.spOffY
    btn_txt_color=dlg.btnTxtColor; cb_bg=dlg.cbBg; btn_bg_color=dlg.btnBgColor; sp_bg_pad=dlg.spBgPad; sp_bg_rad=dlg.spBgRad
    cb_callout=dlg.cbCallout; btn_callout_color=dlg.btnCalloutColor; sp_callout=dlg.spCallout
    cb_labels.setChecked(bool(sty.show_labels)); cb_use_qgis_labels.setChecked(bool(getattr(sty, 'use_qgis_labels', True)))
    le_field.setText(tr(sty.label_field or '')); le_text.setText(tr(sty.label_text or '')); sp_size.setValue(int(sty.label_size))
    positions=["N","NE","E","SE","S","SW","W","NW","C"]; cmb_pos.clear(); cmb_pos.addItems(tr(positions)); cmb_pos.setCurrentIndex(positions.index(sty.label_pos if sty.label_pos in positions else "NE"))
    anchors=["AUTO","CENTROID","IMAGE_CENTER"]; cmb_anchor.clear(); cmb_anchor.addItems(tr(anchors)); cmb_anchor.setCurrentIndex(anchors.index(sty.label_anchor_mode if sty.label_anchor_mode in anchors else "AUTO"))
    sp_offx.setValue(int(sty.label_offset.x())); sp_offy.setValue(int(sty.label_offset.y()))
    btn_txt_color.setStyleSheet(f"background:{sty.label_text_color.name(QC.QColor_NameFormat_HexArgb)};")
    cb_bg.setChecked(bool(sty.label_bg)); btn_bg_color.setStyleSheet(f"background:{sty.label_bg_color.name(QC.QColor_NameFormat_HexArgb)};")
    sp_bg_pad.setValue(int(sty.label_bg_padding)); sp_bg_rad.setValue(int(sty.label_bg_radius))
    cb_callout.setChecked(bool(sty.label_callout)); btn_callout_color.setStyleSheet(f"background:{sty.label_callout_color.name(QC.QColor_NameFormat_HexArgb)};"); sp_callout.setValue(int(sty.label_callout_width))
    bb=dlg.buttonBox; bb.accepted.connect(dlg.accept); bb.rejected.connect(dlg.reject)
    colors = {
        'layer': sty.color,
        'fill': getattr(sty, 'fill_color', sty.color),
        'text': sty.label_text_color,
        'bg': sty.label_bg_color,
        'callout': sty.label_callout_color,
    }
    btn_color.clicked.connect(lambda: colors.__setitem__('layer', _pick_style_color(btn_color, colors['layer'], dlg, 'Layer color')))
    btn_fill_color.clicked.connect(lambda: colors.__setitem__('fill', _pick_style_color(btn_fill_color, colors['fill'], dlg, 'Fill color')))
    btn_txt_color.clicked.connect(lambda: colors.__setitem__('text', _pick_style_color(btn_txt_color, colors['text'], dlg, 'Text color')))
    btn_bg_color.clicked.connect(lambda: colors.__setitem__('bg', _pick_style_color(btn_bg_color, colors['bg'], dlg, 'Background color')))
    btn_callout_color.clicked.connect(lambda: colors.__setitem__('callout', _pick_style_color(btn_callout_color, colors['callout'], dlg, 'Callout color')))

    btn_apply_qgis_style = QPushButton(tr('Apply style to QGIS'), dlg)
    btn_apply_qgis_style.setToolTip(tr('Converts the current QCALVIEW style to native QGIS cartographic symbology. No automatic synchronization is created.'))
    btn_apply_qgis_style.setStyleSheet(
        "QPushButton { background:#ff9800; color:#151515; font-weight:700; "
        "padding:7px 14px; border:1px solid #b56b00; border-radius:3px; } "
        "QPushButton:hover { background:#ffb23f; } "
        "QPushButton:pressed { background:#e88a00; }"
    )
    try:
        _dlg_layout = dlg.layout()
        _dlg_layout.insertWidget(max(0, _dlg_layout.count() - 1), btn_apply_qgis_style)
    except Exception as _qcv_exc:
        _qcv_suppress(_qcv_exc, "core/_utils_ops.py:qgis_style_button_layout")

    def _working_style_for_qgis():
        work = LayerStyle(sty.layer)
        work.color = QColor(colors['layer'])
        work.width = float(sp_width.value())
        work.opacity = float(sp_opacity.value()) / 100.0
        work.fill_polygons = bool(cb_fill_poly.isChecked())
        work.fill_color = QColor(colors['fill'])
        work.fill_walls = bool(cb_fill_walls.isChecked())
        work.pen_style = getattr(sty, 'pen_style', QC.Qt_PenStyle_SolidLine)
        _sid = str(cmb_schematic.currentData() or '').strip()
        _sdef = _sym_lib.get(_sid) if _sid else None
        work.schematic_enabled = bool(cb_schematic.isChecked() and _sdef is not None)
        if work.schematic_enabled:
            work.schematic_symbol_id = _sid
            _tax_type, _tax_family = symbol_taxonomy(_sdef)
            work.schematic_type = str(_tax_type or cmb_schematic_type.currentData() or '')
            work.schematic_family = str(_tax_family or cmb_schematic_family.currentData() or 'all')
            work.schematic_params = dict(_schematic_params_work or {})
            work.schematic_asset_paths = list(_schematic_assets_work or [])[:3]


        work.use_qgis_labels = bool(cb_use_qgis_labels.isChecked())
        work.show_labels = bool(cb_labels.isChecked())
        work.label_field = (le_field.text().strip() or None)
        work.label_text = le_text.text().strip()
        work.label_size = int(sp_size.value())
        work.label_text_color = QColor(colors['text'])
        work.label_bg = bool(cb_bg.isChecked())
        work.label_bg_color = QColor(colors['bg'])
        work.label_bg_padding = int(sp_bg_pad.value())
        work.label_bg_radius = int(sp_bg_rad.value())
        work.label_halo = bool(getattr(sty, 'label_halo', False))
        work.label_halo_color = QColor(getattr(sty, 'label_halo_color', QColor(255,255,255,220)))
        work.label_halo_width = int(getattr(sty, 'label_halo_width', 2) or 2)
        work.label_callout = bool(cb_callout.isChecked())
        work.label_callout_color = QColor(colors['callout'])
        work.label_callout_width = int(sp_callout.value())
        return work

    def _apply_style_to_qgis_now():
        prev_suspend = bool(getattr(self, '_suspend_theme_auto_apply', False))
        self._suspend_theme_auto_apply = True
        try:
            work = _working_style_for_qgis()
            ok, message, style_name = apply_qcalview_style_to_qgis(work, _plugin_dir)
            if ok:
                theme_name = ''
                theme_updated = False
                try:


                    apply_theme_to_qgis = bool(getattr(self, 'cb_theme_apply_to_qgis', None) and self.cb_theme_apply_to_qgis.isChecked())
                    combo = getattr(self, 'cmb_qgis_theme', None)
                    if apply_theme_to_qgis and combo is not None:
                        theme_name = str(combo.currentData() or combo.currentText() or '').strip()
                        if theme_name.startswith('—'):
                            theme_name = ''
                    if theme_name:
                        theme_updated = _update_qgis_theme_from_current_state(self, theme_name)
                except Exception as _qcv_exc:
                    _qcv_suppress(_qcv_exc, "core/_utils_ops.py:qgis_style_theme_native")
                try:
                    self.iface.layerTreeView().refreshLayerSymbology(work.layer.id())
                    self.iface.mapCanvas().refresh()
                except Exception as _qcv_exc:
                    _qcv_suppress(_qcv_exc, "core/_utils_ops.py:3917")
                try:
                    suffix = tr(" The QGIS theme “%1” was updated.").replace("%1", theme_name) if theme_updated else ''
                    self.iface.messageBar().pushInfo(
                        "QCALVIEW",
                        tr('Style “%1” applied to QGIS.').replace("%1", style_name) + suffix,
                    )
                except Exception:
                    qcv_log(f"Style {style_name!r} applied to QGIS", 'QGIS-STYLE', 'INFO')
            else:
                QMessageBox.warning(
                    dlg,
                    tr('QCALVIEW — QGIS style'),
                    tr(message or 'Unable to apply the style to QGIS.'),
                )
        except Exception as exc:
            qcv_log(f"Apply style to QGIS command failed: {exc}", 'QGIS-STYLE', 'WARNING')
            QMessageBox.warning(
                dlg,
                tr('QCALVIEW — QGIS style'),
                tr('Unable to apply the style to QGIS: %1').replace("%1", str(exc)),
            )
        finally:
            self._suspend_theme_auto_apply = prev_suspend

    btn_apply_qgis_style.clicked.connect(_apply_style_to_qgis_now)

    def _toggle_manual_style_fields():
        manual = not cb_use_qgis_style.isChecked()
        for w in [btn_color, sp_width, sp_opacity, cb_fill_poly, btn_fill_color, cb_fill_walls]:
            w.setEnabled(manual)
        if cb_use_qgis_style.isChecked():
            try:
                qsty = _extract_qgis_layer_style(self, getattr(sty, 'layer', None), feat=None, fallback=sty)
                colors['layer'] = qsty['color']
                colors['fill'] = qsty['fill_color']
                btn_color.setStyleSheet(f"background:{colors['layer'].name(QC.QColor_NameFormat_HexArgb)};")
                btn_fill_color.setStyleSheet(f"background:{colors['fill'].name(QC.QColor_NameFormat_HexArgb)};")
                sp_width.setValue(float(qsty['width']))
                sp_opacity.setValue(int(round(100.0 * _opacity_factor(qsty.get('opacity', 1.0), 1.0))))
                cb_fill_poly.setChecked(bool(qsty['fill_polygons']))
            except Exception as _qcv_exc:
                _qcv_suppress(_qcv_exc, "core/_utils_ops.py:3240")

    cb_use_qgis_style.toggled.connect(_toggle_manual_style_fields)
    _toggle_manual_style_fields()

    def _toggle_manual_label_fields():
        manual = not cb_use_qgis_labels.isChecked()
        for w in [le_field, le_text, sp_size, cmb_pos, cmb_anchor, sp_offx, sp_offy, btn_txt_color, cb_bg, btn_bg_color, sp_bg_pad, sp_bg_rad, cb_callout, btn_callout_color, sp_callout]:
            w.setEnabled(manual)
        if cb_use_qgis_labels.isChecked():
            try:
                qlbl = _extract_qgis_label_settings(getattr(sty, 'layer', None))
                cb_labels.setChecked(bool(qlbl.get('enabled', False)))
                le_field.setText(tr(qlbl.get('field_name') or ''))
                le_text.setText(tr(qlbl.get('expr') if bool(qlbl.get('is_expression', False)) else ''))
                sp_size.setValue(int(qlbl.get('size', max(6, int(sty.label_size)))))
                colors['text'] = QColor(qlbl.get('text_color', colors['text']))
                btn_txt_color.setStyleSheet(f"background:{colors['text'].name(QC.QColor_NameFormat_HexArgb)};")
                cb_bg.setChecked(bool(qlbl.get('bg', False)))
                colors['bg'] = QColor(qlbl.get('bg_color', colors['bg']))
                btn_bg_color.setStyleSheet(f"background:{colors['bg'].name(QC.QColor_NameFormat_HexArgb)};")
            except Exception as _qcv_exc:
                _qcv_suppress(_qcv_exc, "core/_utils_ops.py:3262")

    cb_use_qgis_labels.toggled.connect(_toggle_manual_label_fields)
    _toggle_manual_label_fields()


    from ._render_modal_guard import run_modal_without_render
    if run_modal_without_render(
            self, dlg, dialog_exec, QTimer.singleShot) != QC.QDialog_DialogCode_Accepted:
        return

    sty.use_qgis_style = bool(cb_use_qgis_style.isChecked())
    sty.color = colors['layer']
    sty.width = float(sp_width.value())
    sty.opacity = float(sp_opacity.value()) / 100.0
    sty.fill_polygons = bool(cb_fill_poly.isChecked())
    sty.fill_color = colors['fill']
    sty.fill_walls = bool(cb_fill_walls.isChecked())
    if sty.use_qgis_style:
        _sync_layer_style_from_qgis(self, sty, feat=None)
    else:
        sty.qgis_dash_pattern = []
        if _normalize_qt_pen_style(getattr(sty, 'pen_style', QC.Qt_PenStyle_SolidLine)) == QC.Qt_PenStyle_CustomDashLine:
            sty.pen_style = QC.Qt_PenStyle_SolidLine
    sty.geometry_source = str(cmb_geometry_source.currentData() or 'custom')
    sty.altitude_mode = str(cmb_z_mode.currentData() or 'terrain')
    sty.absolute_z_field = le_z_field.text().strip()
    sty.extrusion_mode = str(cmb_extrusion.currentData() or 'up')
    sty.enable_25d = bool(cb_25d.isChecked())
    sty.height_field_override = le_hfield.text().strip()
    sty.default_height_override = None if float(sp_hdef.value()) <= 0.0 else float(sp_hdef.value())
    _requested_schematic = bool(cb_schematic.isChecked())
    _selected_symbol_id = str(cmb_schematic.currentData() or '').strip()
    _selected_definition = _sym_lib.get(_selected_symbol_id) if _selected_symbol_id else None
    sty.schematic_enabled = bool(_requested_schematic and _selected_definition is not None)
    if _selected_definition is not None:
        sty.schematic_symbol_id = _selected_symbol_id
        _tax_type, _tax_family = symbol_taxonomy(_selected_definition)
        sty.schematic_type = str(_tax_type or cmb_schematic_type.currentData() or '')
        sty.schematic_family = str(_tax_family or cmb_schematic_family.currentData() or 'all')
        sty.schematic_params = dict(_schematic_params_work or {})
        sty.schematic_asset_paths = filter_assets_for_context(list(_schematic_assets_work or [])[:3], _plugin_dir, sty.schematic_type, sty.schematic_family)
    else:
        sty.schematic_symbol_id = ''
        sty.schematic_type = ''
        sty.schematic_family = ''
        sty.schematic_params = {}
        sty.schematic_asset_paths = []
        if _requested_schematic:
            qcv_log(f"Layer style {sty.layer.name() if getattr(sty,'layer',None) else '?'} : AVR requested without a valid symbol; schematic representation disabled", 'SCHEMATIC/STATE', 'WARNING')
    _motif_log = f"{sty.schematic_type}/{sty.schematic_family}/{sty.schematic_symbol_id}" if sty.schematic_enabled else 'disabled'
    qcv_log(f"Layer style {sty.layer.name() if getattr(sty,'layer',None) else '?'} : geometry={_geom_name}, symbol={_motif_log}, models={len(sty.schematic_asset_paths)}", 'SCHEMATIC', 'INFO')
    sty.use_qgis_labels = bool(cb_use_qgis_labels.isChecked())
    sty.show_labels = bool(cb_labels.isChecked())
    if sty.use_qgis_labels:
        _sync_layer_labels_from_qgis(self, sty)
    else:
        sty.label_field = (le_field.text().strip() or None)
        sty.label_text = le_text.text().strip()
        sty.label_size = int(sp_size.value())
        sty.label_text_color = colors['text']
        sty.label_bg = bool(cb_bg.isChecked())
        sty.label_bg_color = colors['bg']
    sty.label_pos = cmb_pos.currentText()
    sty.label_anchor_mode = cmb_anchor.currentText()
    sty.label_offset = QPoint(int(sp_offx.value()), int(sp_offy.value()))
    sty.label_bg_padding = int(sp_bg_pad.value())
    sty.label_bg_radius = int(sp_bg_rad.value())
    sty.label_halo = False
    sty.label_callout = bool(cb_callout.isChecked())
    sty.label_callout_color = colors['callout']
    sty.label_callout_width = int(sp_callout.value())
    try:
        self._refresh_layer_list_labels(idx)
    except Exception as _qcv_exc:
        _qcv_suppress(_qcv_exc, "core/_utils_ops.py:3329")


    sty._qcv_local_only = scope.currentData() == 'viewpoint'
    if not sty._qcv_local_only:
        _overlay_store_global_style(self, sty)
        _overlay_store_theme_avr_style(self, sty)
    _overlay_autosave_current_visual_state(self)
    _queue_overlay_style_refresh(self)

def _get_base_scaled(self, W, H):

    if self.image is None or self.image.isNull():
        try:
            transparent = bool(self._schematic_background_transparent())
            color = self._schematic_background_color().name()
            key = ('__schematic__', int(W), int(H), color, transparent)
            img = self._base_cache.get(key)
            if img is None or img.isNull():
                img = self._make_schematic_base(int(W), int(H), for_export=False)
                self._base_cache[key] = img
            return img
        except Exception:
            return None

    try:
        full_w = int(self.spin_w.value())
        full_h = int(self.spin_h.value())
    except Exception:
        full_w, full_h = int(W), int(H)
    is_full_res = (int(W) == full_w and int(H) == full_h)
    use_fast = False
    try:
        use_fast = bool(getattr(self, 'cb_lowlat', None) and self.cb_lowlat.isChecked() and not is_full_res)
    except Exception:
        use_fast = False
    transform_mode = QC.Qt_TransformationMode_FastTransformation if use_fast else QC.Qt_TransformationMode_SmoothTransformation
    key = (self.photo_path, int(W), int(H), 'fast' if use_fast else 'smooth')
    img = self._base_cache.get(key)
    if img is None:
        try:
            for_export = bool(getattr(self, '_qcv_export_in_progress', False))
            if bool(getattr(self, '_photo_is_proxy', False)):
                img = read_scaled_for_owner(self, int(W), int(H), for_export=for_export)
            else:
                img = self.image.scaled(int(W), int(H), QC.Qt_AspectRatioMode_IgnoreAspectRatio, transform_mode)
        except Exception as e:
            qcv_log(f"Photo base {int(W)}×{int(H)} unavailable: {e}", 'PHOTO/IO', 'CRITICAL')
            if bool(getattr(self, '_qcv_export_in_progress', False)):
                raise
            img = self.image.scaled(int(W), int(H), QC.Qt_AspectRatioMode_IgnoreAspectRatio, transform_mode)
        self._base_cache[key] = img
    return img

def _refresh_preview_and_viewer(self, *_args, force=False):
    try:
        if bool(force):
            self.render_preview()
        else:
            self._request_live_preview()
    except Exception as _qcv_exc:
        _qcv_suppress(_qcv_exc, "core/_utils_ops.py:3385")


    if bool(getattr(self, '_multiview_internal_render', False)):
        return

    try:
        if getattr(self, "viewer", None):
            ov = getattr(self, "overlay_image", None) or getattr(self, "overlay_path", None)
            if ov is not None:
                self.viewer.update_overlay(ov)
            else:
                self.viewer.clear_overlay()
    except Exception as _qcv_exc:
        _qcv_suppress(_qcv_exc, "core/_utils_ops.py:3391")

def _mb(self):

    return self.iface.messageBar()

def _on_toggle_center_axis(self, checked: bool):

    self.show_center_axis = bool(checked)
    try:
        getattr(self, '_overlay_cache', {}).clear()
    except Exception as _qcv_exc:
        _qcv_suppress(_qcv_exc, "core/_utils_ops.py:3402")
    _refresh_preview_and_viewer(self)

def _on_toggle_pdv_axis(self, checked: bool):

    self.show_pdv_axis = bool(checked)
    try:
        getattr(self, '_overlay_cache', {}).clear()
    except Exception as _qcv_exc:
        _qcv_suppress(_qcv_exc, "core/_utils_ops.py:3411")
    if checked:
        try:
            self.start_pick_pdv_center()
            self._mb().pushMessage(tr('Image center'), tr('Click the map canvas at the point corresponding to the image centre.'), level=QC.Qgis_MessageLevel_Info, duration=5)
        except Exception as e:
            self._mb().pushWarning(tr('Image center'), tr(f"Unable to arm map-canvas click: {e}"))
    else:
        try:

            if hasattr(self, "_cancel_maptool"):
                self._cancel_maptool()
        except Exception as _qcv_exc:
            _qcv_suppress(_qcv_exc, "core/_utils_ops.py:3424")
    _refresh_preview_and_viewer(self)

def install_global_shortcuts(self):
    if getattr(self, "_shortcuts_installed", False): return
    self._shortcuts_installed = True
    parent = self.iface.mainWindow()
    self._sc_center = QShortcut(QKeySequence("C"), parent)
    self._sc_center.setContext(QC.Qt_ShortcutContext_ApplicationShortcut)
    self._sc_center.activated.connect(lambda: (
        hasattr(self, "cb_show_center_axis") and
        self.cb_show_center_axis.setChecked(not self.cb_show_center_axis.isChecked())
    ))
    self._sc_pdv = QShortcut(QKeySequence("P"), parent)
    self._sc_pdv.setContext(QC.Qt_ShortcutContext_ApplicationShortcut)
    self._sc_pdv.activated.connect(lambda: (
        hasattr(self, "cb_show_pdv_axis") and
        self.cb_show_pdv_axis.setChecked(not self.cb_show_pdv_axis.isChecked())
    ))

def _cancel_maptool(self):
    canvas = self.iface.mapCanvas()
    if self._maptool_backup:
        try: canvas.setMapTool(self._maptool_backup)
        except Exception as _qcv_exc: _qcv_suppress(_qcv_exc, "core/_utils_ops.py:3454")
    self._maptool_backup = None
