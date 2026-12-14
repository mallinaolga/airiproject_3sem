"""Conservative interior-ball witnesses before expensive solid Booleans."""
import math

import cadquery as cq
import numpy as np


class CollisionProbe:
    def __init__(self, shape, volume_tolerance):
        self.solid=shape.Solids()[0]
        self.boundary=cq.Compound.makeCompound(shape.Faces())
        # A ball of this radius has volume strictly above the rejection limit.
        self.radius=max(1e-5,1.5*(3*volume_tolerance/(4*math.pi))**(1/3))
        self.volume=4*math.pi*self.radius**3/3
        points=[np.asarray(shape.Center().toTuple())]
        step=max(3*self.radius,.01*shape.BoundingBox().DiagonalLength)
        for face in sorted(shape.Faces(),key=lambda f:-f.Area()):
            if face.geomType()=='PLANE':
                points.append(np.asarray(face.Center().toTuple())-
                              step*np.asarray(face.normalAt().toTuple()))
            if len(points)>=13: break
        self.points=[]
        for point in points:
            if self.contains_ball(point):
                self.points.append(point)

    def contains_ball(self,point):
        try:
            if not self.solid.isInside(tuple(point),1e-7): return False
            vertex=cq.Vertex.makeVertex(*map(float,point))
            return self.boundary.distance(vertex)>self.radius+1e-6
        except Exception:
            return False

    def overlap_lower_bound(self,moving,rotation,shift):
        # No witness means "unknown", never "disjoint". Only the exact solid
        # Boolean may establish acceptance. Rigid transforms preserve the ball.
        if self.radius!=moving.radius: return 0.
        for point in moving.points:
            if self.contains_ball(rotation@point+shift): return self.volume
        inverse=rotation.T
        for point in self.points:
            if moving.contains_ball(inverse@(point-shift)): return self.volume
        return 0.
