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
r=extrude(r, (0, -48, 0), 'ZX', "sketch().push([(-2.5, 1)]).rect(57, 56).finalize()", 121)
r=extrude(r, (1, 65, -3), 'ZX', "sketch().push([(-3, 1)]).rect(74, 72).finalize()", 34, False)
r=extrude(r, (35, 64, 26), 'ZX', "sketch().push([(26, 35)]).rect(44, 6).finalize()", -129)
r=extrude(r, (-27, 10, -17), 'YZ', "sketch().segment((-4, -30), (12, 2)).segment((24, -4)).segment((8, -36)).close().assemble().finalize()", -4)
r=extrude(r, (-27, 0, -32), 'ZX', "sketch().segment((-48, -27), (-42, -20)).arc((-46, -10), (-42, 0)).arc((-32, 4), (-22, 0)).arc((-18, -10), (-22, -20)).segment((-16, -27)).close().assemble().finalize()", 1)
r=extrude(r, (-12, -48, 0), 'XY', "sketch().segment((-39, -48), (15, -48)).segment((4, -60)).arc((11, -76), (4, -91)).arc((-12, -98), (-28, -91)).arc((-35, -76), (-28, -60)).close().assemble().finalize()", 10)
