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
r=extrude(r, (0, -106, 0), 'ZX', "sketch().push([(-18, 0)]).circle(10).finalize()", 158)
r=extrude(r, (0, -67, -18), 'ZX', "sketch().push([(-18, 0)]).circle(11).finalize()", 19, False)
r=extrude(r, (0, -77, -28), 'XY', "sketch().push([(0, -77)]).circle(35).finalize()", -49)
r=extrude(r, (0, -74, -8), 'ZX', "sketch().arc((-14, -9), (-8, 0), (-14, 9)).segment((97, 9)).segment((97, -9)).close().assemble().finalize()", -42)
r=extrude(r, (-10, 37, -18), 'YZ', "sketch().push([(37, -18)]).circle(79).finalize()", -1)
r=extrude(r, (0, -42, -65), 'ZX', "sketch().push([(-65, 0)]).circle(29).finalize()", 15)
