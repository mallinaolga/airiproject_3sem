"""Geometry-only search for open groove entrances on one STEP solid.

This is the first-stage feature finder: it does not place or join parts. It
looks for concave notches in planar B-rep sections along axes derived from the
part's own planar faces and principal inertia directions. Closed holes are
reported separately and never treated as open grooves.
"""
from dataclasses import dataclass, asdict
import math
import numpy as np
import cadquery as cq
from scipy.spatial import ConvexHull, QhullError
from assembly.design.assembly_geometry import frame
from assembly.design.assembly_validation import transform_part
from assembly.design.section_analysis import section


@dataclass
class GrooveCandidate:
    axis: list
    section_position: float
    area: float
    convex_hull_area: float
    concavity_area: float
    concavity_ratio: float
    profile_guess: str
    contour_vertices: int
    bounds: dict
    score: float
    persistence: int = 1
    source: str = 'open_section_concavity'

    def to_dict(self): return asdict(self)


def _unique_axes(shape):
    axes=[]
    for face in shape.Faces():
        if face.geomType()!='PLANE': continue
        v=np.asarray(face.normalAt().toTuple(),dtype=float)
        if np.linalg.norm(v)<1e-9: continue
        v/=np.linalg.norm(v)
        if not any(abs(np.dot(v,u))>.99999 for u in axes): axes.append(v)
    try:
        _,vectors=np.linalg.eigh(np.asarray(cq.Shape.matrixOfInertia(shape)))
        for v in vectors.T:
            v=v/np.linalg.norm(v)
            if not any(abs(np.dot(v,u))>.99999 for u in axes): axes.append(v)
    except Exception: pass
    return axes


def _outer_vertices(face):
    # A circular/trimmed curved edge may have only one or two topological
    # vertices. Those vertices do not describe its silhouette or convex hull.
    return np.asarray([e.positionAt(float(t)).toTuple() for e in face.outerWire().Edges()
                       for t in np.linspace(0,1,2 if e.geomType()=='LINE' else 33)],dtype=float)


def find_grooves(shape, *, min_concavity_ratio=.015, max_samples_per_axis=80,budget=None):
    """Return ranked open-notch candidates from geometry alone.

    Each axis is sectioned at actual planar face levels and between adjacent
    levels. A groove entrance produces a section whose outer contour is
    concave; a round through-hole is represented as an inner wire and excluded.
    Candidate `axis` is the direction along which sections were taken. The
    cross-section is perpendicular to it.
    """
    if not math.isfinite(min_concavity_ratio) or not 0<min_concavity_ratio<1:
        raise ValueError('min_concavity_ratio must be between zero and one')
    if isinstance(max_samples_per_axis,bool) or not isinstance(max_samples_per_axis,int) or max_samples_per_axis<1:
        raise ValueError('max_samples_per_axis must be a positive integer')
    if not shape.isValid() or len(shape.Solids())!=1:
        raise ValueError('Expected one valid STEP solid')
    candidates=[]; bb=shape.BoundingBox(); diagonal=bb.DiagonalLength
    for axis in _unique_axes(shape):
        if budget: budget.check()
        rotation=frame(axis); center=np.asarray(shape.Center().toTuple())
        local=transform_part(shape,rotation.T,-rotation.T@center)
        local_bb=local.BoundingBox(); eps=max(1e-5,diagonal*1e-6)
        lo,hi=local_bb.zmin,local_bb.zmax
        # Topology changes at vertex levels, not at arbitrary side-face
        # centroids. Sampling between those levels finds narrow/off-centre
        # slots that the old face-centre grid could skip altogether.
        levels=sorted({lo,hi,*[round(float(np.dot(np.asarray(v.Center().toTuple())-center,axis)),6)
                              for v in shape.Vertices()]})
        positions={lo+(hi-lo)*f for f in (.25,.5,.75)}
        positions.update((a+b)/2 for a,b in zip(levels,levels[1:]) if b-a>eps)
        positions={z for z in positions if lo+eps<z<hi-eps}
        if len(positions)>max_samples_per_axis:
            ordered=sorted(positions)
            indexes=(np.linspace(0,len(ordered)-1,max_samples_per_axis,dtype=int)
                     if max_samples_per_axis>1 else [len(ordered)//2])
            positions={ordered[i] for i in indexes}
        for z in sorted(positions):
            if budget: budget.check()
            try: cut=section(local,z)
            except Exception: continue
            for face in cut.Faces():
                # Exclude cut-generated inner wires (closed holes); only the
                # outer contour can describe an entrance open to the exterior.
                xyz=_outer_vertices(face)
                if len(xyz)<4: continue
                pts=xyz[:,:2]
                try:
                    hull=ConvexHull(pts)
                    hull_area=float(hull.volume)
                except QhullError: continue
                # Face.Area subtracts closed inner wires (for example a bore).
                # Restore their areas so this metric belongs to the outer
                # silhouette; the hull calculation also uses outer vertices.
                area=float(face.Area()+sum(cq.Face.makeFromWires(w).Area() for w in face.innerWires()))
                deficit=max(0.,hull_area-area)
                ratio=deficit/max(hull_area,1e-12)
                if ratio<min_concavity_ratio: continue
                # Rank after collecting persistence across neighboring slices.
                # A manufactured groove is usually an extruded recess, so its
                # cross-section repeats along a measurable length; a single
                # jagged section is weaker evidence.
                score=deficit*min(1.,ratio/.15)
                candidates.append(GrooveCandidate(axis.tolist(),float(z),area,hull_area,
                    deficit,ratio,'open_groove_candidate',len(pts),
                    dict(xmin=float(pts[:,0].min()),xmax=float(pts[:,0].max()),
                         ymin=float(pts[:,1].min()),ymax=float(pts[:,1].max())),score))
    # Estimate groove continuity without using construction metadata. Similar
    # concavity signatures across adjacent axial samples raise the rank.
    by_axis={}
    for c in candidates:
        by_axis.setdefault(tuple(c.axis),[]).append(c)
    for c in candidates:
        peers=[q for q in by_axis[tuple(c.axis)] if
               abs(c.section_position-q.section_position)<diagonal*.45
               and abs(c.concavity_ratio-q.concavity_ratio)<.08
               and abs(c.concavity_area-q.concavity_area)<max(1e-4,c.concavity_area*.25)
               and all(abs(c.bounds[k]-q.bounds[k])<max(1e-4,diagonal*.03) for k in c.bounds)]
        c.persistence=max(1,len(peers))
        c.score*=1.+.35*math.log1p(c.persistence-1)
    # Neighboring section samples describe the same physical groove. Keep the
    # strongest representative in a narrow axial band per unoriented axis.
    candidates.sort(key=lambda c:(-c.score,c.axis,c.section_position))
    selected=[]
    for c in candidates:
        if any(abs(float(np.dot(c.axis,old.axis)))>.99999 and
               abs(c.section_position-old.section_position)<max(1e-4,diagonal*.01) and
               abs(c.concavity_ratio-old.concavity_ratio)<.08 for old in selected): continue
        selected.append(c)
    return [c.to_dict() for c in selected]
