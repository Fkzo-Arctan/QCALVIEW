


from __future__ import annotations

import copy
import math


def _call(obj, key, fallback=None):
    try:
        fn = getattr(obj, key, None)
        return fn() if callable(fn) else fallback
    except (AttributeError, RuntimeError, TypeError):
        return fallback


def _float(value, fallback=0.0):
    try:
        x = float(value)
        return x if math.isfinite(x) else float(fallback)
    except (ValueError, TypeError, OverflowError):
        return float(fallback)


def _enum_name(value):
    if value is None:
        return ''
    try:
        return str(value.name).rsplit('.', 1)[-1].lower()
    except (AttributeError, TypeError):
        return str(value).rsplit('.', 1)[-1].lower()


def _clamping(value):
    name = _enum_name(value)
    if 'absolute' in name:
        return 'geometry_z'
    if 'relative' in name:
        return 'relative_z'
    if 'terrain' in name:
        return 'terrain'

    try:
        return {0:'geometry_z', 1:'relative_z', 2:'terrain'}[int(value)]
    except (KeyError, TypeError, ValueError):
        raise ValueError('QGIS: unknown altitude clamping: %r' % (value,))


def _binding(value):
    name = _enum_name(value)
    if 'centroid' in name:
        return 'centroid'
    if 'vertex' in name:
        return 'vertex'
    try:
        return {0:'vertex', 1:'centroid'}[int(value)]
    except (KeyError, TypeError, ValueError):
        return 'vertex'


def _enum_property(owner, name):

    if owner is None:
        return None
    cls = owner if isinstance(owner, type) else type(owner)
    for obj in (getattr(cls, 'Property', None), getattr(owner, 'Property', None), cls):
        if obj is None:
            continue
        for attr in (name, 'Property' + name):
            key = getattr(obj, attr, None)
            if key is not None:
                return key
    return None


def _active_property(collection, enum):
    if enum is None or collection is None:
        return None
    prop = collection.property(enum)
    return prop if prop is not None and prop.isActive() else None


def _property(collection, enum, layer, feature, default):
    if enum is None or collection is None:
        return _float(default)
    try:
        prop = _active_property(collection, enum)
        if prop is None:
            return _float(default)
        from qgis.core import QgsProject, QgsExpressionContext, QgsExpressionContextUtils
        context = QgsExpressionContext()
        if hasattr(QgsExpressionContextUtils, 'globalProjectLayerScopes'):
            context.appendScopes(QgsExpressionContextUtils.globalProjectLayerScopes(layer))
        else:
            context.appendScope(QgsExpressionContextUtils.globalScope())
            context.appendScope(QgsExpressionContextUtils.projectScope(QgsProject.instance()))
            context.appendScope(QgsExpressionContextUtils.layerScope(layer))
        if feature is not None:
            context.setFeature(feature)
        value, ok = prop.valueAsDouble(context, float(default))
        if not ok or not math.isfinite(float(value)):
            raise ValueError('invalid data-defined 3D property')
        return float(value)
    except Exception as exc:


        raise ValueError('QGIS data-defined 3D property: %s' % exc) from exc


def _vertical_id(obj):
    crs = _call(obj, 'verticalCrs')
    if crs is None:
        crs = _call(obj, 'crs')
        try:
            if crs is not None and not bool(crs.isVertical()):
                return ''
        except (AttributeError, TypeError, RuntimeError):
            return ''
    return str(_call(crs, 'authid', '') or '')


def _scene_symbol(layer):
    renderer = _call(layer, 'renderer3D')
    symbol = _call(renderer, 'symbol')
    if symbol is None:
        return None
    symbol_type = _call(symbol, 'type', '')


    if str(symbol_type).lower() not in ('polygon', 'line'):
        return None
    return symbol


def read_layer_spec(layer, feature=None):



    elev = _call(layer, 'elevationProperties')
    if elev is None:
        raise ValueError('Layer has no elevationProperties()')
    symbol = _scene_symbol(layer)
    has_z = False
    try:
        from qgis.core import QgsWkbTypes
        has_z = bool(QgsWkbTypes.hasZ(layer.wkbType()))
    except (ImportError, AttributeError, RuntimeError, TypeError):
        pass
    source = 'QGIS Vue 3D' if symbol is not None else 'QGIS Élévation'
    clamp = _clamping(_call(symbol, 'altitudeClamping') if symbol is not None else _call(elev, 'clamping'))
    binding = _binding(_call(symbol, 'altitudeBinding') if symbol is not None else _call(elev, 'binding'))
    z_scale = _float(_call(elev, 'zScale', 1.0), 1.0)
    z_offset = _float(_call(elev, 'zOffset', 0.0), 0.0)
    elevation_extrusion = bool(_call(elev, 'extrusionEnabled', False))
    elevation_height = _float(_call(elev, 'extrusionHeight', 0.0)) if elevation_extrusion else 0.0
    height = elevation_height
    if symbol is not None:

        height = _float(_call(symbol, 'extrusionHeight', 0.0))

        z_offset += _float(_call(symbol, 'height', 0.0))
        z_offset += _float(_call(symbol, 'offset', 0.0))

    extrusion_source = symbol if symbol is not None else elev
    extrusion_key = _enum_property(extrusion_source, 'ExtrusionHeight')
    dynamic_height = (symbol is not None or elevation_extrusion) and _active_property(
        _call(extrusion_source, 'dataDefinedProperties'), extrusion_key) is not None

    if clamp == 'geometry_z' and not has_z:
        clamp = 'absolute_z_value'
    warnings = []
    if symbol is None and _call(layer, 'renderer3D') is not None:
        warnings.append('3D symbol not fully supported; using QGIS Élévation values')
    if has_z and _vertical_id(layer) == '':
        warnings.append('Native Z datum not explicitly identified; no vertical transformation')
    return {
        'source': source, 'layer_id': str(_call(layer, 'id', '')),
        'layer_name': str(_call(layer, 'name', '')),
        'altitude_mode': clamp, 'binding': binding,
        'z_scale': z_scale, 'z_offset': z_offset,
        'extrusion_mode': 'up' if height > 0.0 else ('down' if height < 0.0 else 'none'),
        'extrusion_enabled': height != 0.0 or dynamic_height,
        'extrusion_is_dynamic': dynamic_height,
        'extrusion_height': height,
        'vertical_crs': _vertical_id(layer),
        'has_native_z': has_z,
        'warnings': warnings,
        '_symbol': symbol, '_elevation': elev,
    }


def resolve_feature_spec(layer, feature=None):

    s = read_layer_spec(layer, feature)
    elev, symbol = s.pop('_elevation'), s.pop('_symbol')
    coll = _call(elev, 'dataDefinedProperties')
    z_prop = _enum_property(elev, 'ZOffset')
    ext_prop = _enum_property(elev, 'ExtrusionHeight')
    if coll is not None:

        offset = _property(coll, z_prop, layer, feature, _call(elev, 'zOffset', 0.0))
        if symbol is not None:
            offset += _float(_call(symbol, 'height', 0.0)) + _float(_call(symbol, 'offset', 0.0))
        s['z_offset'] = offset
        if symbol is None and bool(_call(elev, 'extrusionEnabled', False)):
            s['extrusion_height'] = _property(coll, ext_prop, layer, feature, s['extrusion_height'])
    if symbol is not None:
        ddc = _call(symbol, 'dataDefinedProperties')
        if ddc is not None:
            # Use the enum exposed by the symbol's inherited API on both QGIS versions.
            key = _enum_property(symbol, 'ExtrusionHeight')
            z_key = _enum_property(symbol, 'Height')
            s['extrusion_height'] = _property(ddc, key, layer, feature, s['extrusion_height'])
            base_z = _float(_call(symbol, 'height', 0.0))
            s['z_offset'] += _property(ddc, z_key, layer, feature, base_z) - base_z
    h = s['extrusion_height']
    if not math.isfinite(float(h)):
        raise ValueError('Invalid QGIS extrusion height')
    s['extrusion_enabled'] = h != 0
    s['extrusion_mode'] = 'up' if h > 0 else ('down' if h < 0 else 'none')
    return s


def _camera_vertical_authid():

    try:
        from qgis.core import QgsProject, QgsCoordinateReferenceSystem
        project=QgsProject.instance()
        mode=project.readEntry('QCALVIEW','vertical_reference_mode','project')[0]
        if str(mode)=='custom':
            ident=str(project.readEntry('QCALVIEW','vertical_reference_authid','')[0] or '')
            return ident if ident else ''
        return _vertical_id(project)
    except (ImportError, AttributeError, RuntimeError, TypeError, ValueError):
        return ''


def validate_vertical_or_raise(layer):
    layer_id=_vertical_id(layer)
    camera_id=_camera_vertical_authid()
    if layer_id and camera_id and layer_id.upper()!=camera_id.upper():
        raise ValueError('Vertical CRS mismatch: layer %s / QCALVIEW camera %s. '
                         'No automatic Z transformation is applied.' % (layer_id,camera_id))
    return vertical_diagnostics(layer,camera_id)


def apply_qgis_geometry_style(style, feature=None):

    if style is None or getattr(style, 'geometry_source', 'custom') != 'qgis':
        return style


    if bool(getattr(style, 'schematic_enabled', False)):
        return style
    layer = getattr(style, 'layer', None)
    if layer is None:
        return style
    validate_vertical_or_raise(layer)
    spec = resolve_feature_spec(layer, feature)
    result = copy.copy(style)
    result.altitude_mode = spec['altitude_mode']
    result.extrusion_mode = spec['extrusion_mode']
    result.height_field_override = ''
    result.default_height_override = abs(spec['extrusion_height'])
    result.enable_25d = True
    result.qcv_z_scale = spec['z_scale']
    result.qcv_z_offset = spec['z_offset']
    result.qcv_binding = spec['binding']
    result.qcv_geometry_spec = spec
    return result


def style_needs_z(style):
    if style is None:
        return False
    if getattr(style, 'geometry_source', 'custom') != 'qgis':
        return str(getattr(style, 'altitude_mode', 'terrain')) in ('geometry_z','relative_z')
    layer = getattr(style, 'layer', None)
    if layer is None:
        return False
    try:
        return read_layer_spec(layer)['altitude_mode'] in ('geometry_z','relative_z')
    except (RuntimeError, ValueError, AttributeError, TypeError):

        return True


def style_uses_absolute_geometry(style):
    if getattr(style, 'geometry_source', 'custom') != 'qgis':
        return getattr(style, 'altitude_mode', 'terrain') != 'terrain'
    return style_needs_z(style) or (getattr(style, 'geometry_source', '') == 'qgis')


def vertical_diagnostics(layer, camera_vertical='', dem_vertical=''):
    ref = _vertical_id(layer)
    known = {name: value for name, value in (
        ('layer', ref), ('camera', str(camera_vertical or '')),
        ('DEM', str(dem_vertical or '')),
    ) if value}
    if len(set(known.values())) > 1:
        return 'Vertical CRS mismatch: %s; QCALVIEW does not transform native Z.' % known
    if not ref:
        return 'Layer vertical CRS is unknown. Native Z is used without datum conversion.'
    return 'Vertical CRS: %s (native Z; no automatic conversion)' % ref
