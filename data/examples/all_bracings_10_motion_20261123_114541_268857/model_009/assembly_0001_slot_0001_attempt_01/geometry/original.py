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
r=extrude(r, (0, -63, 0), 'ZX', "sketch().push([(-3, -13)]).circle(15).finalize()", 163)
r=extrude(r, (-13, -36, -3), 'ZX', "sketch().push([(-3, -13)]).circle(16).finalize()", 19, False)
r=extrude(r, (-13, 52, 11), 'XY', "sketch().segment((-26, 49), (-26, 50)).segment((-24, 50)).segment((-24, 51)).segment((-26, 51)).segment((-26, 55)).segment((0, 55)).segment((0, 49)).close().assemble().finalize()", 19)
r=extrude(r, (1, -50, -3), 'YZ', "sketch().push([(-50, -3)]).circle(27).finalize()", 17)
r=extrude(r, (-22, -63, -10), 'ZX', "sketch().push([(-10, -22)]).circle(5).finalize()", -38)
r=extrude(r, (-26, 53, 23), 'YZ', "sketch().push([(53, 23)]).rect(2, 2).finalize()", -18)
r=extrude(r, (-17, -81, -10), 'ZX', "sketch().segment((-14, -19), (-14, 44)).segment((-6, 44)).segment((-6, -19)).arc((-10, -17), (-14, -19)).assemble().finalize()", -6)
