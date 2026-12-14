"""Basic assessment semantics, persisted jobs and desktop wiring."""
from copy import deepcopy
from dataclasses import asdict
import json
from pathlib import Path
import cadquery as cq
import numpy as np
import pytest
from scipy.spatial.transform import Rotation

from assembly.reconstruction.assessment import assess, summarize, write_report
from assembly.reconstruction.examples import chain
from assembly.reconstruction.preparation import prepare, load_inputs, save_json, scatter
from assembly.reconstruction.search import Settings,reconstruct
from assembly.workbench import discover_sources,run_job


@pytest.fixture(scope='module')
def solved():
    parts,reference,truth=scatter(chain(2),18)
    search=reconstruct(parts,Settings(max_seconds=20,max_solutions=1))
    return parts,reference,truth,search


def test_common_checks_do_not_claim_mechanics(solved):
    parts,reference,truth,search=solved
    result,evaluation=assess(parts,search,reference,truth=truth)
    assert result['status']=='basic_checks_passed'
    assert result['checks']['reference']['status']=='pass'
    assert result['metrics']['max_position_error_mm']<1e-5
    assert evaluation['assessment']['metrics']==result['metrics']
    for key in ('constraint_system','degrees_of_freedom','fastener_locking','continuous_path'):
        assert result['checks'][key]['status']=='not_checked'


def test_pose_metrics_in_mm_and_degrees_after_alignment():
    parts={'base':cq.Workplane('XY').box(20,18,16).translate((100,0,0)).val(),
           'moving':cq.Workplane('XY').box(8,6,4).val()}
    identity=np.eye(3).tolist(); zero=[0.,0.,0.]
    report=dict(settings=asdict(Settings()),solution=dict(order=['base','moving'],connections=[],placements={
        'base':dict(rotation=identity,translation=zero),
        'moving':dict(rotation=Rotation.from_euler('z',30,degrees=True).as_matrix().tolist(),translation=[3.,4.,0.])}))
    truth={name:dict(rotation=identity,translation=zero) for name in parts}
    result,evaluation=assess(parts,report,parts,truth=truth)
    moving=next(p for p in result['per_part'] if p['part']=='moving')
    assert moving['position_error_mm']==pytest.approx(5.)
    assert moving['frame_rotation_error_deg']==pytest.approx(30.)
    assert result['metrics']['mean_position_error_mm']==pytest.approx(2.5)
    assert result['checks']['collisions']['status']=='pass'
    assert result['checks']['connected_graph']['status']=='fail'
    assert not evaluation['matches_reference']


@pytest.mark.parametrize('bad',[np.diag([-1.,1.,1.]),np.diag([2.,1.,1.]),np.full((3,3),float('nan'))])
def test_invalid_transform_is_rejected_before_cad(solved,bad):
    parts,reference,truth,original=solved; report=deepcopy(original)
    name=report['solution']['order'][1]; report['solution']['placements'][name]['rotation']=bad.tolist()
    result,_=assess(parts,report,reference,truth=truth)
    assert result['checks']['structure']['status']=='fail'
    assert result['checks']['collisions']['status']=='not_checked'
    assert result['metrics']['verified_connections'] is None
    assert result['status']=='invalid'
    json.dumps(result,allow_nan=False)


def test_no_reference_means_unknown_not_success(solved,tmp_path):
    parts,_,_,report=solved
    result,_=assess(parts,report)
    assert result['status']=='basic_checks_passed'
    assert result['checks']['reference']['status']=='not_checked'
    assert result['metrics']['mean_position_error_mm'] is None
    result['errors']=['<script>bad()</script>']
    write_report(result,tmp_path)
    assert '<script>' not in (tmp_path/'report.html').read_text(encoding='utf-8')
    assert '&lt;script&gt;' in (tmp_path/'report.html').read_text(encoding='utf-8')


def test_graph_precision_and_missing_components(solved):
    parts,_,_,original=solved; report=deepcopy(original)
    a,b=report['solution']['order']; report['solution']['placements'].pop(b); report['solution']['order']=[a]
    report['solution']['connections']=[]
    result,_=assess(parts,report,expected_connections=[[a,b]])
    assert result['metrics']['completeness']==.5
    assert result['metrics']['connection_recall']==0
    assert result['metrics']['connection_precision'] is None
    assert result['missing_parts']==[b]


def test_reassessment_job_does_not_run_solver(solved,tmp_path,monkeypatch):
    parts,reference,truth,report=solved
    case=prepare(chain(2),tmp_path/'source/case',18)
    source=tmp_path/'source/result'; source.mkdir(); save_json(source/'search.json',report)
    def forbidden(*args,**kwargs): raise AssertionError('Reassessment must not run assembly')
    monkeypatch.setattr('assembly.reconstruction.__main__.solve',forbidden)
    config=dict(mode='evaluate',count=0,source=str(tmp_path/'source'),output=str(tmp_path/'output'))
    summary=run_job(config)
    assert summary['processed']==1 and summary['failed']==0 and summary['exact_recoveries']==1
    assert (tmp_path/'output/model_001/result/report.html').exists()
    assert discover_sources(tmp_path/'source')==[('case',case/'input')]
    with pytest.raises(FileExistsError): run_job(config)


def test_generation_failure_is_retained_and_batch_continues(tmp_path,monkeypatch):
    seen=[]
    def build(target,seed,**kwargs):
        seen.append(seed)
        if seed==10: raise ValueError('controlled source rejection')
        target.mkdir(parents=True)
        prepare(chain(2),target/'case',seed)
        save_json(target/'private/generated_joints.json',[])
    monkeypatch.setattr('assembly.reconstruction.pipeline.build_case',build)
    summary=run_job(dict(mode='generate',count=2,seed=10,output=str(tmp_path/'output')))
    assert seen==[10,11]
    assert summary['requested']==2 and summary['processed']==2 and summary['failed']==1
    assert summary['models'][0]['status']=='error' and summary['models'][1]['status']=='prepared'
    assert (tmp_path/'output/model_001/failure.json').exists()
    assert (tmp_path/'output/model_002/generated/case/input').exists()


def test_cancel_before_worker_starts_preserves_empty_result(tmp_path,monkeypatch):
    output=tmp_path/'output'; output.mkdir(); (output/'cancel.request').touch()
    def forbidden(*args,**kwargs): raise AssertionError('Cancelled job must not generate a source')
    monkeypatch.setattr('assembly.reconstruction.pipeline.build_case',forbidden)
    summary=run_job(dict(mode='generate',count=100,output=str(output)))
    assert summary['status']=='cancelled' and summary['processed']==0 and summary['requested']==100


def test_model_root_discovery_skips_auxiliary_pairs_and_archives(tmp_path):
    for folder in ('model_001/case/input','pair_catalog/v/case/input'):
        path=tmp_path/folder; path.mkdir(parents=True); (path/'part.step').touch()
    for folder in ('model_001/result','model_001/result_before_nominal_rotation','pair_catalog/v/result'):
        path=tmp_path/folder; path.mkdir(parents=True); (path/'search.json').write_text('{}')
    assert discover_sources(tmp_path)==[('case',tmp_path/'model_001/case/input')]
    assert discover_sources(tmp_path,'evaluate')==[('result',tmp_path/'model_001/result')]
