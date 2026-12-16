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
r=extrude(r, (0, 90, 0), 'ZX', "sketch().push([(-3, 2)]).rect(18, 56).finalize()", -187)
r=extrude(r, (2, 52, -3), 'ZX', "sketch().push([(-3, 2)]).rect(26, 84).finalize()", -22, False)
r=extrude(r, (-3, 90, 4), 'ZX', "sketch().segment((0, -50), (0, 44)).arc((8, -3), (0, -50)).assemble().finalize()", 8)
r=extrude(r, (32, 42, -17), 'XY', "sketch().segment((14, 12), (29, 76)).segment((50, 72)).segment((35, 8)).close().assemble().finalize()", -20)
r=extrude(r, (1, -9, 6), 'XY', "sketch().segment((0, -8), (1, -8)).segment((2, -10)).segment((1, -10)).close().assemble().finalize()", 31)
