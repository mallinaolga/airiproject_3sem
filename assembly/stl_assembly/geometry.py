"""Mesh-only coordinate operations. No STEP, CAD kernel or source metadata."""
from dataclasses import dataclass
from itertools import permutations, product
from pathlib import Path
import time

import numpy as np
from scipy.spatial import cKDTree
import trimesh


class SearchLimit(RuntimeError):
    pass


class Budget:
    def __init__(self, seconds, cancelled=None):
        self.started=time.perf_counter(); self.seconds=seconds; self.cancelled=cancelled

    def check(self):
        if self.cancelled and self.cancelled(): raise SearchLimit('cancelled')
        if time.perf_counter()-self.started>self.seconds: raise SearchLimit('time_limit')


def load_stl(path):
    path=Path(path)
    if path.suffix.lower()!='.stl': raise ValueError(f'Ожидается STL: {path}')
    mesh=trimesh.load_mesh(str(path),process=True)
    if not isinstance(mesh,trimesh.Trimesh) or len(mesh.faces)<4:
        raise ValueError(f'Пустая или слишком малая сетка: {path}')
    if not np.isfinite(mesh.vertices).all() or not np.isfinite(mesh.area) or mesh.area<=0:
        raise ValueError(f'Некорректные координаты STL: {path}')
    valid=mesh.area_faces>0
    mesh.metadata['removed_zero_area_faces']=int(np.sum(~valid))
    if not valid.all(): mesh.update_faces(valid); mesh.remove_unreferenced_vertices()
    # Change winding only, never fill holes, smooth, simplify or rescale geometry.
    mesh.fix_normals(multibody=True)
    return mesh


def transform(points,matrix):
    return np.asarray(points)@matrix[:3,:3].T+matrix[:3,3]


def inverse_points(points,matrix):
    return (np.asarray(points)-matrix[:3,3])@matrix[:3,:3]


def rigid_fit(source,target):
    a,b=np.mean(source,axis=0),np.mean(target,axis=0)
    u,_,vt=np.linalg.svd((source-a).T@(target-b))
    r=vt.T@u.T
    if np.linalg.det(r)<0: vt[-1]*=-1; r=vt.T@u.T
    matrix=np.eye(4); matrix[:3,:3]=r; matrix[:3,3]=b-r@a
    return matrix


def surface_frame(mesh):
    """Area-integrated moments, invariant to subdividing planar triangles."""
    tri=np.asarray(mesh.triangles); area=mesh.area_faces; total=area.sum()
    if total<=0: raise ValueError('У поверхности нет ненулевой площади')
    origin=tri.mean(axis=(0,1)); tri=tri-origin
    local_center=np.einsum('i,ij->j',area,tri.mean(axis=1))/total; center=origin+local_center
    sums=tri.sum(axis=1)
    second=(np.einsum('fvi,fvj->fij',tri,tri)+np.einsum('fi,fj->fij',sums,sums))/12
    covariance=np.einsum('f,fij->ij',area,second)/total-np.outer(local_center,local_center)
    _,axes=np.linalg.eigh(covariance)
    if np.linalg.det(axes)<0: axes[:,0]*=-1
    return center,axes


def frame_seeds(source,target):
    a,axes_a=surface_frame(source); b,axes_b=surface_frame(target)
    for order in permutations(range(3)):
        for signs in product((-1,1),repeat=3):
            r=(axes_b[:,order]*signs)@axes_a.T
            if np.linalg.det(r)<0: continue
            matrix=np.eye(4); matrix[:3,:3]=r; matrix[:3,3]=b-r@a
            yield matrix


class MeshQuery:
    def __init__(self,mesh,samples=256,seed=42):
        self.mesh=mesh
        points,faces=trimesh.sample.sample_surface(mesh,samples,seed=seed)
        self.points=points; self.normals=mesh.face_normals[faces]
        vertices=np.asarray(mesh.vertices)
        self.vertices=vertices[np.linspace(0,len(vertices)-1,min(192,len(vertices)),dtype=int)]
        self.probe=np.vstack([self.vertices,points[:96]])
        self.tree=cKDTree(vertices)
        self.closed=bool(mesh.is_watertight)
        self.proximity=trimesh.proximity.ProximityQuery(mesh)
        self._witnesses=None
        self._rotated_bounds={}
        self._motion_boxes={}

    def near(self,points):
        return self.proximity.on_surface(points)

    def deep_inside(self,points,tolerance):
        """Positive witnesses of penetration; absence is not a continuous proof."""
        points=np.asarray(points); result=np.zeros(len(points),dtype=bool)
        if not self.closed: return result
        low,high=self.mesh.bounds
        ids=np.flatnonzero(np.all(points>low+tolerance,axis=1)&np.all(points<high-tolerance,axis=1))
        if len(ids):
            _,distance,_=self.near(points[ids]); ids=ids[distance>tolerance]
            if len(ids): result[ids]=self.mesh.contains(points[ids])
        return result

    def witnesses(self):
        if self._witnesses is None:
            points=self.points[:96]
            if self.closed:
                rng=np.random.default_rng(91)
                low,high=self.mesh.bounds
                interior=rng.uniform(low,high,(512,3))
                interior=interior[self.mesh.contains(interior)][:96]
                points=np.vstack([points,interior])
            vertices=np.asarray(self.mesh.vertices)
            if len(vertices)>4096: vertices=vertices[np.linspace(0,len(vertices)-1,4096,dtype=int)]
            self._witnesses=np.vstack([points,vertices])
        return self._witnesses


def placed_bounds(query,matrix):
    rotation=matrix[:3,:3]
    key=rotation.tobytes()
    bounds=query._rotated_bounds.get(key)
    if bounds is None:
        vertices=query.mesh.vertices @ rotation.T
        bounds=np.array([vertices.min(axis=0),vertices.max(axis=0)])
        # A linear trajectory reuses one rotation at all translations.
        if len(query._rotated_bounds)>=24:
            query._rotated_bounds.clear()
        query._rotated_bounds[key]=bounds
    return bounds + matrix[:3,3]


def collision(a,ta,b,tb,tolerance):
    ab,bb=placed_bounds(a,ta),placed_bounds(b,tb)
    if np.any(ab[1]<=bb[0]+tolerance) or np.any(bb[1]<=ab[0]+tolerance): return False
    for source,ts,target,tt in ((a,ta,b,tb),(b,tb,a,ta)):
        points=inverse_points(transform(source.witnesses(),ts),tt)
        for chunk in range(0,len(points),128):
            if target.deep_inside(points[chunk:chunk+128],tolerance).any(): return True
    # Edge crossings detect thin interpenetrations missed by interior point samples.
    for source,ts,target,tt in ((a,ta,b,tb),(b,tb,a,ta)):
        if not target.closed: continue
        vertices=inverse_points(transform(source.mesh.vertices,ts),tt)
        segments=vertices[source.mesh.edges_unique]
        low,high=target.mesh.bounds
        mask=np.all(segments.max(axis=1)>=low-tolerance,axis=1)&np.all(segments.min(axis=1)<=high+tolerance,axis=1)
        segments=segments[mask]
        if not len(segments): continue
        delta=segments[:,1]-segments[:,0]; lengths=np.linalg.norm(delta,axis=1)
        keep=lengths>tolerance*2; segments=segments[keep]; delta=delta[keep]; lengths=lengths[keep]
        if not len(segments): continue
        vectors=delta/lengths[:,None]
        locations,rays,faces=target.mesh.ray.intersects_location(segments[:,0],vectors,multiple_hits=True)
        if not len(locations): continue
        distances=np.einsum('ij,ij->i',locations-segments[rays,0],vectors[rays])
        hit=(distances>tolerance)&(distances<lengths[rays]-tolerance)&(np.abs(np.einsum('ij,ij->i',target.mesh.face_normals[faces],vectors[rays]))>.05)
        if hit.any():
            near=locations[hit]; directions=vectors[rays[hit]]
            probes=np.vstack([near+directions*tolerance*4,near-directions*tolerance*4])
            if target.deep_inside(probes,tolerance).any(): return True
    return False


@dataclass
class Settings:
    max_seconds: float=90.
    tolerance: float=0.
    samples: int=256
    max_candidates: int=8
    max_states: int=500
    path_steps: int=20
    max_triangle_seeds: int=1800
    validation_samples: int=768

    def validate(self):
        if not np.isfinite(self.max_seconds) or self.max_seconds<=0: raise ValueError('Лимит времени должен быть положительным')
        if not np.isfinite(self.tolerance) or self.tolerance<0: raise ValueError('Допуск: 0 (авто) либо положительное число')
        for key in ('samples','max_candidates','max_states','path_steps','max_triangle_seeds','validation_samples'):
            value=getattr(self,key)
            if not isinstance(value,int) or isinstance(value,bool) or value<1: raise ValueError(f'{key}: ожидается положительное целое число')
        if self.samples<32 or self.path_steps<4: raise ValueError('Нужно не менее 32 точек и 4 шагов траектории')
        if self.validation_samples<64: raise ValueError('Для независимой проверки нужно не менее 64 точек')
