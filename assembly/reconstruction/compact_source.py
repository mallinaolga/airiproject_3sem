"""Small CADGen preset for quick reconstruction trials; no hand-built solids."""
from cadgen.cad import CADFactory
from cadgen.extrude import TwoExtrudesFactory
from cadgen.sketch import SketchFactory

cad_factory=CADFactory(factories=[dict(
    factory=TwoExtrudesFactory(SketchFactory(1,1,[1.0],0.0,from_sketchgraph=False,
        from_sketchgraph_probability=0.0),second_new_sketch_probability=0.0),
    plane=0,probability=1.,n_times=1)],world_size=120,max_string_length=6000,
    n_retries=3,n_extrude_retries=3)
