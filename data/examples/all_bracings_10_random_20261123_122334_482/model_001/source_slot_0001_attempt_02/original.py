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
r=extrude(r, (8, 0, 0), 'YZ', "sketch().push([(21, -9)]).rect(32, 10).finalize()", 98)
r=extrude(r, (66, 21, -9), 'YZ', "sketch().push([(21, -9)]).rect(48, 14).finalize()", 11, False)
r=extrude(r, (66, 17, -14), 'XY', "sketch().push([(30.5, 17)]).rect(71, 44).finalize()", -47)
r=extrude(r, (78, 26, -14), 'YZ', "sketch().segment((-21, -14), (4, 2)).arc((-5, 24), (4, 48)).arc((26, 57), (48, 48)).arc((57, 24), (48, 2)).segment((73, -14)).close().assemble().finalize()", 1)
r=extrude(r, (80, 26, 56), 'ZX', "sketch().push([(56, -13)]).rect(72, 186).finalize()", -100)
r=extrude(r, (32, -4, -55), 'ZX', "sketch().push([(-55, 32)]).circle(37).finalize()", -31)
r=extrude(r, (98, 13, -14), 'XY', "sketch().push([(98, 13)]).rect(4, 10).finalize()", -27)
