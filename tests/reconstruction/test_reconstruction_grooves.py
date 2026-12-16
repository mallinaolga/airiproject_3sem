"""Anonymous, independently rotated B-reps: seating, not just face contact."""
import cadquery as cq
import numpy as np
import pytest

from assembly.joints.grooves.generate_grooves import Profile, profile_prism
from assembly.design.assembly_geometry import difference_volume, offset_prism
from assembly.design.assembly_validation import transform_part
from assembly.reconstruction.features import extract
from assembly.reconstruction.preparation import scatter
from assembly.reconstruction.matching import pair_candidates
from assembly.reconstruction.search import Budget, Settings, reconstruct
from assembly.reconstruction.evaluation import evaluate


def keyed_pair(kind, clearance=0.):
    options = dict(bottom_width=10.) if kind in ('dovetail','t') else {}
    if kind == 'trapezoid': options['bottom_width'] = 3.
    if kind == 't': options['neck_depth'] = 1.5
    depth = 3. if kind == 'round' else 4.
    if kind == 'round': options['radius'] = depth
    male = Profile(kind,6.,depth,**options)
    # Asymmetric shoulders deliberately shift face area centroids away from
    # the mating root. Only B-reps, no dimensions, are passed to the solver.
    socket = cq.Workplane('XY').box(24,30,12).translate((0,0,-6)).val()
    socket = socket.cut(offset_prism(profile_prism(male,32),clearance).translate((3,0,0))).clean()
    body = cq.Workplane('XY').box(18,30,5).translate((0,0,2.5)).val()
    tongue = body.fuse(profile_prism(male,30).translate((3,0,0))).clean()
    return {'socket':socket,'tongue':tongue}


@pytest.mark.parametrize('kind',['rectangular','v','trapezoid','dovetail','t','round'])
@pytest.mark.parametrize('clearance',[0.,.1])
def test_seated_profiles_from_anonymous_random_poses(kind,clearance):
    parts,reference,truth=scatter(keyed_pair(kind,clearance),271)
    report=reconstruct(parts,Settings(max_seconds=30,max_pair_trials=256,max_solutions=1))
    assert report['installed_parts']==2, report['pair_reports']
    result=evaluate(parts,report,reference,truth=truth,max_seconds=10)
    assert result['matches_reference'], (kind,clearance,result['symmetric_difference_volume'])
    evidence=report['solution']['connections'][0]['evidence']
    assert evidence['type']=='cylinder' or evidence['surface_support']['multiwall']


def test_planar_contact_is_not_multiwall_support():
    from assembly.reconstruction.mating import SurfaceIndex,measure_support
    cube=cq.Workplane('XY').box(10,10,10).val()
    index=SurfaceIndex(extract(cube))
    support=measure_support(index,index,np.eye(3),np.array([0.,0.,10.]),
                            Settings(),Budget(10),exact=True)
    assert support['direction_count']==1
    assert not support['multiwall']


def test_socket_footprints_are_found_with_split_shoulders():
    parts=keyed_pair('rectangular')
    for shape in parts.values():
        features=extract(shape)
        mouths=[o for f in features for o in f.openings]
        assert any(np.linalg.norm(o['origin']-[3,0,0])<1e-5 for o in mouths)


def test_fit_verification_rejects_laterally_shifted_key():
    from assembly.reconstruction.evaluation import verify_connections
    parts,_,_=scatter(keyed_pair('rectangular'),272)
    report=reconstruct(parts,Settings(max_solutions=1))
    from assembly.reconstruction.export import placed_shapes
    shapes=placed_shapes(parts,report['solution'])
    assert all(r['valid'] for r in verify_connections(shapes,report))
    edge=report['solution']['connections'][0]
    # Move along a supporting wall normal while preserving the original
    # shoulder plane. The shoulder alone would still look like a good fit.
    normals=report['solution']['connections'][0]['evidence']['surface_support']['directions']
    axis=np.array(edge['evidence']['axis'])
    lateral=next(np.array(w['normal']) for w in normals if abs(np.dot(w['normal'],axis))<.1)
    shapes[edge['moving']]=shapes[edge['moving']].translate(tuple(lateral*.5))
    assert not all(r['valid'] for r in verify_connections(shapes,report))


def test_three_parts_with_different_keys():
    parts=keyed_pair('rectangular',.1)
    top=Profile('dovetail',8.,3.,bottom_width=11.)
    # Add a second, differently positioned socket to the middle component.
    parts['tongue']=parts['tongue'].cut(offset_prism(profile_prism(top,32),.1).translate((-2,0,5))).clean()
    cap=cq.Workplane('XY').box(14,30,5).translate((0,0,7.5)).val()
    parts['cap']=cap.fuse(profile_prism(top,30).translate((-2,0,5))).clean()
    anonymous,reference,truth=scatter(parts,273)
    report=reconstruct(anonymous,Settings(max_seconds=30,max_pair_trials=256,max_solutions=1))
    assert report['installed_parts']==3
    result=evaluate(anonymous,report,reference,truth=truth,max_seconds=10)
    assert result['matches_reference'], result['symmetric_difference_volume']


def test_coaxial_arcs_on_opposite_sides_do_not_mate():
    from assembly.reconstruction.matching import angular_overlap
    parts=keyed_pair('round')
    a=next(f for f in extract(parts['socket']) if f.kind=='cylinder')
    b=next(f for f in extract(parts['tongue']) if f.kind=='cylinder')
    assert angular_overlap(a,b,np.eye(3))==pytest.approx(np.pi)
    assert angular_overlap(a,b,np.diag([-1.,1.,-1.]))<1e-6


@pytest.mark.parametrize('kind',['rectangular','v','trapezoid','dovetail','t','round'])
def test_groove_scan_finds_extrusion_axis_after_rotation(kind):
    from assembly.reconstruction.grooves import find_grooves
    from scipy.spatial.transform import Rotation
    r=Rotation.from_euler('xyz',[.23,.71,-.42]).as_matrix()
    shape=transform_part(keyed_pair(kind)['socket'],r,np.array([35.,-50.,2.]))
    candidates=find_grooves(shape)
    assert any(abs(np.dot(c['axis'],r[:,1]))>.99999 for c in candidates)
    # A closed bore must not be interpreted as an open silhouette notch.
    bore=cq.Workplane('XY').box(24,30,12).cut(cq.Workplane('XY').circle(3).extrude(20,both=True)).val()
    assert find_grooves(bore)==[]


def test_groove_scan_respects_budget():
    from assembly.reconstruction.grooves import find_grooves
    from assembly.reconstruction.search import Limit
    with pytest.raises(Limit):
        find_grooves(keyed_pair('rectangular')['socket'],budget=Budget(1e-12))


def test_profile_pair_command_excludes_flat_contact():
    from assembly.reconstruction.profile_pairs import detect_profile_pairs
    cube=cq.Workplane('XY').box(10,10,10).val()
    flat=detect_profile_pairs({'a':cube,'b':cube.translate((50,0,0))},max_seconds=15)
    assert flat['counts']['profile_fit_pairs']==0
    result=detect_profile_pairs(scatter(keyed_pair('dovetail',.1),274)[0],max_seconds=15)
    assert result['counts']['profile_fit_pairs']==1
    assert result['ranked_profile_pairs'][0]['best']['profile_surface_direction_count']>=2


def test_collision_witness_is_conservative():
    from assembly.reconstruction.collision import CollisionProbe
    from assembly.design.assembly_validation import overlap_volume
    from scipy.spatial.transform import Rotation
    cube=cq.Workplane('XY').box(10,10,10).val()
    probe=CollisionProbe(cube,1e-5)
    r=Rotation.from_euler('z',.37).as_matrix()
    shift=np.array([2.,1.,0.])
    witness=probe.overlap_lower_bound(probe,r,shift)
    assert 1e-5<witness<=overlap_volume(cube,transform_part(cube,r,shift))
    assert probe.overlap_lower_bound(probe,np.eye(3),np.array([10.-1e-9,0.,0.]))==0.
    assert probe.overlap_lower_bound(probe,r,np.array([25.,0.,0.]))==0.


def test_small_bore_footprint_in_large_round_shoulder():
    plate=cq.Workplane('XY').circle(100).extrude(10).cut(cq.Workplane('XY').circle(.5).extrude(10)).val()
    mouths=[o for f in extract(plate) for o in f.openings]
    assert any(o['area']==pytest.approx(np.pi*.5**2) for o in mouths)
