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
r=extrude(r, (0, -93, 0), 'ZX', "sketch().push([(0, -2.5)]).rect(30, 5).finalize()", 183)
r=extrude(r, (-2, 52, 0), 'ZX', "sketch().push([(0, -2)]).rect(36, 8).finalize()", 40, False)
r=extrude(r, (0, 75, 7), 'YZ', "sketch().push([(75, 7)]).rect(22, 18).finalize()", 12)
r=extrude(r, (-5, -45, 3), 'YZ', "sketch().segment((-49, 1), (-49, 8)).segment((-41, 8)).segment((-41, 1)).segment((-45, 1)).close().assemble().finalize()", -8)
r=extrude(r, (-5, -91, 6), 'YZ', "sketch().push([(-91, 6)]).rect(2, 2).finalize()", -2)
