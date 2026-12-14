"""STL-only registration in the target frame, including negative kinematic cases."""
import json
from pathlib import Path
import shutil
import numpy as np
import pytest
import trimesh
import cadquery as cq
from scipy.spatial.transform import Rotation

from assembly.stl_assembly import assemble,assemble_with_extras,Settings
from assembly.stl_assembly.geometry import MeshQuery,Budget,collision,load_stl
from assembly.stl_assembly.planning import plan_order,assign
from assembly.stl_assembly.triangle_layout import recover_triangle_layout
from assembly.stl_assembly.validation import check_reference,check_material
from assembly.reconstruction.examples import pin_hole,chain


def dataset(root,kind='pin',fused=False,remesh=False,scattered=True,count=3):
    root.mkdir(); folder=root/'input'; folder.mkdir()
    shapes=pin_hole(.1) if kind=='pin' else chain(count)
    target=Rotation.from_euler('xyz',[.2,-.4,.15]).as_matrix()
    global_matrix=np.eye(4); global_matrix[:3,:3]=target; global_matrix[:3,3]=[71,-38,23]
    expected={}; rng=np.random.default_rng(20261207)
    for i,shape in enumerate(shapes.values()):
        path=root/f'fixture_{i}.stl'; cq.exporters.export(shape,str(path))
        mesh=trimesh.load_mesh(path); mesh.apply_transform(global_matrix)
        name=f'piece_{i}'; expected[name]=mesh.copy()
        if scattered:
            matrix=np.eye(4); matrix[:3,:3]=Rotation.random(random_state=rng).as_matrix(); matrix[:3,3]=rng.uniform(-100,100,3)
            mesh.apply_transform(matrix)
        mesh.export(folder/(name+'.stl'))
    reference=trimesh.util.concatenate(list(expected.values()))
    if fused:
        values=list(shapes.values()); solid=values[0]
        for value in values[1:]: solid=solid.fuse(value)
        path=root/'fused_fixture.stl'; cq.exporters.export(solid,str(path))
        reference=trimesh.load_mesh(path); reference.apply_transform(global_matrix)
    if remesh: reference=reference.subdivide()
    reference.export(root/'reference.stl')
    # Unrelated metadata must have no effect on a solver which reads STL only.
    (folder/'truth.json').write_text('{deliberately invalid: never read}')
    (folder/'ignore.step').write_text('not a STEP model')
    return root/'reference.stl',folder,expected


def assert_positions(report,folder,expected,output):
    assert report['geometry_matched_within_tolerance'],report
    assert report['mesh_only'] and not report['step_inputs_used'] and not report['pose_ground_truth_used']
    assert report['guided_by_reference'] and report['coordinate_frame']=='reference_STL'
    assert report['placement']['independent_validation']['passed']
    assert report['export_coordinate_check']['passed']
    assert report['export_coordinate_check']['additional_alignment_applied'] is False
    assert report['export_coordinate_check']['assembly']['within_tolerance']
    saved_assembly=trimesh.load_mesh(output/'assembled.stl')
    reference_bounds=np.array([np.min([m.bounds[0] for m in expected.values()],axis=0),
                               np.max([m.bounds[1] for m in expected.values()],axis=0)])
    assert np.max(np.abs(saved_assembly.bounds-reference_bounds))<report['tolerance']*2
    for name,row in report['transforms'].items():
        rotation=np.asarray(row['rotation'])
        assert np.allclose(rotation.T@rotation,np.eye(3),atol=1e-6) and np.linalg.det(rotation)>0
        mesh=trimesh.load_mesh(folder/(name+'.stl')); mesh.apply_transform(row['matrix'])
        points,_=trimesh.sample.sample_surface(mesh,150,seed=12)
        _,distance,_=trimesh.proximity.closest_point(expected[name],points)
        assert np.max(distance)<report['tolerance']*2
        saved=trimesh.load_mesh(output/'components'/(name+'.stl'))
        points,_=trimesh.sample.sample_surface(saved,150,seed=921)
        _,distance,_=trimesh.proximity.closest_point(expected[name],points)
        assert np.max(distance)<report['tolerance']*2


@pytest.mark.parametrize('fused',[False,True])
def test_random_poses_and_exterior_only_reference(tmp_path,fused):
    reference,parts,expected=dataset(tmp_path/'case',kind='chain',fused=fused)
    report=assemble(reference,parts,tmp_path/'result',Settings(max_seconds=60,samples=128,max_triangle_seeds=600,path_steps=12))
    assert_positions(report,parts,expected,tmp_path/'result')
    assert (tmp_path/'result/reference.stl').read_bytes()==reference.read_bytes()
    assert report['assembly_plan']['status']=='sampled_sequence_found'
    assert len(report['assembly_plan']['order'])==3
    assert (tmp_path/'result/assembly_steps/step_002.stl').is_file()
    folder = tmp_path / 'result/trajectories'
    view_index = json.loads((folder / 'index.json').read_text(encoding='utf-8'))
    assert (folder / 'index.html').is_file()
    assert len(view_index['steps']) == 2
    for number, (step, view) in enumerate(zip(report['assembly_plan']['steps'], view_index['steps']), 1):
        assert np.allclose(step['poses'][-1],report['transforms'][step['part']]['matrix'])
        assert view['stationary'] == view_index['order'][:number]
        assert view['receiver'] in view['stationary']
        poses = np.asarray(step['poses'])
        assert np.allclose(view['offsets'], poses[:, :3, 3] - poses[-1, :3, 3])
        direction = np.asarray(view['direction'])
        tip = np.asarray(view['arrow_end'])
        arrow = tip - np.asarray(view['arrow_start'])
        assert np.linalg.norm(np.cross(arrow, direction)) < 1e-8 and np.dot(arrow, direction) > 0
        arrow_mesh = trimesh.load_mesh(folder / view['arrow'])
        assert np.max(arrow_mesh.vertices @ direction) == pytest.approx(tip @ direction, abs=1e-4)
        assert (folder / view['path']).is_file()
        saved = trimesh.load_mesh(folder / view['assembled'], process=False)
        assert len(saved.faces) == sum(len(expected[n].faces) for n in view_index['order'][:number+1])


def test_different_tessellation_and_existing_coordinates(tmp_path):
    reference,parts,expected=dataset(tmp_path/'case',remesh=True,scattered=False)
    report=assemble(reference,parts,tmp_path/'result',Settings(max_seconds=60,samples=128,max_triangle_seeds=300))
    assert_positions(report,parts,expected,tmp_path/'result')
    assert report['placement']['coverage']['reference_surface_coverage']>.99


def test_identical_parts_cannot_occupy_same_slot(tmp_path):
    root=tmp_path/'case'; root.mkdir(); parts=root/'parts'; parts.mkdir()
    box=trimesh.creation.box([8,6,4]); copies=[box.copy(),box.copy()]; copies[1].apply_translation([8,0,0])
    trimesh.util.concatenate(copies).export(root/'reference.stl')
    for i,mesh in enumerate(copies):
        matrix=np.eye(4); matrix[:3,:3]=Rotation.from_euler('xyz',[.2+i,.5,.7]).as_matrix(); matrix[:3,3]=[40*i,12,30]
        mesh.apply_transform(matrix); mesh.export(parts/f'part_{i}.stl')
    report=assemble(root/'reference.stl',parts,tmp_path/'result',Settings(max_seconds=30,samples=96,max_triangle_seeds=400))
    assert report['geometry_matched_within_tolerance']
    centers=[trimesh.load_mesh(tmp_path/'result/components'/f'part_{i}.stl').centroid for i in range(2)]
    assert np.linalg.norm(centers[0]-centers[1])==pytest.approx(8,abs=.01)


def test_unrelated_component_is_not_reported_as_recovered(tmp_path):
    reference,parts,expected=dataset(tmp_path/'case')
    trimesh.creation.icosphere(subdivisions=1,radius=80).export(parts/'extra.stl')
    report=assemble(reference,parts,tmp_path/'result',Settings(max_seconds=40,samples=96,max_triangle_seeds=200))
    assert not report['geometry_matched_within_tolerance']
    assert report['status']=='unresolved'
    assert report['assembly_plan']['status']=='not_checked'


def test_deadline_keeps_report_and_does_not_invent_sequence(tmp_path):
    reference,parts,_=dataset(tmp_path/'case')
    report=assemble(reference,parts,tmp_path/'result',Settings(max_seconds=1e-9))
    assert report['termination']=='time_limit'
    assert not report['geometry_matched_within_tolerance']
    assert report['assembly_plan']['order']==[]
    assert json.loads((tmp_path/'result/stl_report.json').read_text(encoding='utf-8'))['termination']=='time_limit'


def test_sealed_cage_has_no_linear_disassembly(tmp_path):
    solid=cq.Workplane('XY').box(10,10,10).cut(cq.Workplane('XY').box(6,6,6)).val()
    path=tmp_path/'cage.stl'; cq.exporters.export(solid,str(path))
    cage=trimesh.load_mesh(path); ball=trimesh.creation.icosphere(subdivisions=1,radius=1)
    queries={'cage':MeshQuery(cage,96),'ball':MeshQuery(ball,96)}
    reference=MeshQuery(trimesh.util.concatenate([cage,ball]),96)
    plan=plan_order(queries,{n:np.eye(4) for n in queries},reference,.002,Settings(path_steps=24),Budget(30))
    assert plan['status']=='not_found_within_linear_search'
    assert plan['order']==[]


def test_open_mesh_never_gets_a_verified_installation_path():
    box=trimesh.creation.box([3,4,5]); open_mesh=trimesh.Trimesh(vertices=box.vertices,faces=box.faces[:-2],process=True)
    queries={'open':MeshQuery(open_mesh,64),'closed':MeshQuery(box,64)}
    plan=plan_order(queries,{n:np.eye(4) for n in queries},MeshQuery(box,64),.001,Settings(),Budget(5))
    assert plan['status']=='not_checked'
    assert 'замкнутые' in plan['reason']


def test_thin_crossing_bars_have_penetration_even_without_inside_vertices():
    a=trimesh.creation.box([100,.002,.002]); b=trimesh.creation.box([.002,100,.2])
    qa,qb=MeshQuery(a,32),MeshQuery(b,32)
    assert not qb.deep_inside(a.vertices,1e-5).any()
    assert not qa.deep_inside(b.vertices,1e-5).any()
    assert collision(qa,np.eye(4),qb,np.eye(4),1e-5)


def test_zero_area_stl_faces_do_not_change_valid_geometry(tmp_path):
    box=trimesh.creation.box([3,4,5])
    broken=trimesh.Trimesh(vertices=box.vertices,faces=np.vstack([box.faces,[[0,0,1]]]),process=False)
    path=tmp_path/'zero_area.stl'; broken.export(path)
    loaded=load_stl(path)
    assert len(loaded.faces)==len(box.faces)
    assert np.all(loaded.area_faces>0)
    assert loaded.volume==pytest.approx(box.volume)


def test_single_stl_with_scattered_shells_is_supported(tmp_path):
    reference,parts,_=dataset(tmp_path/'case')
    combined=trimesh.util.concatenate([trimesh.load_mesh(p) for p in sorted(parts.glob('*.stl'))])
    folder=tmp_path/'combined'; folder.mkdir(); combined.export(folder/'scattered.stl')
    report=assemble(reference,folder,tmp_path/'result',Settings(max_seconds=40,samples=96,max_triangle_seeds=300))
    assert report['requested_parts']==2 and report['geometry_matched_within_tolerance']


def test_triangle_layout_recovers_all_parts_even_with_reference_interference(tmp_path):
    parts = tmp_path / 'parts'
    parts.mkdir()
    first = trimesh.creation.box([4, 6, 8])
    second = trimesh.creation.box([3, 5, 7])
    second.apply_translation([1, 0, 0])
    reference = tmp_path / 'reference.stl'
    # Reverse the relative order of names and make the target blocks overlap.
    trimesh.util.concatenate([second, first]).export(reference)
    expected = {'a': first, 'z': second}
    for angle, (name, mesh) in enumerate(expected.items(), 1):
        scattered = mesh.copy()
        matrix = np.eye(4)
        matrix[:3, :3] = Rotation.from_euler('xyz', [.2 * angle, -.8, .7]).as_matrix()
        matrix[:3, 3] = [40 * angle, 12, 30]
        scattered.apply_transform(matrix)
        scattered.export(parts / (name + '.stl'))
    output = tmp_path / 'result'
    report = assemble(reference, parts, output, Settings(max_seconds=20))
    assert_positions(report, parts, expected, output)
    assert report['placement_method'] == 'complete_triangle_layout'
    assert report['placement']['independent_validation']['reference_triangles'] == 24
    assert report['assembly_plan']['status'] == 'collision_detected'
    assert report['assembly_plan']['reference_layout_has_interference']
    assert report['assembly_plan']['order'] == []


def test_triangle_layout_rejects_a_different_component_with_same_triangle_count(tmp_path):
    inputs = [tmp_path / 'x.stl', tmp_path / 'y.stl']
    first = trimesh.creation.box([2, 3, 4])
    second = trimesh.creation.box([5, 6, 7])
    second.apply_translation([10, 0, 0])
    reference = tmp_path / 'ref.stl'
    trimesh.util.concatenate([first, second]).export(reference)
    first.export(inputs[0])
    trimesh.creation.box([5, 6, 8]).export(inputs[1])
    assert recover_triangle_layout(reference, inputs, ['x', 'y'], .001, Budget(5), 50) is None


def tabbed_case(tmp_path):
    shape=cq.Workplane('XY').box(100,80,20).union(cq.Workplane('XY').box(.3,.4,2).translate((42,33,11))).val()
    path=tmp_path/'tabbed.stl'; cq.exporters.export(shape,str(path)); mesh=trimesh.load_mesh(path)
    anchor=trimesh.creation.box([8,10,12]); anchor.apply_translation([200,0,0])
    queries={'tabbed':MeshQuery(mesh,96),'anchor':MeshQuery(anchor,96)}
    reference=MeshQuery(trimesh.util.concatenate([mesh,anchor]),512,100)
    wrong=np.eye(4); wrong[:3,:3]=np.diag([-1.,-1.,1.])
    return queries,reference,wrong


def test_small_tab_rejects_first_wrong_pose_and_tries_next(tmp_path):
    queries,reference,wrong=tabbed_case(tmp_path)
    candidates={'tabbed':[dict(matrix=wrong,target_shell=None,score=1100),dict(matrix=np.eye(4),target_shell=None,score=1099)],
                'anchor':[dict(matrix=np.eye(4),target_shell=None,score=1100)]}
    poses,report=assign(queries,candidates,reference,.001,Settings(validation_samples=128),Budget(20))
    assert report['reference_verified']
    assert np.allclose(poses['tabbed'],np.eye(4))
    assert report['rejected_assignments'][0]['validation']['failure']=='component_outside_reference'
    assert report['independent_validation']['passed']


def test_reference_feature_check_catches_a_tiny_missing_protrusion(tmp_path):
    queries,reference,wrong=tabbed_case(tmp_path)
    result=check_reference(queries,{'tabbed':wrong,'anchor':np.eye(4)},reference,.001,128,Budget(10))
    assert not result['passed']
    assert result['features']['covered_points']<result['features']['points']


def test_equal_shell_seed_ids_do_not_forbid_nonoverlapping_correct_poses():
    a=trimesh.creation.box([3,4,5]); b=trimesh.creation.box([6,7,8]); b.apply_translation([20,0,0])
    queries={'a':MeshQuery(a,64),'b':MeshQuery(b,64)}
    reference=MeshQuery(trimesh.util.concatenate([a,b]),128)
    candidates={n:[dict(matrix=np.eye(4),target_shell=0,score=1)] for n in queries}
    poses,report=assign(queries,candidates,reference,.001,Settings(validation_samples=128),Budget(15))
    assert report['reference_verified'] and len(poses)==2


def test_internal_material_is_checked_even_with_matching_outer_surface(tmp_path):
    hollow=cq.Workplane('XY').box(10,10,10).cut(cq.Workplane('XY').box(8,8,8)).val()
    path=tmp_path/'hollow.stl'; cq.exporters.export(hollow,str(path))
    shell=trimesh.load_mesh(path); solid=trimesh.creation.box([10,10,10]); anchor=trimesh.creation.box([6,6,6]); anchor.apply_translation([30,0,0])
    queries={'shell':MeshQuery(shell,64),'anchor':MeshQuery(anchor,64)}
    reference=MeshQuery(trimesh.util.concatenate([solid,anchor]),128)
    result=check_material(queries,{n:np.eye(4) for n in queries},reference,.001,128,Budget(10))
    assert result['checked'] and not result['passed']


@pytest.mark.parametrize('fused,count', [(False, 6), (True, 3)])
def test_select_subset_and_lay_out_spares(tmp_path, fused, count):
    reference, parts, expected = dataset(tmp_path / 'case', kind='chain', count=count, fused=fused)
    shutil.copyfile(parts / 'piece_0.stl', parts / 'zz_duplicate.stl')
    trimesh.creation.box([100, 4, 3]).export(parts / 'zz_unrelated.stl')
    output = tmp_path / 'result'
    report = assemble_with_extras(reference, parts, output,
        Settings(max_seconds=60, samples=128, max_triangle_seeds=600, path_steps=12))
    assert report['saved_geometry_matched_within_tolerance'], report
    selection = report['selection']
    assert selection['status'] == 'verified'
    assert selection['extra_parts'] == ['zz_duplicate', 'zz_unrelated']
    assert selection['used_parts'] == sorted(expected)
    assert report['requested_parts'] == count + 2
    assert report['installed_parts'] == count
    assert report['placement_method'] == ('surface_registration' if fused else 'complete_triangle_layout')
    assert set(report['assembly_plan']['order']) == set(expected)
    assert len(report['assembly_plan']['steps']) == count - 1
    assert set(report['transforms']) == set(expected)
    assert (output / 'trajectories/index.html').is_file()
    assert_positions(report, parts, expected, output)

    assembled = trimesh.load_mesh(output / 'assembled.stl', process=False)
    scene = trimesh.load_mesh(output / 'assembled_with_extras.stl', process=False)
    assert np.array_equal(scene.triangles[:len(assembled.faces)], assembled.triangles)
    right = assembled.bounds[1, 0]
    offset = len(assembled.faces)
    for name in selection['scene']['order']:
        original = trimesh.load_mesh(parts / (name + '.stl'))
        spare = trimesh.load_mesh(output / 'extras' / (name + '.stl'), process=False)
        assert np.allclose(original.extents, spare.extents, atol=1e-4)
        assert spare.bounds[0, 0] > right
        assert np.array_equal(scene.triangles[offset:offset+len(spare.faces)], spare.triangles)
        right = spare.bounds[1, 0]
        offset += len(spare.faces)
    assert len(scene.faces) == offset
    colored = trimesh.load_mesh(output / 'assembled_with_extras.ply', process=False)
    assert np.all(colored.visual.face_colors[:len(assembled.faces)] == [68, 130, 220, 255])
    assert np.all(colored.visual.face_colors[len(assembled.faces):] == [240, 145, 52, 255])
    assert 'assembled_with_extras.stl' in (output / 'report.html').read_text(encoding='utf-8')


def test_missing_required_piece_does_not_label_inputs_as_spares(tmp_path):
    reference, parts, _ = dataset(tmp_path / 'case', kind='chain', remesh=True)
    (parts / 'piece_2.stl').unlink()
    trimesh.creation.box([400, 200, 200]).export(parts / 'unrelated.stl')
    output = tmp_path / 'result'
    report = assemble_with_extras(reference, parts, output,
        Settings(max_seconds=40, samples=96, max_triangle_seeds=300))
    assert report['status'] == 'unresolved'
    assert report['selection']['unresolved_parts'] == ['piece_0', 'piece_1', 'unrelated']
    assert not report['selection']['extra_parts']
    assert not (output / 'assembled_with_extras.stl').exists()
    assert not (output / 'trajectories').exists()
