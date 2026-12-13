"""Independent checks of a complete assignment in the unchanged target frame."""
import numpy as np
import trimesh
from .geometry import transform,inverse_points,placed_bounds


def verification_points(query,samples):
    """Different surface samples plus vertices and small-face centers.

    Area-weighted registration samples alone systematically miss small tabs.
    Feature points are kept separately so those features cannot be diluted by
    the area of a large planar surface.
    """
    cache=getattr(query,'_verification_points',{})
    if samples in cache: return cache[samples]
    surface,faces=trimesh.sample.sample_surface(query.mesh,samples,seed=300007)
    mesh=query.mesh; vertices=np.asarray(mesh.vertices)
    if len(vertices)>4096:
        small=np.argsort(mesh.area_faces)[:256]
        ids=np.unique(np.r_[mesh.faces[small].ravel(),np.linspace(0,len(vertices)-1,4096,dtype=int)])
        vertices=vertices[ids]
    ids=np.arange(len(mesh.faces))
    if len(ids)>4096:
        ids=np.unique(np.r_[np.argsort(mesh.area_faces)[:512],np.linspace(0,len(ids)-1,4096,dtype=int)])
    features=np.vstack([vertices,mesh.triangles_center[ids]])
    result=(surface,features,mesh.face_normals[faces])
    cache[samples]=result; query._verification_points=cache
    return result


def check_part(query,matrix,reference,tolerance,samples,budget):
    surface,features,_=verification_points(query,samples)
    checked=0; boundary_distances=[]
    for kind,points in (('features',features),('independent_surface',surface)):
        for start in range(0,len(points),256):
            budget.check(); world=transform(points[start:start+256],matrix)
            _,distance,_=reference.near(world)
            accepted=distance<=tolerance*1.5
            if reference.closed and not accepted.all():
                accepted[~accepted]=reference.mesh.contains(world[~accepted])
            checked+=len(world)
            boundary_distances.extend(distance[distance<=tolerance*1.5].tolist())
            if not accepted.all():
                return dict(passed=False,checked_points=checked,failed_set=kind,
                    outside_points_in_failed_batch=int(np.sum(~accepted)),
                    outside_examples=world[~accepted][:4].tolist())
    return dict(passed=True,checked_points=checked,feature_points=len(features),independent_surface_points=len(surface),
        boundary_rms=float(np.sqrt(np.mean(np.square(boundary_distances)))) if boundary_distances else None)


def distances_to_assembly(points,queries,poses,tolerance,budget):
    """Exact point-to-triangle queries near relevant component bounding boxes."""
    distances=np.full(len(points),np.inf)
    for name,matrix in poses.items():
        low,high=placed_bounds(queries[name],matrix)
        ids=np.flatnonzero(np.all(points>=low-tolerance*1.5,axis=1)&np.all(points<=high+tolerance*1.5,axis=1))
        for start in range(0,len(ids),256):
            budget.check(); chunk=ids[start:start+256]
            _,values,_=queries[name].near(inverse_points(points[chunk],matrix))
            distances[chunk]=np.minimum(distances[chunk],values)
    return distances


def check_reference(queries,poses,reference,tolerance,samples,budget):
    surface,features,_=verification_points(reference,samples)
    result={}
    for kind,points in (('features',features),('independent_surface',surface)):
        distances=distances_to_assembly(points,queries,poses,tolerance,budget)
        good=distances<=tolerance*1.5
        finite=distances[np.isfinite(distances)]
        result[kind]=dict(points=len(points),covered_points=int(np.sum(good)),
            coverage=float(np.mean(good)),uncovered_examples=points[~good][:4].tolist(),
            rms=float(np.sqrt(np.mean(finite**2))) if len(finite)==len(points) else None)
        if not good.all(): return dict(passed=False,**result)
    return dict(passed=True,**result)


def interior_witnesses(reference, tolerance, samples, budget):
    """Sample deep reference material independently of registration."""
    budget.check()
    rng = np.random.default_rng(900001)
    points = rng.uniform(*reference.mesh.bounds, (max(1024, samples * 4), 3))
    surface, _, normals = verification_points(reference, samples)
    points = np.vstack([points, surface - normals * tolerance * 4])
    inside = []
    for start in range(0, len(points), 256):
        budget.check()
        chunk = points[start:start + 256]
        inside.extend(chunk[reference.deep_inside(chunk, tolerance * 1.5)])
        if len(inside) >= samples:
            break
    return np.asarray(inside[:samples]).reshape((-1, 3))


def material_coverage(query, matrix, points, tolerance, budget):
    low, high = placed_bounds(query, matrix)
    relevant = np.flatnonzero(np.all(points >= low - tolerance * 1.5, axis=1)
                              & np.all(points <= high + tolerance * 1.5, axis=1))
    covered = np.zeros(len(points), dtype=bool)
    for start in range(0, len(relevant), 256):
        budget.check()
        ids = relevant[start:start + 256]
        local = inverse_points(points[ids], matrix)
        _, distance, _ = query.near(local)
        yes = distance <= tolerance * 1.5
        if not yes.all():
            yes[~yes] = query.mesh.contains(local[~yes])
        covered[ids] = yes
    return covered


def check_material(queries, poses, reference, tolerance, samples, budget):
    if not reference.closed or not all(queries[name].closed for name in poses):
        return dict(checked=False, reason='open_mesh')
    points = interior_witnesses(reference, tolerance, samples, budget)
    if not len(points):
        return dict(checked=False, reason='no_interior_samples_at_this_tolerance')
    covered = np.zeros(len(points), dtype=bool)
    for name, matrix in poses.items():
        ids = np.flatnonzero(~covered)
        if not len(ids):
            break
        covered[ids] = material_coverage(queries[name], matrix, points[ids], tolerance, budget)
    return dict(checked=True, passed=bool(covered.all()), points=len(points), covered_points=int(np.sum(covered)),
                uncovered_examples=points[~covered][:4].tolist())


def validate_assignment(queries,poses,reference,tolerance,settings,budget,cache=None):
    cache={} if cache is None else cache
    result=dict(checked=True,passed=False,coordinate_frame='reference_STL',
        additional_alignment_applied=False,tolerance_multiplier=1.5,parts={})
    for name,matrix in poses.items():
        key=(name,matrix.tobytes())
        if key not in cache:
            cache[key]=check_part(queries[name],matrix,reference,tolerance,settings.validation_samples,budget)
        result['parts'][name]=cache[key]
        if not cache[key]['passed']:
            result['failure']='component_outside_reference'; return result
    result['reference']=check_reference(queries,poses,reference,tolerance,settings.validation_samples,budget)
    if not result['reference']['passed']:
        result['failure']='reference_features_not_covered'; return result
    result['material']=check_material(queries,poses,reference,tolerance,settings.validation_samples,budget)
    if result['material'].get('checked') and not result['material']['passed']:
        result['failure']='reference_material_not_covered'; return result
    result['passed']=True
    result['continuous_geometry_proven']=False
    return result
