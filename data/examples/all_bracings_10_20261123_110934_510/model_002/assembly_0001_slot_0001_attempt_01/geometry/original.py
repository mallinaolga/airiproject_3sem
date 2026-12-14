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
r=extrude(r, (-88, 0, 0), 'YZ', "sketch().push([(18, 0)]).circle(34).finalize()", 114)
r=extrude(r, (-11, 18, 0), 'YZ', "sketch().push([(18, 0)]).circle(42).finalize()", 36, False)
r=extrude(r, (26, 52, 0), 'YZ', "sketch().arc((44, -21), (52, 0), (44, 21)).segment((111, 21)).segment((111, -21)).close().assemble().finalize()", 62)
r=extrude(r, (23, -24, 0), 'YZ', "sketch().segment((-111, -35), (-111, 35)).segment((-4, 35)).arc((-24, 0), (-4, -35)).close().assemble().finalize()", -65)
r=extrude(r, (26, 30, 7), 'YZ', "sketch().push([(30, 7)]).rect(6, 34).finalize()", 52)
