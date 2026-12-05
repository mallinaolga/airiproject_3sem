"""Rigid-invariant analytic features; no construction history or source poses.

Cylinder orientation uses the bounded-surface method from section_analysis.fill_bores,
not the face centroid (which can lie on the axis). Frame matching follows the
first_feature branch's assembly_alignment.calculate_poses convention R=Fa Fb.T.
"""
from dataclasses import dataclass
import math
import numpy as np
from OCP.BRepAdaptor import BRepAdaptor_Surface
from ..assembly_geometry import frame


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
                radius=c.Radius(), length=high-low,angle=angle))
    # Boolean slot cuts often split one physical mating plane into several
    # coplanar B-rep faces. Keep the original features, and add area-weighted
    # aggregate patches for pose proposals. These are compounds of the exact
    # original faces; the source solid is not simplified or changed.
    scale=max(shape.BoundingBox().DiagonalLength,1.)
    tolerance=max(1e-7,scale*1e-7)
    groups=[]
    for face in planar:
        placed=False
        for group in groups:
            reference=group[0]
            if abs(float(np.dot(face.axis,reference.axis)))<1.-1e-8: continue
            if abs(float(np.dot(face.origin-reference.origin,reference.axis)))>tolerance: continue
            group.append(face); placed=True; break
        if not placed: groups.append([face])
    for group_index,group in enumerate(groups):
        if len(group)<2: continue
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
        result.append(Feature("plane",-1-group_index,Compound.makeCompound([f.face for f in group]),
            center,group[0].axis,tangents(edges,group[0].axis),area,
            outer_center=center,anchors=tuple(unique)))
    return result
