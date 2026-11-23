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
r=extrude(r, (0, -93, 0), 'ZX', "sketch().push([(4.5, -1.5)]).rect(7, 19).finalize()", 185)
r=extrude(r, (-2, -30, 4), 'ZX', "sketch().push([(4, -2)]).rect(8, 22).finalize()", 63, False)
r=extrude(r, (0, -79, 8), 'ZX', "sketch().push([(0.5, 0)]).rect(15, 46).finalize()", -9)
r=extrude(r, (-23, -85, 6), 'ZX', "sketch().segment((2, -23), (3, -19)).arc((2, -16), (3, -13)).arc((6, -12), (9, -13)).arc((10, -16), (9, -19)).segment((10, -23)).close().assemble().finalize()", 11)
r=extrude(r, (-11, -8, 0), 'XY', "sketch().push([(-11, -8)]).circle(1).finalize()", -10)
