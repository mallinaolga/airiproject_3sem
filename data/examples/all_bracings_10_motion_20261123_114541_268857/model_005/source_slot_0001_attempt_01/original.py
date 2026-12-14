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
r=extrude(r, (-113, 0, 0), 'YZ', "sketch().push([(0, 0)]).circle(16).finalize()", 226)
r=extrude(r, (29, 0, 0), 'YZ', "sketch().push([(0, 0)]).circle(24).finalize()", 25, False)
r=extrude(r, (75, -16, 0), 'ZX', "sketch().push([(0, 75)]).circle(1).finalize()", -3)
