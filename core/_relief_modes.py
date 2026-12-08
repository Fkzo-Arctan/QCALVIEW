"""Persisted identifiers for QCALVIEW's five terrain representations."""

MODES = (
    ('none', 'None'),
    ('opaque', 'Opaque'),
    ('wireframe', 'Wireframe'),
    ('edges', 'Edges only'),
    ('skyline', 'Skyline'),
)


def restore_relief(mode, occlusion=None, wire_mode=None):
    """Translate legacy settings while preserving their masking behavior."""
    mode = str(mode or 'none').strip().lower()
    if occlusion is None:
        occlusion = mode != 'none'
    if mode == 'transparent':
        mode = 'none'
    elif mode == 'ridgelines' or (mode == 'wireframe' and str(wire_mode) == '2'):
        mode = 'edges'
    if mode not in dict(MODES):
        mode = 'none'
    return mode, bool(occlusion)
