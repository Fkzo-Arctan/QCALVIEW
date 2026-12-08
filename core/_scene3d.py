


from __future__ import annotations
import json
import math
from pathlib import Path

SCENE_FORMAT='qcalview.scene3d.v1'


def _xyz(xy, z):
    if xy is None or z is None or len(xy)!=len(z):
        raise ValueError('XY / Z shape mismatch')
    out=[]
    for p,h in zip(xy,z):
        row = [float(p[0]),float(p[1]),float(h)]
        if not all(math.isfinite(v) for v in row):
            raise ValueError('Invalid XYZ in scene')
        out.append(row)
    return out


def resolved_record(*, layer_id, feature_id, crs, vertical_crs,
                    coords_xy, base_z, top_z=None, geometry_kind='polygon',
                    altitude_mode='terrain', extrusion_mode='none',
                    z_scale=1.0, z_offset=0.0, parameter_source='QCALVIEW',
                    binding='vertex'):
    base = _xyz(coords_xy, base_z)
    top = None if top_z is None else _xyz(coords_xy,top_z)
    return {'layer_id':str(layer_id),'feature_id':str(feature_id),
            'horizontal_crs':str(crs or ''),'vertical_crs':str(vertical_crs or ''),
            'kind':str(geometry_kind),'parameter_source':str(parameter_source),
            'altitude_mode':str(altitude_mode),'binding':str(binding),
            'extrusion_mode':str(extrusion_mode), 'z_scale':float(z_scale),
            'z_offset':float(z_offset), 'base_xyz':base, 'top_xyz':top}


class Scene3DSnapshot:
    def __init__(self,max_records=20000,max_vertices=2000000):
        self.records=[]
        self.max_records=int(max_records)
        self.max_vertices=int(max_vertices)
        self._vertices=0
        self.truncated=False

    def add(self,record):
        n = len(record['base_xyz']) + len(record['top_xyz'] or [])
        if len(self.records)>=self.max_records or self._vertices+n>self.max_vertices:
            self.truncated=True
            return False
        self.records.append(record)
        self._vertices+=n
        return True

    def as_dict(self):
        return {'format':SCENE_FORMAT,'coordinates':'metric project CRS + absolute Z',
                'records':self.records,'record_count':len(self.records),
                'vertex_count':self._vertices,'truncated':self.truncated,
                'notes':['Scene capture includes already resolved QGIS elevation parameters.',
                         'No implicit vertical CRS transformation is performed.',
                         'Only rendered outer polygon rings are captured in v1.',
                         'Triangulation/materials are not part of this exchange format.']}

    def write(self,path):
        target=Path(path)
        target.parent.mkdir(parents=True,exist_ok=True)
        tmp=target.with_name(target.name+'.tmp')
        tmp.write_text(json.dumps(self.as_dict(),ensure_ascii=False,indent=2,allow_nan=False),encoding='utf-8')
        tmp.replace(target)
        return str(target)


def begin_scene3d_capture(self,max_records=20000,max_vertices=2000000):
    self._qcv_scene3d_capture=Scene3DSnapshot(max_records,max_vertices)
    return self._qcv_scene3d_capture


def end_scene3d_capture(self,path=None):
    snap=getattr(self,'_qcv_scene3d_capture',None)
    self._qcv_scene3d_capture=None
    if snap is None:
        raise RuntimeError('No active 3D scene capture')
    if path:
        snap.write(path)
    return snap
