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
r=extrude(r, (-118, 0, 0), 'YZ', "sketch().push([(14.5, -3.5)]).rect(25, 33).finalize()", 230)
r=extrude(r, (-33, 15, -3), 'YZ', "sketch().push([(15, -3)]).rect(42, 56).finalize()", 55, False)
r=extrude(r, (-77, 2, 0), 'ZX', "sketch().push([(0, -77)]).rect(48, 48).finalize()", -32)
r=extrude(r, (-84, -12, -25), 'ZX', "sketch().segment((-25, -110), (-25, -58)).segment((-12, -66)).arc((6, -59), (24, -66)).arc((31, -84), (24, -102)).arc((6, -109), (-12, -102)).close().assemble().finalize()", -24)
r=extrude(r, (89, 2, 1), 'ZX', "sketch().push([(1, 89)]).circle(29).finalize()", -20)
r=extrude(r, (60, -16, 1), 'ZX', "sketch().arc((-10, 63), (1, 60), (12, 63)).segment((9, 45)).arc((12, 37), (9, 30)).arc((1, 26), (-7, 30)).arc((-10, 37), (-7, 45)).close().assemble().finalize()", 12)
