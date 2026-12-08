


import math


def intersect_ground(x0, y0, camera_z, azimuth_deg, pitch_deg, sample,
                     max_distance=5000.0, step=2.0, iterations=16):



    values = (x0, y0, camera_z, azimuth_deg, pitch_deg, max_distance, step)
    if not all(math.isfinite(float(v)) for v in values):
        raise ValueError('Non-finite ray or sampling parameter')
    if max_distance <= 0 or not (0.5 <= step <= 100.0):
        raise ValueError('Invalid distance or sampling step')
    if max_distance / step > 30000:
        raise ValueError('Too many terrain samples: increase sampling step or reduce range')
    a = math.radians(azimuth_deg)
    p = math.radians(pitch_deg)
    if pitch_deg >= 89.99:
        return None
    if pitch_deg <= -89.99:
        z = sample(float(x0), float(y0))
        return (float(x0), float(y0), float(z), 0.0) if z is not None and float(z) < camera_z else None
    slope = math.tan(p)
    dx, dy = math.sin(a), math.cos(a)
    prev_d = None

    z0 = sample(float(x0), float(y0))
    if z0 is None or not math.isfinite(float(z0)) or z0 >= camera_z:
        return None
    prev_d = 0.0

    def check(d):
        x, y = x0 + d * dx, y0 + d * dy
        z = sample(float(x), float(y))
        if z is None or not math.isfinite(float(z)):
            return None
        return (float(x), float(y), float(z), float(camera_z + slope * d - z))

    count = int(math.ceil(max_distance / step))
    for i in range(1, count + 1):
        distance = min(max_distance, i * step)
        found = check(distance)
        if found is None:
            prev_d = None
            continue
        if found[3] <= 0.0:
            if prev_d is None:

                return None
            low, high = prev_d, distance

            for _ in range(iterations):
                mid = (low + high) / 2.0
                mid_sample = check(mid)
                if mid_sample is None:
                    return None
                if mid_sample[3] <= 0.0:
                    high = mid
                    found = mid_sample
                else:
                    low = mid
            return (found[0], found[1], found[2], high)
        prev_d = distance
    return None


def planar_centroid(points):

    if not points:
        return None
    if len(points) < 3:
        return (sum(p[0] for p in points) / len(points),
                sum(p[1] for p in points) / len(points))
    signed2, cx, cy = 0.0, 0.0, 0.0
    for (x, y), (xx, yy) in zip(points, points[1:] + points[:1]):
        cross = x * yy - xx * y
        signed2 += cross
        cx += (x + xx) * cross
        cy += (y + yy) * cross
    if abs(signed2) < 1.0e-8:
        return (sum(p[0] for p in points) / len(points),
                sum(p[1] for p in points) / len(points))
    return cx / (3.0 * signed2), cy / (3.0 * signed2)


def split_pano_path(uv, full_width, is360, closed=False):

    if not uv:
        return []
    points = [(float(x), float(y)) for x, y in uv]
    if closed and len(points) > 2:
        points.append(points[0])
    chunks, current = [], [points[0]]
    for old, new in zip(points, points[1:]):
        if is360 and abs(new[0] - old[0]) > float(full_width) / 2.0:
            if len(current) > 1:
                chunks.append(current)
            current = [new]
        else:
            current.append(new)
    if len(current) > 1:
        chunks.append(current)
    return chunks
