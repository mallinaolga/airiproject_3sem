"""A lug/channel fit must be seated and installed with its inferred rotation."""
import json

import cadquery as cq
import numpy as np
import pytest

from assembly.design.assembly_geometry import AssemblySettings,validate_connection
from assembly.joints.bayonet import build_bayonet
from assembly.design.decomposition import geometric_split
from assembly.reconstruction.evaluation import evaluate
from assembly.reconstruction.preparation import scatter
from assembly.reconstruction.search import Settings,reconstruct


@pytest.mark.parametrize('clearance',[0.,.1])
def test_blind_bayonet_is_not_a_linear_cylinder_fit(clearance):
    lower=cq.Workplane('XY').box(84,74,34,centered=(True,True,False))
    upper=cq.Workplane('XY',origin=(0,0,34)).box(76,66,34,centered=(True,True,False))
    split=geometric_split(lower.union(upper).val(),[0,0,34],[0,0,1])
    geometry=AssemblySettings(clearance=clearance,path_steps=12)
    connection=build_bayonet(split,geometry)
    validate_connection(split,connection,geometry)
    parts,reference,truth=scatter({n:split.world(s) for n,s in connection.components},42)
    report=reconstruct(parts,Settings(max_seconds=60,max_pair_trials=256,max_pair_options=12,
                                      max_solutions=1,path_steps=12))
    assert report['installed_parts']==2
    evidence=report['solution']['connections'][0]['evidence']
    assert evidence['rotation_required']
    assert any(d['kind']=='bayonet' for d in evidence['recognition'])
    path=evidence['path']
    assert path['kind']=='axial_then_rotation' and path['status']=='sampled_clear'
    assert any(np.linalg.norm(np.array(p['rotation'])-np.eye(3))>.1 for p in path['poses'])
    assert np.allclose(path['poses'][-1]['rotation'],np.eye(3))
    assert np.allclose(path['poses'][-1]['translation'],np.zeros(3))
    assert evaluate(parts,report,reference,truth=truth,max_seconds=15)['matches_reference']
