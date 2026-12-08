"""Validated, per-layer 2.5D height attribute resolution.

This module deliberately does not import QGIS or Qt. It is used by both
projection paths and the user-interface field validator.
"""
import math


def configured_height_field(style, global_field):
    """Return the 2.5D attribute actually configured for this layer."""
    if str(getattr(style, 'geometry_source', 'custom') or 'custom') == 'qgis':
        return ''  # Native QGIS 3D settings own this layer's extrusion.
    specific = str(getattr(style, 'height_field_override', '') or '').strip()
    return specific or str(global_field or '').strip()


def available_height_fields(layer):
    """Return provider field names, or None if the layer is no longer readable."""
    try:
        if layer is None:
            return None
        if hasattr(layer, 'isValid') and not layer.isValid():
            return None
        fields = layer.fields()
        return tuple(str(name) for name in fields.names())
    except (AttributeError, RuntimeError, TypeError, ValueError):
        return None


def height_field_issue(style, global_field, layer=None):
    """Return ('missing', field) for a configured name absent from this layer."""
    field = configured_height_field(style, global_field)
    if not field:
        return None
    if layer is None:
        layer = getattr(style, 'layer', None)
    names = available_height_fields(layer)
    if names is not None and field not in names:
        return ('missing', field)
    return None


def finite_height(value, *, signed=False):
    """Validate a height or, in signed mode, a vertical displacement."""
    if value is None or isinstance(value, bool):
        return None
    try:
        if hasattr(value, 'isNull') and value.isNull():
            return None
        if isinstance(value, str):
            value = value.strip().replace(',', '.')
            if not value:
                return None
        height = float(value)
        if math.isfinite(height) and (signed or height >= 0.0):
            return height
    except (ValueError, TypeError, OverflowError, RuntimeError):
        pass
    return None


def resolve_height(feature, style, global_field, global_default):
    """Return (height, reason, source_field).

    Explicit valid attribute > local default > global default. Missing or
    invalid values *always* use the relevant default, never a Z-coordinate.
    """
    local = finite_height(getattr(style, 'default_height_override', None))
    default = local if local is not None else finite_height(global_default)
    if default is None:
        default = 0.0
    field = configured_height_field(style, global_field)
    if not field:
        return default, 'default', ''
    try:
        names = feature.fields().names()
        if field not in names:
            return default, 'missing', field
        height = finite_height(feature[field], signed=getattr(style, 'extrusion_mode', '') == 'signed')
        if height is None:
            return default, 'invalid', field
        return height, 'attribute', field
    except (AttributeError, KeyError, IndexError, ValueError, RuntimeError, TypeError):
        return default, 'invalid', field
