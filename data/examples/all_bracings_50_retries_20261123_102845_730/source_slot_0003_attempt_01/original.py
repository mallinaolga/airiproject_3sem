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
r=extrude(r, (0, -38, 0), 'ZX', "sketch().push([(-1, -24)]).circle(11).finalize()", 144)
r=extrude(r, (-24, -13, -1), 'ZX', "sketch().push([(-1, -24)]).circle(18).finalize()", 23, False)
r=extrude(r, (-27, -38, 0), 'YZ', "sketch().push([(-74, 0)]).rect(72, 142).finalize()", -3)
r=extrude(r, (-27, -80, 22), 'ZX', "sketch().push([(22, 5)]).rect(30, 64).finalize()", 34)
r=extrude(r, (-24, 7, 17), 'ZX', "sketch().arc((8, -39), (17, -24), (8, -9)).segment((18, -9)).segment((18, -39)).close().assemble().finalize()", 20)
r=extrude(r, (37, -67, 30), 'YZ', "sketch().push([(-67, 30)]).circle(28).finalize()", 3)
r=extrude(r, (39, -39, 30), 'ZX', "sketch().push([(30, 39)]).circle(2).finalize()", 2)
