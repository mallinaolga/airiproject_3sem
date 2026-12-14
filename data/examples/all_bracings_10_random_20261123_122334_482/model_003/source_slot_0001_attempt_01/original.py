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
r=extrude(r, (96, 0, 0), 'YZ', "sketch().push([(11, -13)]).rect(50, 62).finalize()", -193)
r=extrude(r, (34, 10, -13), 'YZ', "sketch().push([(10, -13)]).rect(88, 106).finalize()", -23, False)
r=extrude(r, (24, 54, 22), 'ZX', "sketch().segment((-63, 13), (-53, 65)).segment((107, 35)).segment((97, -17)).close().assemble().finalize()", 12)
r=extrude(r, (28, 54, 102), 'ZX', "sketch().push([(102, 28)]).circle(1).finalize()", -121)
r=extrude(r, (34, 21, 30), 'YZ', "sketch().push([(21, 30)]).circle(4).finalize()", 33)
r=extrude(r, (24, -18, -66), 'XY', "sketch().segment((19, -14), (27, -13)).segment((29, -22)).segment((21, -23)).close().assemble().finalize()", -41)
