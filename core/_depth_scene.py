


import math
import numpy as np
from ..projector import build_camera_context
from ._wireframe_screen import terrain_first_intersections, _pixel_world_directions, wireframe_rgba


def first_hit_depth(horizontal_depth, ctx, *, offset_x=0, offset_y=0):

    d = np.asarray(horizontal_depth, dtype=np.float32)
    if d.ndim != 2:
        raise ValueError('Expected (height,width) horizontal depth')
    az, el = _pixel_world_directions(ctx, d.shape[1], d.shape[0], offset_x, offset_y)
    cos_el = np.cos(el)
    safe = np.isfinite(d) & (d > 0) & (cos_el > 1.e-6)
    radial = np.full(d.shape, np.inf, dtype=np.float32)
    np.divide(d, cos_el, out=radial, where=safe)
    if str(ctx['proj']).upper() == 'PINHOLE':
        fw = np.asarray(ctx['f'], dtype=np.float64)
        rt = np.asarray(ctx['r'], dtype=np.float64)
        up = np.asarray(ctx['u'], dtype=np.float64)
        W, H = float(ctx['width']), float(ctx['height'])
        hf = math.radians(float(ctx['HFOV']))
        vf = math.radians(float(ctx['VFOV']))

        xx = (np.arange(d.shape[1], dtype=np.float64) + .5 + offset_x - W/2.) * (2.*math.tan(hf/2.)/W)
        yy = (H/2. - np.arange(d.shape[0], dtype=np.float64) - .5 - offset_y) * (2.*math.tan(vf/2.)/H)
        factor = 1. / np.sqrt(1. + yy[:, None]**2 + xx[None, :]**2)
        radial *= factor.astype(np.float32)
    radial[~safe] = np.inf
    return radial


def scene_terrain_hits(cam_xy, cam_z, proj, width, height, yaw, pitch, roll,
                       hfov, vfov, is360, maxdist, detail_step, sampler,
                       *, curvature_enabled=True, earth_radius=6370000.0,
                       want_wireframe=False, want_xy=False, wire_step=10., wire_color=(255,255,0,160),
                       wire_width=1, wire_dashed=False, wire_mode=0):



    W,H=int(width),int(height)
    if W < 2 or H < 2 or W*H > 55_000_000:
        raise ValueError('Depth scene dimensions exceed resource policy')
    proj = ('EQUIRECT' if str(proj).upper() == 'EQUIRECTANGULAR' else proj)
    ctx = build_camera_context(cam_xy, cam_z, proj, W, H, yaw, pitch, roll,
                               hfov, vfov, is360)
    depth = np.full((H,W), np.inf, dtype=np.float32)
    keep_xy = bool(want_wireframe or want_xy)

    xhit = np.full((H,W),np.nan,dtype=np.float32) if keep_xy else None
    yhit = np.full((H,W),np.nan,dtype=np.float32) if keep_xy else None
    wire = None
    from collections import OrderedDict
    for x0 in range(0, W, 800):
        profiles = OrderedDict()
        for y0 in range(0, H, 480):
            tw,th=min(800,W-x0),min(480,H-y0)
            x,y,d=terrain_first_intersections(
                cam_xy,cam_z,proj,tw,th,yaw,pitch,roll,hfov,vfov,is360,
                maxdist,detail_step,sampler,curvature_enabled=curvature_enabled,
                earth_radius=earth_radius,full_width=W,full_height=H,
                offset_x=x0,offset_y=y0,profile_cache=profiles)
            depth[y0:y0+th,x0:x0+tw]=first_hit_depth(
                d,ctx,offset_x=x0,offset_y=y0)
            if keep_xy:
                xhit[y0:y0+th,x0:x0+tw]=x
                yhit[y0:y0+th,x0:x0+tw]=y
        profiles.clear()
    if want_wireframe:
        wire = terrain_grid(depth, xhit, yhit, cam_xy, wire_step,
                            hfov, vfov, wire_color, wire_width, wire_dashed, is360)
    return depth, xhit, yhit, wire


def sample_texture_on_hits(tex_rgba, cam_xy, xhit, yhit, extent, *, visible=None):

    out = np.zeros((*xhit.shape,4),dtype=np.uint8)
    tex = np.asarray(tex_rgba)
    if tex.ndim!=3 or tex.shape[-1]!=4:
        raise ValueError('RGBA texture required')
    xmin,ymin,xmax,ymax=map(float,extent)
    if xmax<=xmin or ymax<=ymin:
        raise ValueError('Invalid drape rectangle')
    sh,sw=xhit.shape; th,tw=tex.shape[:2]
    for y0 in range(0,sh,192):
        y1=min(sh,y0+192)
        xx=xhit[y0:y1]; yy=yhit[y0:y1]
        uu=(float(cam_xy[0])+xx-xmin)/(xmax-xmin)
        vv=(ymax-float(cam_xy[1])-yy)/(ymax-ymin)
        valid=np.isfinite(uu)&np.isfinite(vv)&(uu>=0)&(uu<=1)&(vv>=0)&(vv<=1)
        if visible is not None:
            valid &= visible[y0:y1]
        if not np.any(valid):continue

        tx=np.clip(np.rint(np.nan_to_num(uu,nan=-1)*max(0,tw-1)),0,tw-1).astype(np.int32)
        ty=np.clip(np.rint(np.nan_to_num(vv,nan=-1)*max(0,th-1)),0,th-1).astype(np.int32)
        tile=out[y0:y1]; tile[valid]=tex[ty[valid],tx[valid]]
    return out


def over_rgba(background, foreground):

    bg=np.asarray(background); fg=np.asarray(foreground)
    if bg.shape!=fg.shape or bg.dtype!=np.uint8 or fg.dtype!=np.uint8:
        raise ValueError('Expected matching uint8 RGBA images')
    for y0 in range(0,bg.shape[0],192):
        a=fg[y0:y0+192]
        b=bg[y0:y0+192]
        mask=a[...,3]!=0
        if not np.any(mask):continue
        af=a[mask,3].astype(np.float32)/255.
        ab=b[mask,3].astype(np.float32)/255.
        ao=af+ab*(1.-af)
        rgb=((a[mask,:3].astype(np.float32)*af[:,None]+b[mask,:3].astype(np.float32)*ab[:,None]*(1.-af[:,None]))
             /np.maximum(ao[:,None],1.e-8))
        b[mask,:3]=np.rint(np.clip(rgb,0,255)).astype(np.uint8)
        b[mask,3]=np.rint(np.clip(ao*255,0,255)).astype(np.uint8)
    return bg


def terrain_grid(depth, x, y, cam_xy, spacing, hfov, vfov,
                 color, width, dashed, wrap):
    """Render a continuous grid using one-pixel halos for screen derivatives."""
    height, columns = depth.shape
    out = np.empty((height, columns, 4), dtype=np.uint8)
    for y0 in range(0, height, 480):
        y1 = min(height, y0 + 480)
        top, bottom = max(0, y0 - 1), min(height, y1 + 1)
        for x0 in range(0, columns, 800):
            x1 = min(columns, x0 + 800)
            left = x0 - 1 if wrap else max(0, x0 - 1)
            right = x1 + 1 if wrap else min(columns, x1 + 1)
            if left < 0 or right > columns:
                indices = np.arange(left, right) % columns
                inputs = [a[top:bottom, indices] for a in (x, y)]
            else:
                inputs = [a[top:bottom, left:right] for a in (x, y)]
            rgba = wireframe_rgba(*inputs, np.hypot(*inputs), cam_xy, spacing, hfov, vfov, color,
                                  pen_width=width, dashed=dashed,
                                  full_width=columns, full_height=height,
                                  offset_x=left, offset_y=top)
            out[y0:y1, x0:x1] = rgba[y0-top:y1-top, x0-left:x1-left]
    return out


def terrain_outline(depth, show_breaks, angle, width, dashed, wrap, angular_pixel):
    """Trace the terrain/sky boundary and the visible sides of depth breaks."""
    valid = np.isfinite(depth)
    height, columns = depth.shape
    terrain = np.any(valid, axis=0)
    first = np.argmax(valid, axis=0)
    edges = np.zeros_like(valid)
    sky_boundary = terrain & (first > 0)
    edges[first[sky_boundary], np.flatnonzero(sky_boundary)] = True
    # Bridge rounding gaps on the same contour. A jump to a different
    # skyline segment (or the edge of a DEM tile) is left disconnected.
    rises = np.roll(first, -1) - first
    close = terrain & np.roll(terrain, -1) & (np.abs(rises) == 2)
    if not wrap:
        close[-1] = False
    left = np.flatnonzero(close)
    right = (left + 1) % columns
    cols = np.where(rises[left] > 0, left, right)
    rows = first[cols] + 1
    edges[rows, cols] |= valid[rows, cols]

    if show_breaks:
        breaks = _visible_relief_breaks(depth, valid, angle, angular_pixel)
        # A real break is traced across neighboring scanlines. A one-column
        # spike from the azimuth quantisation has no such support.
        supported = np.zeros_like(breaks)
        for delta in (-1, 0, 1):
            y0, y1 = max(0, -delta), min(height, height - delta)
            candidates = breaks[y0 + delta:y1 + delta]
            supported[y0:y1, 1:] |= candidates[:, :-1]
            supported[y0:y1, :-1] |= candidates[:, 1:]
            if wrap:
                supported[y0:y1, 0] |= candidates[:, -1]
                supported[y0:y1, -1] |= candidates[:, 0]
        edges |= breaks & supported
    if dashed:
        rows, cols = np.ogrid[:height, :columns]
        edges &= ((rows + cols) % 16) < 10

    if width > 1:
        radius = width // 2
        widened = edges.copy()
        for n in range(1, radius + 1):
            widened[n:, :] |= edges[:-n, :]
            widened[:-n, :] |= edges[n:, :]
            if wrap:
                widened |= np.roll(edges, n, axis=1) | np.roll(edges, -n, axis=1)
            else:
                widened[:, n:] |= edges[:, :-n]
                widened[:, :-n] |= edges[:, n:]
        return widened
    return edges


def _visible_relief_breaks(depth, valid, angle, angular_pixel):
    """Find the nearer lips of depth discontinuities along elevation."""
    height, _ = depth.shape
    breaks = np.zeros_like(valid)
    min_prominence = math.tan(math.radians(angle))
    for start in range(1, height - 2, 192):
        stop = min(height - 2, start + 192)
        a, b = depth[start - 1:stop - 1], depth[start:stop]
        c, d = depth[start + 1:stop + 1], depth[start + 2:stop + 2]
        # Sky and nodata cannot provide the continuation of a ground surface.
        has_ground = (valid[start - 1:stop - 1] & valid[start:stop]
                      & valid[start + 1:stop + 1] & valid[start + 2:stop + 2])
        with np.errstate(invalid='ignore'):
            prior = np.maximum(np.abs(b - a), np.abs(d - c))
            threshold = np.maximum(.15, np.minimum(b, c) * angular_pixel * min_prominence)
            found = has_ground & (np.abs(c - b) > 2.5 * prior + threshold)
        breaks[start:stop] |= found & (b < c)
        breaks[start + 1:stop + 1] |= found & (c < b)
    return breaks
