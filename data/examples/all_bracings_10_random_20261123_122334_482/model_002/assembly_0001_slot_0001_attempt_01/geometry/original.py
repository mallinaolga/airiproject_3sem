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
r=extrude(r, (0, 0, -4), 'XY', "sketch().push([(4, 3)]).circle(5).finalize()", 63)
r=extrude(r, (4, 3, 51), 'XY', "sketch().push([(4, 3)]).circle(7).finalize()", 7, False)
r=extrude(r, (10, 0, 59), 'XY', "sketch().push([(10, 0)]).circle(2).finalize()", 23)
r=extrude(r, (1, 0, 60), 'YZ', "sketch().push([(0, -11)]).rect(186, 142).finalize()", -42)
r=extrude(r, (-32, -11, 61), 'XY', "sketch().push([(-32, -11)]).circle(2).finalize()", 13)
r=extrude(r, (1, -25, 50), 'YZ', "sketch().segment((-27, 51), (-27, 54)).segment((-24, 54)).segment((-24, 52)).arc((-23, 50), (-23, 49)).segment((-23, 46)).segment((-26, 46)).segment((-26, 48)).arc((-27, 50), (-27, 51)).assemble().finalize()", 40)
