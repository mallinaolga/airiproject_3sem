"""Multi-surface seating evidence, independent of profile names and source poses."""
import numpy as np

from assembly.design.assembly_validation import transform_part
from .features import basis


class SurfaceIndex:
    """Cache immutable face geometry once, rather than inside every pose trial."""
    def __init__(self, features):
        # Aggregate patches overlap their constituent faces and must not be
        # counted twice when measuring support.
        self.faces = [f for f in features if f.kind == 'plane' and f.face_id >= 0]
        self.origins = np.asarray([f.origin for f in self.faces]).reshape((-1, 3))
        self.normals = np.asarray([f.axis for f in self.faces]).reshape((-1, 3))
        self.points = []
        self.radii = []
        for f in self.faces:
            box = f.face.BoundingBox()
            points = np.array([[x,y,z] for x in (box.xmin,box.xmax)
                               for y in (box.ymin,box.ymax) for z in (box.zmin,box.zmax)])
            self.points.append(points)
            self.radii.append(float(np.max(np.linalg.norm(points-f.origin, axis=1))))


def measure_support(fixed, moving, rotation, shift, settings, budget, *, exact=False):
    """Require opposing walls with projected B-rep overlap across a small gap.

    The cheap pass uses conservative rectangles solely for branch ordering.
    Only the exact pass can label a joint as a multiwall fit. A flat face alone
    never supplies that evidence, however large its contact area is.
    """
    groups = []
    errors = 0
    if not fixed.faces or not moving.faces:
        return dict(multiwall=False, direction_count=0, matched_area=0., directions=[])
    origins = moving.origins @ rotation.T + shift
    normals = moving.normals @ rotation.T
    opposed = fixed.normals @ normals.T < -1+1e-7
    moved_faces = {}
    for i, a in enumerate(fixed.faces):
        budget.check()
        for j in np.flatnonzero(opposed[i]):
            b = moving.faces[j]
            offset = origins[j]-a.origin
            gap = float(offset @ a.axis)
            local_limit = min(settings.max_radial_clearance,
                              .085*np.sqrt(min(a.area,b.area)))
            if gap < -settings.distance_tolerance or gap > local_limit+settings.distance_tolerance:
                continue
            if np.linalg.norm(offset-gap*a.axis) > fixed.radii[i]+moving.radii[j]:
                continue
            if exact:
                budget.check()
                try:
                    if j not in moved_faces:
                        moved_faces[j] = transform_part(b.face,rotation,shift)
                    projected = moved_faces[j].translate(tuple(-gap*a.axis))
                    common = float(a.face.intersect(projected).Area())
                except Exception:
                    errors+=1
                    continue
            else:
                axes = basis(a.tangents[0],a.axis)[:, :2]
                pa = (fixed.points[i]-a.origin) @ axes
                pb = (moving.points[j] @ rotation.T+shift-a.origin) @ axes
                lengths = np.maximum(0.,np.minimum(pa.max(axis=0),pb.max(axis=0))-
                                     np.maximum(pa.min(axis=0),pb.min(axis=0)))
                common = min(float(np.prod(lengths)),a.area,b.area)
            coverage = min(1.,common/min(a.area,b.area))
            if coverage < .65 or common <= settings.distance_tolerance**2:
                continue
            group = next((g for g in groups if abs(np.dot(g['normal'],a.axis)) > 1-1e-7),None)
            if group is None:
                group = dict(normal=a.axis.tolist(),area=0.,coverage=0.,max_gap=0.,contact_area=0.)
                groups.append(group)
            group['area'] += common
            if abs(gap)<=settings.distance_tolerance: group['contact_area']+=common
            group['coverage'] = max(group['coverage'],coverage)
            group['max_gap'] = max(group['max_gap'],max(0.,gap))
    return dict(multiwall=len(groups)>=2, direction_count=len(groups),
                matched_area=sum(g['area'] for g in groups), directions=groups,
                contact_area=sum(g['contact_area'] for g in groups),
                failed_surface_checks=errors,
                measurement='projected_brep' if exact else 'proposal_bounds')


def support_score(support):
    if not support['multiwall']:
        return 0.
    # Direction constraints dominate incidental broad planar contact. Saturate
    # the area term so large bodies do not overwhelm a small, well seated key.
    return 200.+20.*min(3,support['direction_count'])+np.log1p(support['matched_area'])
