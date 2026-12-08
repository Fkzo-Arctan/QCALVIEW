"""Persistent camera trials created explicitly from the loaded viewpoint."""

import os
from uuid import uuid4

from qgis.PyQt.QtWidgets import QFileDialog
from qgis.core import (
    QgsCoordinateTransform, QgsFeature, QgsGeometry, QgsMemoryProviderUtils,
    QgsProject, QgsVectorFileWriter, QgsVectorLayer,
)
from qgis.gui import QgsMapToolEmitPoint

from ._camera_layer_ops import (
    _camera_collect_ui_state, _camera_collect_visual_state_snapshot,
    _camera_current_feature, _camera_layer, _camera_load_current_feature,
    _camera_resolve_title, _camera_select_combo_feature_by_fid, _camera_set_status,
    _camera_pdv_identity, _camera_visual_state_key, QCV_CAMERA_FIELDS,
)
from ._i18n import tr
from qgis.core import QgsField, QgsFields
import json


_TRIAL_LAYER_PROPERTY = 'QCALVIEW/trials'


def _save_feature_edit(layer, label, edit):
    already_editing = layer.isEditable()
    if not already_editing and not layer.startEditing():
        return False
    layer.beginEditCommand(tr(label))
    if not edit():
        layer.destroyEditCommand()
        if not already_editing:
            layer.rollBack()
        return False
    layer.endEditCommand()
    if already_editing or layer.commitChanges():
        return True
    layer.rollBack()
    return False


def duplicate_viewpoint(owner):
    source = _camera_layer(owner)
    feature = _camera_current_feature(owner)
    if source is None or feature is None or feature.geometry().isEmpty():
        _camera_set_status(owner, 'Load a viewpoint before creating a trial.', '#b36b00')
        return
    project = QgsProject.instance()
    ref = _camera_collect_ui_state(owner)
    visual = _camera_collect_visual_state_snapshot(owner, store_styles=False)
    uid = uuid4().hex
    ref.update(qcv_id=f"{_camera_resolve_title(owner, source, feature)} — {tr('Trial')} {uid[:5]}",
               qcv_uid=uid)

    append = bool(source.customProperty(_TRIAL_LAYER_PROPERTY, False))
    if append:
        target = source
    else:
        path, _ = QFileDialog.getSaveFileName(owner, tr('Create GeoPackage for viewpoint trials'),
                                              '', 'GeoPackage (*.gpkg)')
        if not path:
            return
        if not path.lower().endswith('.gpkg'):
            path += '.gpkg'
        if os.path.exists(path):
            _camera_set_status(owner, 'Choose a new GeoPackage for the trials.', '#b36b00')
            return
        fields = QgsFields()
        for name, field_type, length, precision, _ in QCV_CAMERA_FIELDS:
            field = QgsField(name, field_type)
            field.setLength(length)
            field.setPrecision(precision)
            fields.append(field)
        target = QgsMemoryProviderUtils.createMemoryLayer(
            tr('Viewpoint trials'), fields, source.wkbType(), source.crs())

    trial = QgsFeature(target.fields())
    trial.setGeometry(feature.geometry())
    for name, value in ref.items():
        if target.fields().indexFromName(name) >= 0:
            trial[name] = value
    if not _save_feature_edit(target, 'Duplicate viewpoint as trial', lambda: target.addFeature(trial)):
        _camera_set_status(owner, 'Unable to create viewpoint trial.', '#b33')
        return

    if not append:
        options = QgsVectorFileWriter.SaveVectorOptions()
        options.driverName = 'GPKG'
        options.layerName = 'qcalview_trials'
        result = QgsVectorFileWriter.writeAsVectorFormatV3(target, path, project.transformContext(), options)
        if result[0] != QgsVectorFileWriter.NoError:
            message = tr('Unable to write trial GeoPackage. %1').replace('%1', result[1])
            _camera_set_status(owner, message, '#b33')
            return
        target = QgsVectorLayer(f'{path}|layername=qcalview_trials', tr('Viewpoint trials'), 'ogr')
        if not target.isValid():
            _camera_set_status(owner, 'Unable to open the trial GeoPackage.', '#b33')
            return
        target.setCustomProperty(_TRIAL_LAYER_PROPERTY, True)
        project.addMapLayer(target)
    saved_trial = next((f for f in target.getFeatures() if f['qcv_uid'] == uid), None)
    if saved_trial is None:
        _camera_set_status(owner, 'Unable to find the newly created trial.', '#b33')
        return
    owner.cmb_camera.setLayer(target)
    for combo, field in ((owner.cmb_cam_id_field, 'qcv_id'), (owner.cmb_cam_label_field, ''),
                         (owner.cmb_cam_order_field, 'qcv_id'), (owner.cmb_cam_image_field, 'qcv_img')):
        combo.setCurrentText(field)
    fid = saved_trial.id()
    key = _camera_visual_state_key(owner, fid)
    if key:
        visual['pdv_uid'] = _camera_pdv_identity(owner, fid)
        visual['theme_overrides'] = {visual.pop('theme_scope'): visual.pop('theme_override')}
        project.writeEntry('QCALVIEW', key, json.dumps(visual, ensure_ascii=False))
        project.setDirty(True)
    _camera_select_combo_feature_by_fid(owner, fid, autoload=True)


def move_trial_on_map(owner):
    layer = _camera_layer(owner)
    feature = _camera_current_feature(owner)
    if layer is None or feature is None or not layer.customProperty(_TRIAL_LAYER_PROPERTY, False):
        _camera_set_status(owner, 'Choose a viewpoint trial before moving it.', '#b36b00')
        return
    canvas = owner.iface.mapCanvas()
    fid = feature.id()
    old_tool = canvas.mapTool()
    tool = QgsMapToolEmitPoint(canvas)
    owner._qcv_trial_map_tool = tool

    def move(point, button):
        if button != tool_button:
            canvas.unsetMapTool(tool)
            return
        canvas.unsetMapTool(tool)
        if old_tool is not None:
            canvas.setMapTool(old_tool)
        if _camera_layer(owner) is not layer or layer.getFeature(fid).isValid() is False:
            return
        crs = canvas.mapSettings().destinationCrs()
        target = QgsCoordinateTransform(crs, layer.crs(), QgsProject.instance()).transform(point)
        geometry = QgsGeometry(layer.getFeature(fid).geometry())
        original = geometry.asPoint()
        geometry.translate(target.x() - original.x(), target.y() - original.y())
        ok = _save_feature_edit(layer, 'Move trial on the map', lambda: layer.changeGeometry(fid, geometry))
        if ok:
            _camera_load_current_feature(owner, auto=True)
        else:
            _camera_set_status(owner, 'Unable to move the viewpoint trial.', '#b33')

    from qgis.PyQt.QtCore import Qt
    tool_button = Qt.MouseButton.LeftButton if hasattr(Qt, 'MouseButton') else Qt.LeftButton
    tool.canvasClicked.connect(move)
    canvas.setMapTool(tool)
    _camera_set_status(owner, 'Click the new trial position on the map.', '#386a8e')
