"""Rigid-invariant analytic features; no construction history or source poses.

Cylinder orientation uses the bounded-surface method from section_analysis.fill_bores,
not the face centroid (which can lie on the axis). Frame matching follows the
first_feature branch's assembly_alignment.calculate_poses convention R=Fa Fb.T.
"""
from dataclasses import dataclass
import math
import numpy as np
from OCP.BRepAdaptor import BRepAdaptor_Surface
from assembly.design.assembly_geometry import frame


@dataclass
class Feature:
    kind: str
    face_id: int
    face: object
    origin: np.ndarray
    axis: np.ndarray
    tangents: list
    area: float
    signature: tuple = ()
    role: str = ""
    radius: float = 0.
    length: float = 0.
    outer_signature: tuple = ()
    outer_center: object = None
    angle: float = 2*math.pi
    anchors: tuple = ()
    openings: tuple = ()
    arc_mid: object = None


def unit(v):
    v = np.asarray(v, float)
    return v/np.linalg.norm(v)


def basis(tangent, axis):
    z = unit(axis)
    x = unit(tangent-np.dot(tangent, z)*z)
    return np.column_stack((x, np.cross(z, x), z))


def tangents(edges, axis):
    result = []
    for edge in sorted(edges, key=lambda e: -e.Length()):
        if edge.geomType() != "LINE":
            continue
        v = np.array(edge.tangentAt().toTuple())
        v -= np.dot(v, axis)*axis
        if np.linalg.norm(v) < 1e-8:
            continue
        v = unit(v)
        if not any(abs(np.dot(v, old)) > .999999 for old in result):
            result.append(v)
    # Keep every distinct edge direction of the outer contour (up to 12).
    # The former four-vector truncation depended on OCC edge enumeration and
    # could drop the only direction that fixes roll for V/T/undercut profiles.
    return result[:12] or [frame(axis)[:, 0]]


def opening_patches(patch, axis, tolerance):
    """Negative planar footprints of sockets AND integral tongues.

    A tongue removes its root footprint from its shoulder face just as a
    socket removes its entrance. Matching these footprints fixes the lateral
    offset that a face centroid loses. Coplanar fragments are considered
    together. Curves are sampled only to construct an inscribed proposal hull;
    all final contact/collision tests still use the original B-rep.
    """
    import cadquery as cq
    from scipy.spatial import ConvexHull, QhullError
    inner=[]
    for face in patch.Faces():
        for wire in face.innerWires():
            hole=cq.Face.makeFromWires(wire)
            if hole.intersect(patch).Area()<=max(tolerance*tolerance,hole.Area()*1e-6):
                inner.append(hole)
    points = []
    for edge in patch.Edges():
        steps = 2 if edge.geomType() == 'LINE' else 33
        points.extend(edge.positionAt(float(t)).toTuple() for t in np.linspace(0, 1, steps))
    if len(points) < 3:
        return ()
    points = np.asarray(points)
    center = points.mean(axis=0)
    axes = frame(axis)[:, :2]
    xy = (points-center) @ axes
    try:
        hull = ConvexHull(xy)
    except QhullError:
        return ()
    # A convex face has no missing footprint. Avoid a Boolean for that case.
    missing_faces=list(inner)
    if hull.volume-patch.Area() > max(tolerance*tolerance, hull.volume*1e-4):
        wire = cq.Wire.makePolygon([cq.Vector(*p) for p in points[hull.vertices]], close=True)
        missing_faces.extend(cq.Face.makeFromWires(wire).cut(patch).Faces())
    openings = []
    for face in missing_faces:
        area = face.Area()
        minimum_area=(tolerance*tolerance if any(face is item for item in inner) else
                      max(tolerance*tolerance,hull.volume*1e-4))
        if area < minimum_area:
            continue
        origin = np.asarray(face.Center().toTuple())
        if any(np.linalg.norm(origin-o['origin'])<=tolerance and abs(area-o['area'])<=max(tolerance,area*1e-6)
               for o in openings):
            continue
        directions = tangents(face.Edges(), axis)
        vertices = np.asarray([e.positionAt(float(t)).toTuple() for e in face.Edges()
                               for t in np.linspace(0,1,2 if e.geomType()=='LINE' else 33)])
        if len(vertices) < 2:
            continue
        sizes = sorted(np.ptp((vertices-origin) @ basis(directions[0], axis)[:, :2], axis=0))
        openings.append(dict(origin=origin, tangents=directions, area=area, sizes=sizes))
    return tuple(sorted(openings, key=lambda o: -o['area'])[:8])


def extract(shape, budget=None):
    result = []
    planar = []
    for index, face in enumerate(shape.Faces()):
        if budget: budget.check()
        kind = face.geomType()
        if kind == "PLANE":
            axis = np.array(face.normalAt().toTuple())
            signature = tuple(sorted((e.geomType(), round(e.Length(), 5)) for e in face.Edges()))
            outer=face.outerWire()
            anchors=tuple((e.Length(),np.array(e.Center().toTuple()),np.array(e.tangentAt().toTuple()))
                          for e in sorted(outer.Edges(),key=lambda e:-e.Length())[:24] if e.geomType()=='LINE')
            feature=Feature("plane", index, face, np.array(face.Center().toTuple()), axis,
                tangents(face.Edges(), axis), face.Area(), signature,
                outer_signature=tuple(sorted((e.geomType(),round(e.Length(),5)) for e in outer.Edges())),
                outer_center=np.array(outer.Center().toTuple()),anchors=anchors)
            result.append(feature); planar.append(feature)
        elif kind == "CYLINDER":
            a = BRepAdaptor_Surface(face.wrapped)
            angle=a.LastUParameter()-a.FirstUParameter()
            if angle<.05: continue
            c = a.Cylinder()
            axis = np.array(c.Axis().Direction().Coord())
            origin = np.array(c.Location().Coord())
            low, high = a.FirstVParameter(), a.LastVParameter()
            if high-low <= 1e-7: continue
            point = np.array(a.Value((a.FirstUParameter()+a.LastUParameter())/2, (low+high)/2).Coord())
            radial = point-origin-axis*np.dot(point-origin, axis)
            inward = np.dot(face.normalAt(tuple(point)).toTuple(), radial) < 0
            result.append(Feature("cylinder", index, face, origin+axis*low, axis,
                tangents(shape.Edges(), axis), face.Area(), role="inner" if inward else "outer",
                radius=c.Radius(), length=high-low,angle=angle,arc_mid=unit(radial)))
    # Boolean slot cuts often split one physical mating plane into several
    # coplanar B-rep faces. Keep the original features, and add area-weighted
    # aggregate patches for pose proposals. These are compounds of the exact
    # original faces; the source solid is not simplified or changed.
    scale=max(shape.BoundingBox().DiagonalLength,1.)
    tolerance=max(1e-7,scale*1e-7)
    solid=shape.Solids()[0]
    def openings_for(patch,axis):
        try:
            openings=opening_patches(patch,axis,tolerance)
        except Exception:
            # A footprint is a proposal aid. Degenerate imported edges must
            # not disable the independent face/cylinder fallback.
            return ()
        for opening in openings:
            step=max(tolerance*10,1e-4*np.sqrt(opening['area']))
            forward=opening['origin']+axis*step
            try:
                opening['role']='tongue' if solid.isInside(tuple(forward),tolerance) else 'socket'
            except Exception:
                opening['role']=None
        return openings
    groups=[]
    for face in planar:
        placed=False
        for group in groups:
            reference=group[0]
            # Opposite normals can bound a thin ledge; they are NOT one patch.
            if float(np.dot(face.axis,reference.axis))<1.-1e-8: continue
            if abs(float(np.dot(face.origin-reference.origin,reference.axis)))>tolerance: continue
            group.append(face); placed=True; break
        if not placed: groups.append([face])
    for group_index,group in enumerate(groups):
        if budget: budget.check()
        if len(group)<2:
            group[0].openings=openings_for(group[0].face,group[0].axis)
            continue
        from cadquery import Compound
        area=sum(f.area for f in group)
        if area<=0: continue
        center=sum((f.origin*f.area for f in group),np.zeros(3))/area
        edges=[e for f in group for e in f.face.Edges()]
        anchors=[]
        for f in group:
            anchors.extend(f.anchors)
        anchors.sort(key=lambda anchor:-anchor[0])
        unique=[]
        for anchor in anchors:
            if any(abs(anchor[0]-old[0])<=tolerance and
                   np.linalg.norm(anchor[1]-old[1])<=tolerance for old in unique): continue
            unique.append(anchor)
            if len(unique)>=24: break
        patch=Compound.makeCompound([f.face for f in group])
        result.append(Feature("plane",-1-group_index,patch,
            center,group[0].axis,tangents(edges,group[0].axis),area,
            outer_center=center,anchors=tuple(unique),
            openings=openings_for(patch,group[0].axis)))
    return result
