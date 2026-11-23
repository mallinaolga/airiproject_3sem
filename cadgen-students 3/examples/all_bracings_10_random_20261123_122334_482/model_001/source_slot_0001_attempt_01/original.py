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
r=extrude(r, (0, -86, 0), 'ZX', "sketch().push([(-8, 0.5)]).rect(8, 17).finalize()", 118)
r=extrude(r, (0, 16, -8), 'ZX', "sketch().push([(-8, 0)]).rect(12, 30).finalize()", 18, False)
r=extrude(r, (-2, 15, -5), 'XY', "sketch().push([(-2, 15)]).rect(6, 36).finalize()", 8)
r=extrude(r, (2, 6, 2), 'XY', "sketch().push([(-6, 6)]).rect(16, 198).finalize()", 7)
r=extrude(r, (-1, 30, 9), 'XY', "sketch().push([(-1, 30)]).rect(4, 2).finalize()", 5)
r=extrude(r, (3, -86, -10), 'ZX', "sketch().push([(-10, 3)]).circle(2).finalize()", -19)
