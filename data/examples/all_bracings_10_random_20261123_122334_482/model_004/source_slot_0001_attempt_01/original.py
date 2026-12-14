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
r=extrude(r, (100, 0, 0), 'YZ', "sketch().push([(-1.5, 0)]).rect(15, 40).finalize()", -199)
r=extrude(r, (6, -1, 0), 'YZ', "sketch().push([(-1, 0)]).rect(20, 50).finalize()", -44, False)
r=extrude(r, (11, -9, 17), 'XY', "sketch().segment((-76, -9), (4, -4)).arc((2, 3), (4, 9)).arc((11, 12), (18, 9)).arc((20, 3), (18, -4)).segment((98, -9)).close().assemble().finalize()", -10)
r=extrude(r, (-56, 6, -13), 'ZX', "sketch().segment((-14, -56), (-13, -55)).segment((-12, -56)).segment((-13, -57)).close().assemble().finalize()", 13)
r=extrude(r, (89, -9, 16), 'ZX', "sketch().push([(16, 89)]).rect(6, 2).finalize()", -10)
