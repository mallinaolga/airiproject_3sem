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
r=extrude(r, (-96, 0, 0), 'YZ', "sketch().push([(0, 0)]).rect(18, 20).finalize()", 168)
r=extrude(r, (-70, 0, 0), 'YZ', "sketch().push([(0, 0)]).rect(30, 32).finalize()", 23, False)
r=extrude(r, (-61, 15, -12), 'YZ', "sketch().segment((13, -9), (14, -8)).segment((15, -8)).segment((15, -16)).close().assemble().finalize()", -18)
r=extrude(r, (-87, -6, -10), 'XY', "sketch().push([(-87, -6)]).rect(36, 2).finalize()", -3)
r=extrude(r, (33, 1, -10), 'XY', "sketch().push([(33, 1)]).rect(144, 20).finalize()", -3)
