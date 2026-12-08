


from __future__ import annotations
import logging
import math

VERTICAL_MODE_KEY = 'vertical_reference_mode'
VERTICAL_CRS_KEY = 'vertical_reference_authid'


def camera_z(terrain_z, entered_z, absolute=False):

    z = float(entered_z)
    if not math.isfinite(z):
        raise ValueError('Camera altitude is not finite')
    if absolute:
        return z
    g = float(terrain_z)
    if not math.isfinite(g):
        raise ValueError('Ground elevation is not finite')
    return g + z


def _vertical_component(crs):

    if crs is None or not crs.isValid():
        return None

    try:
        from qgis.core import Qgis
        if crs.type() == Qgis.CrsType.Vertical:
            return crs
    except (AttributeError, TypeError):
        logging.getLogger(__name__).debug('Ignored recoverable exception', exc_info=True)
    try:
        component = crs.verticalCrs()
        if component is not None and component.isValid():
            return component
    except (AttributeError, TypeError):
        logging.getLogger(__name__).debug('Ignored recoverable exception', exc_info=True)
    return None


def configured_vertical_crs(project):

    from qgis.core import QgsCoordinateReferenceSystem
    mode = str(project.readEntry('QCALVIEW', VERTICAL_MODE_KEY, 'project')[0] or 'project')
    if mode == 'custom':
        ident = str(project.readEntry('QCALVIEW', VERTICAL_CRS_KEY, '')[0] or '').strip()
        return _vertical_component(QgsCoordinateReferenceSystem(ident)), 'custom'
    try:
        return _vertical_component(project.verticalCrs()), 'project'
    except AttributeError:
        return None, 'project'


def raster_vertical_crs(layer):

    if layer is None or not layer.isValid():
        return None
    try:
        explicit = layer.verticalCrs()
        component = _vertical_component(explicit)
        if component is not None:
            return component
    except AttributeError:
        logging.getLogger(__name__).debug('Ignored recoverable exception', exc_info=True)
    try:
        return _vertical_component(layer.crs())
    except (AttributeError, TypeError):
        return None


def vertical_comparison(camera_vertical_crs, dem_vertical_crs):

    if camera_vertical_crs is None or dem_vertical_crs is None:
        return 'unknown'
    try:
        if camera_vertical_crs == dem_vertical_crs:
            return 'compatible'
        ca = camera_vertical_crs.authid()
        da = dem_vertical_crs.authid()
        if ca and da and str(ca).upper() == str(da).upper():
            return 'compatible'
        return 'mismatch'
    except (AttributeError, TypeError):
        return 'unknown'
