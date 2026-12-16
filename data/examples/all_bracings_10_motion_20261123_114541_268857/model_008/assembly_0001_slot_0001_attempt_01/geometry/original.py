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
r=extrude(r, (0, 0, 86), 'XY', "sketch().push([(-15, -8)]).circle(8).finalize()", -153)
r=extrude(r, (-15, -8, -31), 'XY', "sketch().push([(-15, -8)]).circle(10).finalize()", -29, False)
r=extrude(r, (-15, 1, 1), 'ZX', "sketch().push([(1, -15)]).rect(2, 4).finalize()", 15)
r=extrude(r, (-17, 4, 0), 'ZX', "sketch().push([(0, 4)]).rect(214, 42).finalize()", 10)
r=extrude(r, (21, 4, 48), 'YZ', "sketch().arc((-16, 41), (-19, 48), (-16, 55)).arc((-8, 58), (-1, 55)).segment((4, 102)).segment((4, -6)).segment((-1, 41)).arc((-8, 38), (-16, 41)).assemble().finalize()", 2)
r=extrude(r, (-3, 14, 4), 'ZX', "sketch().push([(4, -3)]).rect(32, 30).finalize()", 6)
