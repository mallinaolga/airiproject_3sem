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
r=extrude(r, (0, 0, 114), 'XY', "sketch().push([(0, 2)]).rect(24, 22).finalize()", -228)
r=extrude(r, (0, 2, -21), 'XY', "sketch().push([(0, 2)]).rect(32, 28).finalize()", -60, False)
r=extrude(r, (-9, -12, -56), 'ZX', "sketch().push([(-56, -9)]).circle(5).finalize()", -7)
r=extrude(r, (12, -2, 17), 'YZ', "sketch().arc((-10, 22), (8, 30), (5, 11)).arc((-12, 4), (-10, 22)).assemble().finalize()", 3)
r=extrude(r, (3, 13, 34), 'ZX', "sketch().push([(34, 3)]).rect(8, 8).finalize()", 6)
