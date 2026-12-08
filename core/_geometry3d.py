


from __future__ import annotations
import math
import numpy as np

ALTITUDE_MODES = ('terrain', 'geometry_z', 'relative_z', 'attribute_z', 'absolute_z_value')
EXTRUSION_MODES = ('up', 'down', 'signed', 'to_ground', 'none')


def native_z_parts(geometry, xy_parts, *, point_group=False, tolerance=1e-5):



    missing = [None for _ in xy_parts]
    if not xy_parts:
        return missing
    try:
        native = geometry.constGet()
        if not native.is3D():
            return missing
        sequence = native.coordinateSequence()
        all_rings = []
        for part in sequence:
            for ring in part[:1]:
                if ring:
                    all_rings.append(ring)
        if point_group:
            all_rings = [[pt for ring in all_rings for pt in ring]]
        if len(all_rings) != len(xy_parts):
            return missing
        out = []
        for xy, vertices in zip(xy_parts, all_rings):
            src = np.asarray(xy, dtype=np.float64)
            if len(vertices) != src.shape[0]:
                return missing
            z = np.array([float(pt.z()) for pt in vertices], dtype=np.float64)
            if not np.isfinite(z).all():
                return missing
            for i, pt in enumerate(vertices):
                dx = float(pt.x()) - float(src[i, 0])
                dy = float(pt.y()) - float(src[i, 1])
                if abs(dx) > tolerance or abs(dy) > tolerance:
                    return missing
            out.append(z)
        return out
    except (AttributeError, RuntimeError, TypeError, ValueError, IndexError):
        return missing


def absolute_field_value(feature, field):
    if not field:
        raise ValueError('Champ Z absolu non défini')
    try:
        value = float(feature[field])
    except (TypeError, ValueError, KeyError, AttributeError) as exc:
        raise ValueError('Valeur du champ Z absente/invalide') from exc
    if not math.isfinite(value):
        raise ValueError('Altitude du champ Z non finie')
    return value


def altitude_profiles(ground, *, altitude_mode='terrain', extrusion_mode='up',
                      native_z=None, attribute_z=None, height=0.0, extrude=True,
                      z_scale=1.0, z_offset=0.0):



    g = np.asarray(ground, dtype=np.float64).reshape(-1)
    if g.size == 0 or not np.isfinite(g).all():
        raise ValueError('Altitudes MNT manquantes/non finies')
    if altitude_mode not in ALTITUDE_MODES:
        raise ValueError('Mode altitude non reconnu')
    if extrusion_mode not in EXTRUSION_MODES:
        raise ValueError('Mode extrusion non reconnu')
    if altitude_mode in ('geometry_z', 'relative_z'):
        if native_z is None:
            raise ValueError('Géométrie sans Z natif valide')
        n = np.asarray(native_z, dtype=np.float64).reshape(-1)
        if n.shape != g.shape or not np.isfinite(n).all():
            raise ValueError('Nombre de Z différent des sommets XY, ou Z non fini')
        n = n * float(z_scale)
        origin = n if altitude_mode == 'geometry_z' else g + n
    elif altitude_mode == 'attribute_z':
        if attribute_z is None or not math.isfinite(float(attribute_z)):
            raise ValueError('Champ Z absolu invalide')
        origin = np.full_like(g, float(attribute_z))
    elif altitude_mode == 'absolute_z_value':
        origin = np.zeros_like(g)
    else:
        origin = g.copy()
    off = float(z_offset)
    if not math.isfinite(off):
        raise ValueError('Décalage Z non fini')
    origin += off
    h = float(height)
    if extrusion_mode == 'signed':
        extrusion_mode = 'down' if h < 0 else 'up'
        h = abs(h)
    if not math.isfinite(h) or h < 0.0:
        raise ValueError('Hauteur d’extrusion négative ou non finie')
    if not extrude or extrusion_mode == 'none' or (h <= 0 and extrusion_mode != 'to_ground'):
        return origin, None
    if extrusion_mode == 'up':
        return origin, origin + h
    if extrusion_mode == 'down':
        return origin - h, origin
    if extrusion_mode == 'to_ground':
        if altitude_mode == 'terrain':
            return origin, None

        lower = np.minimum(origin, g)
        return lower, origin
    raise AssertionError(extrusion_mode)


def feature_z_values(parts, index):
    try:
        value = parts[index]
        return None if value is None else np.asarray(value, dtype=np.float64)
    except (IndexError, TypeError, KeyError):
        return None
