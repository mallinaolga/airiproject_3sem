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
r=extrude(r, (97, 0, 0), 'YZ', "sketch().push([(-7.5, -10)]).rect(19, 6).finalize()", -163)
r=extrude(r, (-21, -7, -10), 'YZ', "sketch().push([(-7, -10)]).rect(26, 8).finalize()", -18, False)
r=extrude(r, (-30, 6, -12), 'XY', "sketch().segment((-109, 6), (-33, 8)).arc((-35, 12), (-33, 15)).arc((-30, 17), (-27, 15)).arc((-25, 12), (-27, 8)).segment((49, 6)).close().assemble().finalize()", 10)
r=extrude(r, (66, 2, -8), 'XY', "sketch().segment((33, 2), (60, 6)).arc((58, 12), (60, 18)).arc((66, 20), (72, 18)).arc((74, 12), (72, 6)).segment((99, 2)).close().assemble().finalize()", 10)
r=extrude(r, (-2, -4, -7), 'YZ', "sketch().push([(-4, 3.5)]).rect(14, 21).finalize()", 111)
r=extrude(r, (-45, 2, -8), 'ZX', "sketch().push([(-8, -45)]).circle(2).finalize()", 3)
