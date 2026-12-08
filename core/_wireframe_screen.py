


import math
import numpy as np
from ..projector import build_camera_context, _validated_vfov_for_cylindrical


def radial_profile_distances(step, maxdist, angular_rad, max_profiles=5600):



    step = max(0.25, float(step))
    maxdist = float(maxdist)
    angular_rad = max(1e-5, float(angular_rad))
    if not np.isfinite(maxdist) or maxdist <= 0:
        return np.empty(0, dtype=np.float64)

    values = [min(0.5, maxdist)]
    d = float(values[0])


    pixel_rate = max(0.00085, 0.65 * angular_rad)
    while d < maxdist and len(values) < max_profiles:
        stride = max(step, 0.25, d * pixel_rate)
        d = min(maxdist, d + stride)
        values.append(d)
    if values[-1] != maxdist:


        return np.linspace(0.5, maxdist, max_profiles, dtype=np.float64)
    return np.asarray(values, dtype=np.float64)


def _pixel_world_directions(ctx, width, height, offset_x=0, offset_y=0):

    W, H = int(width), int(height)
    Wf, Hf = int(ctx['width']), int(ctx['height'])
    v, u = np.meshgrid(np.arange(H, dtype=np.float64) + .5 + offset_y,
                       np.arange(W, dtype=np.float64) + .5 + offset_x, indexing='ij')
    R = np.asarray(ctx['r']); U = np.asarray(ctx['u']); F = np.asarray(ctx['f'])
    p = ctx['proj']
    if p == 'PINHOLE':
        hf = math.radians(max(1e-5, min(175.0, ctx['HFOV'])))
        vf = math.radians(max(1e-5, min(175.0, ctx['VFOV'])))
        x = (u - Wf / 2) * (2.0 * math.tan(hf / 2.0) / Wf)
        z = (Hf / 2 - v) * (2.0 * math.tan(vf / 2.0) / Hf)
        dx = F[0] + R[0] * x + U[0] * z
        dy = F[1] + R[1] * x + U[1] * z
        dz = F[2] + R[2] * x + U[2] * z
    else:
        hf = math.radians(float(ctx['HFOV']))
        if ctx.get('is360'):
            alpha = (u / Wf * 2.0 - 1.0) * math.pi
        else:
            alpha = (u / Wf - .5) * hf
        if p == 'EQUIRECT':
            if ctx.get('is360'):
                beta = math.pi / 2 - v / Hf * math.pi
            else:
                beta = (.5 - v / Hf) * math.radians(float(ctx['VFOV']))
        else:
            vf = _validated_vfov_for_cylindrical(ctx['VFOV'], ctx['HFOV'], Wf, Hf)
            fy = (Hf / 2) / math.tan(vf / 2)
            beta = np.arctan((Hf / 2 - v) / fy)
        ca = np.cos(alpha) * np.cos(beta)
        sa = np.sin(alpha) * np.cos(beta)
        sb = np.sin(beta)
        dx = F[0] * ca + R[0] * sa + U[0] * sb
        dy = F[1] * ca + R[1] * sa + U[1] * sb
        dz = F[2] * ca + R[2] * sa + U[2] * sb
    az = np.arctan2(dx, dy)
    elev = np.arctan2(dz, np.hypot(dx, dy))
    return az, elev


def terrain_first_intersections(
    cam_xy, cam_z, proj, width, height, yaw, pitch, roll, hfov, vfov,
    is360, maxdist, detail_step, sampler,
    curvature_enabled=True, earth_radius=6370000.0, refraction=0.0,
    full_width=None, full_height=None,
    offset_x=0, offset_y=0, profile_cache=None,
):



    W = int(width); H = int(height)
    if W < 1 or H < 1 or W * H > 16_000_000:
        raise ValueError('Invalid or excessive wireframe image size')
    if not (np.isfinite(maxdist) and 0.0 < maxdist <= 200_000):
        raise ValueError('Invalid wireframe maximum distance')
    full_width = int(full_width or W)
    full_height = int(full_height or H)
    if full_width < W or full_height < H or offset_x < 0 or offset_y < 0 or offset_x + W > full_width or offset_y + H > full_height:
        raise ValueError('Invalid screen tile viewport')
    ctx = build_camera_context(cam_xy, cam_z, proj, full_width, full_height,
                               yaw, pitch, roll, hfov, vfov, is360)
    az, elevation = _pixel_world_directions(ctx, W, H, offset_x, offset_y)


    yaw_rad = math.radians(yaw)
    # Use the same world bearings for all tiles. Quantisation on a full
    # circle also gives the two sides of a 360-degree frame the same basis.
    rel = (az - yaw_rad + math.pi) % (2.0 * math.pi) - math.pi
    angular_step = max(1e-6, math.radians(float(hfov)) / full_width * .7)
    circle_bins = max(1, math.ceil(2.0 * math.pi / angular_step))
    delta = 2.0 * math.pi / circle_bins
    bin_ids = np.rint((yaw_rad + rel).ravel() / delta).astype(np.int64) % circle_bins
    bearings, bin_idx, counts = np.unique(bin_ids, return_inverse=True, return_counts=True)
    n_az = len(bearings)
    sorting = np.argsort(bin_idx, kind='stable')
    edges = np.r_[0, np.cumsum(counts)]
    requested = max(.25, float(detail_step))
    angular_pixel = max(math.radians(float(vfov)) / max(1, full_height),
                        math.radians(float(hfov)) / max(1, full_width))


    distances = radial_profile_distances(requested, maxdist, angular_pixel)
    cx, cy = float(cam_xy[0]), float(cam_xy[1]); cz = float(cam_z)
    depth = np.full(W * H, np.nan, dtype=np.float32)
    targets = elevation.ravel()
    del elevation, rel, bin_idx
    inv_eff_radius = 0.0
    if curvature_enabled:
        effective_radius = float(earth_radius) / max(1e-9, 1.0 - float(refraction))
        inv_eff_radius = 1.0 / effective_radius
    curvature = .5 * distances**2 * inv_eff_radius
    uncached = getattr(sampler, 'batch_terrain', None)
    if not callable(uncached):
        uncached = getattr(sampler, 'batch_uncached', None)
    batched = uncached if callable(uncached) else getattr(sampler, 'batch', None)
    is_batch = callable(batched)


    step = 8
    for first in range(0, n_az, step):
        last = min(first + step, n_az)
        az_world = delta * bearings[first:last]
        sin_az = np.sin(az_world); cos_az = np.cos(az_world)


        cache_keys = [(round(delta, 12), int(bearing)) for bearing in bearings[first:last]]


        if profile_cache is not None:
            for key in cache_keys:
                cached = profile_cache.get(key)
                if cached is None:
                    continue
                if (not isinstance(cached, np.ndarray) or
                        cached.dtype != np.dtype('float32') or
                        cached.shape != distances.shape or
                        not cached.flags.c_contiguous or
                        not cached.flags.owndata):
                    profile_cache.pop(key, None)
        missing = [bi for bi in range(first, last)
                   if edges[bi+1] > edges[bi] and
                   (profile_cache is None or cache_keys[bi-first] not in profile_cache)]
        new_heights = {}
        if missing:
            loc = np.asarray(missing, dtype=np.int64) - first
            points = np.empty((len(missing) * len(distances), 2), dtype=np.float64)
            points[:, 0] = (cx + sin_az[loc, None] * distances[None, :]).ravel()
            points[:, 1] = (cy + cos_az[loc, None] * distances[None, :]).ravel()
            if is_batch:
                zs = np.asarray(batched(points), dtype=np.float64).reshape(len(missing), -1)
                if zs.shape[1] != distances.size:
                    raise ValueError('Raster batch sampler returned wrong number of values')
            else:
                from qgis.core import QgsPointXY
                zp = QgsPointXY(cx, cy)
                zs = np.empty((len(missing), len(distances)), dtype=np.float64)
                for rr in range(len(missing)):
                    for di in range(len(distances)):
                        point = points[rr * len(distances) + di]
                        zp.setX(float(point[0])); zp.setY(float(point[1]))
                        zs[rr, di] = float(sampler(zp))
            zs -= curvature[None, :]
            for index, bi in enumerate(missing):
                new_heights[bi] = zs[index]
                if profile_cache is not None:
                    key = cache_keys[bi-first]
                    profile_cache[key] = np.array(zs[index], dtype=np.float32,
                                                   order='C', copy=True)


                    profile_cache.move_to_end(key)
                    cap = max(16, int((24 * 1024**2) // max(1, distances.size * 4)))
                    if len(profile_cache) > cap:
                        protected = set(cache_keys)
                        for victim in tuple(profile_cache):
                            if len(profile_cache) <= cap:
                                break
                            if victim not in protected:
                                profile_cache.pop(victim, None)
        for bi in range(first, last):
            positions = sorting[edges[bi]: edges[bi + 1]]
            if not positions.size:
                continue
            if bi in new_heights:
                heights = new_heights[bi]
            else:
                key = cache_keys[bi-first]


                heights = profile_cache[key]
                profile_cache.move_to_end(key)
            valid = np.isfinite(heights)
            if valid.sum() < 2:
                continue


            ang = np.arctan2(np.subtract(heights, cz, dtype=np.float64), distances)
            ang[~valid] = -np.inf
            front = np.maximum.accumulate(ang)
            desired = targets[positions]
            where = np.searchsorted(front, desired, side='left')
            hits = (where < distances.size) & np.isfinite(desired)
            if not hits.any():
                continue
            good_pos = positions[hits]
            idx = where[hits]

            idx0 = np.maximum(0, idx - 1)
            sl = np.tan(desired[hits])
            d0 = distances[idx0]; d1 = distances[idx]
            z0 = heights[idx0].astype(np.float64, copy=False)
            z1 = heights[idx].astype(np.float64, copy=False)
            e0 = z0 - cz - sl * d0
            e1 = z1 - cz - sl * d1
            denom = e1 - e0
            tt = np.divide(-e0, denom, out=np.zeros_like(e0), where=(np.abs(denom) > 1e-12))
            tt = np.clip(tt, 0, 1)
            d = np.where(idx == 0, distances[0], d0 + tt * (d1 - d0))

            d[~(valid[idx0] & valid[idx])] = np.nan


            depth[good_pos] = d

    # Profiles share samples in azimuth. Place the intersections on the
    # individual pixel rays so a profile bin cannot become a strip of grid.
    depth = depth.reshape(H, W)
    xhit = np.sin(az).astype(np.float32) * depth
    yhit = np.cos(az).astype(np.float32) * depth
    return xhit, yhit, depth


def _grid_neighbors(depth, visible, pixel_size):
    """Compare gradients only on the same side of a visibility break."""
    def adjacent(a, b, size_a, size_b, valid_a, valid_b):
        with np.errstate(invalid='ignore'):
            limit = np.maximum(.2 * np.minimum(a, b), 6. * np.maximum(size_a, size_b))
            return valid_a & valid_b & (np.abs(b - a) <= limit)

    horiz = adjacent(depth[:, :-1], depth[:, 1:], pixel_size[:, :-1], pixel_size[:, 1:],
                     visible[:, :-1], visible[:, 1:])
    vert = adjacent(depth[:-1, :], depth[1:, :], pixel_size[:-1, :], pixel_size[1:, :],
                    visible[:-1, :], visible[1:, :])
    return horiz, vert


def _screen_footprint(coord, horiz, vert):
    """Estimate the per-pixel grid phase gradient with one-sided fallbacks."""
    def derivative(array, connected):
        diff = np.where(connected, array[:, 1:] - array[:, :-1], 0.)
        value = np.zeros_like(array)
        value[:, :-1] = diff
        value[:, 1:] += diff
        both = connected[:, :-1] & connected[:, 1:]
        value[:, 1:-1] *= np.where(both, .5, 1.)
        return value

    dx = derivative(coord, horiz)
    dy = derivative(coord.T, vert.T).T
    return np.hypot(dx, dy)


def _grid_family_coverage(coord, footprint, origin, spacing, pen_width):
    # A grid line stays anchored in the project CRS as less dense levels
    # fade in, independently for the two directions.
    level = np.clip(np.log2(np.maximum(1., 7. * footprint / spacing)), 0., 20.)
    index = level.astype(np.int8)
    weight = level - index
    low_spacing = spacing * np.exp2(index.astype(np.float32))
    origins = np.asarray([math.fmod(float(origin), spacing * 2.**i)
                          for i in range(22)], dtype=np.float32)
    close = _screen_grid_coverage(coord + origins[index], footprint, low_spacing, pen_width)
    if np.any(weight > 1.e-3):
        far = _screen_grid_coverage(coord + origins[index + 1], footprint,
                                    2. * low_spacing, pen_width)
        close = (1. - weight) * close + weight * far
    return np.where(footprint > .0001, close, 0.)


def _screen_grid_coverage(coord, pixel_gradient, spacing, pen_width):

    spacing = np.asarray(spacing, dtype=np.float32)
    distance = np.abs(np.remainder(coord + .5 * spacing, spacing) - .5 * spacing)
    pixel_distance = distance / np.maximum(.02, pixel_gradient)
    radius = max(.40, min(2.25, .57 * float(pen_width)))
    return np.clip((radius + .48 - pixel_distance) / .96, 0.0, 1.0)


def wireframe_rgba(xhit, yhit, depth, cam_xy, spacing, hfov, vfov, color,
                   pen_width=1, dashed=False, wire_mode=0,
                   full_width=None, full_height=None, offset_x=0, offset_y=0):



    x = np.asarray(xhit, dtype=np.float32)
    y = np.asarray(yhit, dtype=np.float32)
    d = np.asarray(depth, dtype=np.float32)
    if x.shape != y.shape or x.shape != d.shape or x.ndim != 2:
        raise ValueError('Invalid terrain hit map')
    if not all(0 <= int(c) <= 255 for c in color):
        raise ValueError('Invalid color')
    h, w = d.shape
    visible = np.isfinite(d) & np.isfinite(x) & np.isfinite(y) & (d > 0.0)
    result = np.zeros((h, w, 4), dtype=np.uint8)
    if not visible.any():
        return result
    spacing = max(.5, float(spacing))
    angular_pixel = max(math.radians(float(hfov)) / int(full_width or w),
                        math.radians(float(vfov)) / int(full_height or h))
    pixel_size = np.where(visible, d * angular_pixel, 0.)
    horiz, vert = _grid_neighbors(d, visible, pixel_size)
    dx = _screen_footprint(x, horiz, vert)
    dy = _screen_footprint(y, horiz, vert)
    coverage_x = _grid_family_coverage(x, dx, cam_xy[0], spacing, pen_width)
    coverage_y = _grid_family_coverage(y, dy, cam_xy[1], spacing, pen_width)
    alpha = np.maximum(coverage_x, coverage_y)

    if int(wire_mode) == 2:
        edges = np.zeros_like(d)
        if w > 1:
            horizontal = np.abs(np.diff(d, axis=1))
            good = visible[:, 1:] & visible[:, :-1]
            edges[:, 1:] = np.maximum(edges[:, 1:],
                                     np.where(good, horizontal, 0.0))
        if h > 1:
            vertical = np.abs(np.diff(d, axis=0))
            good = visible[1:, :] & visible[:-1, :]
            edges[1:, :] = np.maximum(edges[1:, :],
                                     np.where(good, vertical, 0.0))
        emphasis = np.clip(edges / np.maximum(1.0, 6.0 * pixel_size), 0.0, 1.0)
        alpha *= .75 + .25 * emphasis
    if dashed:
        yy, xx = np.ogrid[:h, :w]
        alpha = np.where(((xx + offset_x + yy + offset_y) % 16) < 10, alpha, 0.0)
    result[:, :, 0] = int(color[0])
    result[:, :, 1] = int(color[1])
    result[:, :, 2] = int(color[2])
    result[:, :, 3] = np.uint8(np.clip(np.where(visible, alpha, 0.0) * int(color[3]), 0, 255))
    return result


def render_wireframe_rgba(*, cam_xy, cam_z, proj, width, height, yaw, pitch,
                          roll, hfov, vfov, is360, maxdist, detail_step, sampler,
                          color, curvature_enabled=True, earth_radius=6370000.0,
                          refraction=0.0, pen_width=1, dashed=False, wire_mode=0,
                          full_width=None, full_height=None,
                          offset_x=0, offset_y=0, profile_cache=None):
    hits = terrain_first_intersections(cam_xy, cam_z, proj, width, height,
                                       yaw, pitch, roll, hfov, vfov, is360,
                                       maxdist, detail_step, sampler,
                                       curvature_enabled, earth_radius, refraction,
                                       full_width=full_width, full_height=full_height,
                                       offset_x=offset_x, offset_y=offset_y,
                                       profile_cache=profile_cache)
    return wireframe_rgba(*hits, cam_xy, detail_step, hfov, vfov, color,
                          pen_width=pen_width, dashed=dashed, wire_mode=wire_mode,
                          full_width=full_width, full_height=full_height,
                          offset_x=offset_x, offset_y=offset_y)

class TileRasterSampler:
    """Optional fast raster lookup for a file-based DEM in the camera CRS.

    GDAL C-level tile reads + vectorised indexing avoid millions of Python
    QgsRasterDataProvider.sample() calls at 1 m. An LRU cache bounds memory to
    ~32 MiB for standard float32 DEMs (128 tiles x 256² samples).

    This must run synchronously on the QGIS GUI thread, never in a Python
    worker, to avoid provider lifetime and Qt-thread problems.
    """
    _qcv_tile_fast = True
    TILE = 256

    def __init__(self, path, fallback_sampler, *, interpolate=False):
        from osgeo import gdal
        from functools import lru_cache
        self._gdal = gdal
        self._ds = gdal.Open(str(path), gdal.GA_ReadOnly)
        if self._ds is None or self._ds.RasterCount < 1:
            raise ValueError('DEM cannot be opened with GDAL')
        gt = self._ds.GetGeoTransform(can_return_null=True)
        if gt is None or abs(gt[2]) > 1e-10 or abs(gt[4]) > 1e-10 or gt[1] <= 0 or gt[5] >= 0:
            raise ValueError('Rotated/unsupported raster geotransform; use QGIS sampler')
        self.gt = gt
        self._band = self._ds.GetRasterBand(1)
        self._nodata = self._band.GetNoDataValue()
        self._scale = self._band.GetScale() or 1.0
        self._offset = self._band.GetOffset() or 0.0
        self._width = int(self._ds.RasterXSize)
        self._height = int(self._ds.RasterYSize)
        self._fallback = fallback_sampler
        self._interpolate = bool(interpolate)

        @lru_cache(maxsize=128)
        def tile(tx, ty):
            ox = int(tx) * self.TILE; oy = int(ty) * self.TILE
            w = min(self.TILE + self._interpolate, self._width - ox)
            h = min(self.TILE + self._interpolate, self._height - oy)
            if w <= 0 or h <= 0:
                return None
            arr = self._band.ReadAsArray(ox, oy, w, h)
            if arr is None:
                return None
            return np.asarray(arr)
        self._tile = tile

    def _valid(self, elevations):
        valid = np.isfinite(elevations)
        if self._nodata is not None:
            valid &= elevations != self._nodata
        return valid

    def batch_uncached(self, points):
        pts = np.asarray(points, dtype=np.float64)
        col = (pts[:, 0] - self.gt[0]) / self.gt[1]
        row = (pts[:, 1] - self.gt[3]) / self.gt[5]
        in_raster = (col >= 0) & (col < self._width) & (row >= 0) & (row < self._height)
        out = np.full(len(col), np.nan, dtype=np.float64)
        ids = np.flatnonzero(in_raster)
        if not ids.size:
            return out
        col, row = col[ids], row[ids]
        nearest_x, nearest_y = col.astype(np.int64), row.astype(np.int64)
        if self._interpolate:
            col = np.clip(col - .5, 0., self._width - 1)
            row = np.clip(row - .5, 0., self._height - 1)
            px, py = col.astype(np.int64), row.astype(np.int64)
        else:
            px, py = nearest_x, nearest_y
        tx, ty = px // self.TILE, py // self.TILE
        tile_id = tx + ty * ((self._width + self.TILE - 1) // self.TILE)
        sorting = np.argsort(tile_id, kind='stable')
        ordered = tile_id[sorting]
        splits = np.r_[0, np.flatnonzero(ordered[1:] != ordered[:-1]) + 1, len(ordered)]
        for i in range(len(splits) - 1):
            loc = sorting[splits[i]:splits[i + 1]]
            tile_x, tile_y = int(tx[loc[0]]), int(ty[loc[0]])
            raster = self._tile(tile_x, tile_y)
            if raster is None:
                continue
            x0, y0 = tile_x * self.TILE, tile_y * self.TILE
            vals = raster[nearest_y[loc] - y0, nearest_x[loc] - x0]
            good = self._valid(vals)
            if self._interpolate:
                x, y = px[loc] - x0, py[loc] - y0
                x1, y1 = np.minimum(x + 1, raster.shape[1] - 1), np.minimum(y + 1, raster.shape[0] - 1)
                fx, fy = col[loc] - px[loc], row[loc] - py[loc]
                z = np.zeros(len(loc), dtype=np.float64)
                supported = good.copy()
                for j, k, weight in ((y, x, (1 - fx) * (1 - fy)), (y, x1, fx * (1 - fy)),
                                     (y1, x, (1 - fx) * fy), (y1, x1, fx * fy)):
                    samples = raster[j, k]
                    valid = self._valid(samples)
                    supported &= valid | (weight == 0.)
                    z += np.where(valid, samples, 0.) * weight
                # Keep the containing cell at the edge of a NoData patch.
                vals = np.where(supported, z, vals)
            out[ids[loc[good]]] = vals[good] * self._scale + self._offset
        return out

    def close(self):
        self._tile.cache_clear()
        self._tile = None
        self._band = None
        self._ds = None


def fast_raster_sampler(dem_layer, cam_crs, fallback, *, interpolate=False):

    try:
        import os
        if dem_layer is None or cam_crs is None:
            return fallback
        if dem_layer.crs() != cam_crs:
            return fallback
        provider = dem_layer.dataProvider()
        ignore_source_nodata = provider.sourceHasNoDataValue(1) and not provider.useSourceNoDataValue(1)
        if provider.userNoDataValues(1) or ignore_source_nodata:
            return fallback
        path = str(dem_layer.source()).split('|', 1)[0]
        if not os.path.isfile(path):
            return fallback
        if not path.lower().endswith(('.tif', '.tiff', '.vrt', '.asc', '.img')):
            return fallback
        return TileRasterSampler(path, fallback, interpolate=interpolate)
    except Exception:

        return fallback
