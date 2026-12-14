"""Geometry integration tests, plus a controlled branch-order test of DFS."""
from dataclasses import replace
import json
import cadquery as cq
import numpy as np
import pytest
from scipy.spatial.transform import Rotation
from assembly.reconstruction.examples import chain, pin_hole
from assembly.reconstruction.features import extract
from assembly.reconstruction.preparation import scatter, prepare, load_inputs
from assembly.reconstruction.search import reconstruct, Settings
from assembly.reconstruction.evaluation import evaluate
from assembly.reconstruction.matching import Candidate
from assembly.design.assembly_geometry import difference_volume
from assembly.design.assembly_validation import transform_part


@pytest.mark.parametrize('count',[2,3,4,5])
def test_randomized_chain(count):
    parts,reference,truth=scatter(chain(count),810+count)
    report=reconstruct(parts,Settings(max_seconds=60,max_solutions=2))
    assert report['installed_parts']==count
    result=evaluate(parts,report,reference,truth=truth)
    assert result['matches_reference']
    assert result['installation_path_checked']
    assert all(c['evidence']['path']['status']=='sampled_clear' for c in report['solution']['connections'])


@pytest.mark.parametrize('clearance',[0,.15])
def test_cylinder_hole(clearance):
    parts,reference,truth=scatter(pin_hole(clearance),30)
    features=[f for s in parts.values() for f in extract(s) if f.kind=='cylinder']
    assert {'inner','outer'}=={f.role for f in features}
    report=reconstruct(parts,Settings(max_solutions=2))
    assert report['solution']['connections'][0]['evidence']['type']=='cylinder'
    assert evaluate(parts,report,reference,truth=truth)['matches_reference']


def test_seed_and_no_reference_input(tmp_path):
    a,_,ta=scatter(chain(2),31); b,_,tb=scatter(chain(2),31)
    assert ta==tb
    assert all(difference_volume(a[n],b[n])<1e-5 for n in a)
    assert ta!=scatter(chain(2),32)[2]
    prepare(chain(2),tmp_path/'case',31)
    # Copy only STEP inputs to another directory; no truth or provenance available.
    import shutil
    shutil.copytree(tmp_path/'case/input',tmp_path/'anonymous')
    report=reconstruct(load_inputs(tmp_path/'anonymous'))
    assert report['installed_parts']==2
    assert report['reference_used_by_search'] is False


def test_ambiguous_alternatives():
    cube=cq.Workplane('XY').box(10,10,10).val()
    parts,_,_=scatter({'a':cube,'b':cube.translate((0,0,10))},45)
    report=reconstruct(parts,Settings(max_solutions=3))
    assert len(report['solutions'])==3
    assert report['correctness']=='not_evaluated_against_reference'


def test_partial_and_impossible():
    spheres={'a':cq.Workplane('XY').sphere(7).val(),'b':cq.Workplane('XY').sphere(3).val()}
    report=reconstruct(scatter(spheres,42)[0])
    assert report['installed_parts']==1 and report['termination']=='candidate_space_exhausted'
    report=reconstruct(scatter(dict(chain(2),extra=spheres['b']),43)[0])
    assert report['installed_parts']==2 and report['dead_ends']>0


@pytest.mark.parametrize('settings,termination',[(Settings(max_states=1),'state_limit'),(Settings(max_seconds=1e-9),'time_limit')])
def test_limits_keep_best(settings,termination):
    snapshots=[]
    report=reconstruct(scatter(chain(3),76)[0],settings,lambda r:snapshots.append(r['installed_parts']))
    assert report['termination']==termination and report['installed_parts']==1
    assert snapshots[0]==1 and snapshots[-1]==1


def test_globally_rotated_reference_without_truth():
    parts,reference,_=scatter(chain(3),113)
    report=reconstruct(parts,Settings(max_seconds=60,max_solutions=1))
    r=Rotation.from_euler('xyz',[.4,.8,-1.2]).as_matrix(); t=np.array([35.,-19.,77.])
    moved={n:transform_part(s,r,t) for n,s in reference.items()}
    result=evaluate(parts,report,moved,max_seconds=60)
    assert result['matches_reference']


def test_collision_free_is_not_correct():
    parts,reference,truth=scatter(chain(2),115)
    report=reconstruct(parts,Settings(max_solutions=1))
    moving=report['solution']['order'][1]
    report['solution']['placements'][moving]['translation'][0]+=200
    result=evaluate(parts,report,reference,truth=truth,max_seconds=10)
    assert result['collision_free'] and not result['matches_reference']
    assert not result['connections_valid']


def test_oversize_cylinder_is_rejected():
    parts=pin_hole(-.3)
    report=reconstruct(scatter(parts,16)[0])
    assert report['installed_parts']==1


def test_exact_fit_only_setting():
    settings=Settings(max_radial_clearance=0,max_solutions=1)
    report=reconstruct(scatter(pin_hole(0),16)[0],settings)
    assert report['installed_parts']==2


def test_cli_export_and_reference_separation(tmp_path):
    from assembly.reconstruction.__main__ import solve
    case=prepare(chain(3),tmp_path/'case',18)
    report=solve(case/'input',tmp_path/'result',Settings(max_solutions=1))
    assert report['installed_parts']==3
    assert len(list((tmp_path/'result').glob('step_*.step')))==3
    assert (tmp_path/'result/final.stl').stat().st_size>100
    assert all(len(cq.importers.importStep(str(p)).val().Solids())==i+1
               for i,p in enumerate(sorted((tmp_path/'result').glob('step_*.step'))))
    with pytest.raises(FileExistsError): solve(case/'input',tmp_path/'result',Settings())


def test_prepare_existing_modified_assembly_keeps_original_separate(tmp_path):
    from assembly.reconstruction.__main__ import main
    from assembly.reconstruction.preparation import save_json
    from assembly.design.decomposition import union
    folder=tmp_path/'assembly'; folder.mkdir()
    parts=pin_hole(.15); components=[]
    for name,shape in parts.items():
        center=np.array(shape.Center().toTuple())
        cq.exporters.export(shape.translate(tuple(-center)),str(folder/(name+'.step')))
        components.append(dict(name=name,step=name+'.step',rotation_matrix=np.eye(3).tolist(),translation=center.tolist()))
    original=cq.Workplane('XY').box(24,18,8,centered=(True,True,False)).val()
    cq.exporters.export(original,str(folder/'original.step')); save_json(folder/'metadata.json',dict(components=components))
    target=tmp_path/'prepared'
    main(['prepare','--assembly',str(folder),'--output',str(target),'--seed','21'])
    restored=union(load_inputs(target/'private/reference_parts').values())
    assert difference_volume(restored,union(parts.values()))<1e-5
    assert difference_volume(restored,original)>1
    assert difference_volume(cq.importers.importStep(str(target/'original.step')).val(),original)<1e-5


def test_hard_timeout_exports_checkpoint(tmp_path,monkeypatch):
    import subprocess
    from assembly.reconstruction import __main__ as cli
    from assembly.reconstruction.preparation import save_json
    case=prepare(chain(2),tmp_path/'case',18); target=tmp_path/'result'
    checkpoint=reconstruct(load_inputs(case/'input'),Settings(max_seconds=1e-9))
    class HungProcess:
        returncode=None
        def __init__(self,*args,**kwargs):
            save_json(target/'search.json',checkpoint)
        def wait(self,timeout=None):
            if self.returncode is None: raise subprocess.TimeoutExpired('geometry-worker',timeout)
            return self.returncode
        def kill(self): self.returncode=-9
    monkeypatch.setattr(cli.subprocess,'Popen',HungProcess)
    result=cli.solve(case/'input',target,Settings(max_seconds=.01))
    assert result['termination']=='hard_time_limit' and result['installed_parts']==1
    assert (target/'final.step').exists()


def test_backtrack_after_third_part_collides_with_base(monkeypatch):
    # Isolate state search from pair ranking. Every supplied pair pose is a real
    # nonintersecting face contact; the bad branch collides ONLY with a third body.
    a=cq.Workplane('XY').box(10,10,10,centered=False).val()
    b=cq.Workplane('XY').box(4,4,8,centered=False).val()
    c=cq.Workplane('XY').box(4,4,4,centered=False).val()
    parts={'a':a,'b':b,'c':c}
    names={id(s):n for n,s in parts.items()}
    # require_solid returns new wrapper objects, so identify shapes by geometry:
    monkeypatch.setattr('assembly.reconstruction.search.require_solid',lambda s,n:s)
    def options(sa,sb,*_):
        pair=(names[id(sa)],names[id(sb)])
        positions={('a','b'):[([10,0,0],20),([10,6,0],10)],('b','c'):[([-4,0,0],5)]}
        return [Candidate(np.eye(3),np.array(t,dtype=float),score,{'type':'controlled_test'}) for t,score in positions.get(pair,[])],{}
    # In the bad branch C occupies x6..10,y0..4,z0..4, inside A.
    # In the second branch C fills the notch; B contacts A above that notch.
    notch=cq.Workplane('XY').box(4,4,4,centered=False).translate((6,6,0)).val()
    parts['a']=a.cut(notch); names={id(s):n for n,s in parts.items()}
    monkeypatch.setattr('assembly.reconstruction.search.pair_candidates',options)
    report=reconstruct(parts,Settings(max_solutions=1))
    assert report['installed_parts']==3
    assert report['global_collisions']>0 and report['dead_ends']>0 and report['backtracks']>0
    assert report['solution']['placements']['b']['translation']==[10.,6.,0.]


@pytest.mark.parametrize('kwargs',[{'max_states':0},{'max_seconds':float('nan')},{'max_pair_options':1.5}])
def test_settings_validation(kwargs):
    with pytest.raises(ValueError): Settings(**kwargs).validate()
