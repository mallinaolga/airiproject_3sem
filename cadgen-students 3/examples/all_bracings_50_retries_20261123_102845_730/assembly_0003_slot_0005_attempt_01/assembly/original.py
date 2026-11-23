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
r=extrude(r, (0, 0, 74), 'XY', "sketch().push([(16, 9)]).circle(38).finalize()", -186)
r=extrude(r, (16, 9, 53), 'XY', "sketch().push([(16, 9)]).circle(64).finalize()", -46, False)
r=extrude(r, (-22, 9, -99), 'XY', "sketch().segment((-117, -23), (-117, 41)).segment((-3, 41)).arc((-22, 9), (-3, -23)).close().assemble().finalize()", -6)
r=extrude(r, (16, -55, 10), 'ZX', "sketch().push([(10, 16)]).circle(101).finalize()", -41)
r=extrude(r, (16, 72, 24), 'ZX', "sketch().push([(24, 16)]).circle(69).finalize()", 23)
