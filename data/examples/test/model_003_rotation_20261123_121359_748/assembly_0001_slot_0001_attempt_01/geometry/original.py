import cadquery as cq
from cadgen.selectors import PointOnEdgeSelector, PointOnFaceSelector
from cadgen.extrude import extrude
from cadgen.shell import shell
from cadgen.hole import hole
from cadgen.revolve import revolve
from cadgen.orto_cut import orto_cut
from cadgen.sweep import sweep
from cadgen.sweep_adv import sweep_adv
from cadgen.spring import spring
from cadgen.loft import loft
from cadgen.gear import gear
from cadgen.rib import rib
from cadgen.thread import thread
r = None
r=extrude(r, (120, 0, 0), 'YZ', "sketch().push([(4, 18.5)]).rect(24, 43).finalize()", -239)
r=extrude(r, (2, 4, 19), 'YZ', "sketch().push([(4, 19)]).rect(34, 62).finalize()", -55, False)
r=extrude(r, (-33, 1, -12), 'XY', "sketch().segment((-39, 3), (-37, 6)).segment((-27, -1)).segment((-29, -4)).close().assemble().push([(-33, 1)]).circle(1, mode='s').finalize()", -38)
r=extrude(r, (54, -6, 15), 'ZX', "sketch().push([(15, 54)]).circle(3).finalize()", -22)
r=extrude(r, (28, 14, -3), 'XY', "sketch().push([(28, 14)]).circle(14).finalize()", -19)
