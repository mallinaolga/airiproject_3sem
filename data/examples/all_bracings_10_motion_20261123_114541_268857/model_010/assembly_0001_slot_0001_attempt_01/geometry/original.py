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
r=extrude(r, (0, 98, 0), 'ZX', "sketch().push([(-2.5, -1.5)]).rect(25, 11).finalize()", -196)
r=extrude(r, (-1, -11, -3), 'ZX', "sketch().push([(-3, -1)]).rect(32, 14).finalize()", -28, False)
r=extrude(r, (4, 72, 0), 'YZ', "sketch().segment((47, -2), (63, 23)).segment((97, 2)).segment((81, -23)).close().assemble().finalize()", 4)
