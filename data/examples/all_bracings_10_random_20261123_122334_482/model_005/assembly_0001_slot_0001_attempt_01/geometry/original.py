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
r=extrude(r, (0, 0, 99), 'XY', "sketch().push([(13, 16)]).circle(8).finalize()", -156)
r=extrude(r, (13, 16, -55), 'XY', "sketch().push([(13, 16)]).circle(9).finalize()", -32, False)
r=extrude(r, (13, 8, -18), 'ZX', "sketch().push([(-18, 13)]).circle(81).push([(-18, 13)]).circle(43, mode='s').finalize()", -86)
r=extrude(r, (-68, -10, -18), 'ZX', "sketch().arc((-38, -64), (-18, -68), (2, -64)).segment((-12, -72)).arc((-10, -78), (-12, -84)).arc((-18, -86), (-24, -84)).arc((-26, -78), (-24, -72)).close().assemble().finalize()", 88)
r=extrude(r, (-78, 52, -10), 'XY', "sketch().push([(-78, 52)]).rect(32, 8).finalize()", 55)
r=extrude(r, (-68, 48, 41), 'YZ', "sketch().push([(15.5, 41)]).rect(65, 14).finalize()", -4)
r=extrude(r, (-55, 8, 12), 'ZX', "sketch().segment((4, -59), (7, -47)).segment((20, -51)).segment((17, -63)).close().assemble().finalize()", 13)
