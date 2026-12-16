"""Geometry-derived installation paths against ALL installed components.

No source graph is accepted. Checks are sampled, never continuous certificates.
Smooth thread proxies remain semantically ambiguous; material elasticity is unknown.
"""
from dataclasses import replace
import math
import cadquery as cq
import numpy as np
from scipy.spatial.transform import Rotation
from assembly.design.assembly_geometry import AssemblySettings, sampled_path
from assembly.design.assembly_validation import transform_part, overlap_volume
from .features import extract


def _special(moving,fixed,description,settings,budget):
    r=np.array(description['rotation']); origin=np.array(description['origin'])
    local=lambda s:transform_part(s,r.T,-r.T@origin)
    m=local(moving); stationary=[local(s) for s in fixed]
    # Pair recognizer designates which already installed solid carries the feature.
    pair_index=description['fixed_index']; other=stationary[pair_index]
    donor_moving=description['donor']=='moving'
    donor,receiver=(m,other) if donor_moving else (other,m)
    geometry=AssemblySettings(clearance=min(.999,description['clearance']),min_wall=.1,
        path_steps=settings.path_steps,volume_tolerance=settings.volume_tolerance)
    poses=[]; kind=description['kind']
    if kind=='bayonet':
        from assembly.joints.bayonet import check_bayonet_motion
        parameters={'spec':description['spec']}
        check_bayonet_motion(donor,receiver,parameters,geometry)
        turn=description['spec']['turn_angle']; depth=description['spec']['depth']
        travel=1.2*sum(s.BoundingBox().DiagonalLength for s in [m,*stationary])
        samples=[(d,-turn) for d in np.linspace(travel,0,settings.path_steps+1)]
        samples += [(0,a) for a in np.linspace(-turn,0,settings.path_steps+1)[1:]]
        for distance,angle in samples:
            budget.check()
            rot=Rotation.from_euler('z',angle,degrees=True).as_matrix(); shift=np.array([0.,0.,distance])
            if not donor_moving: rot=rot.T; shift=-rot@shift
            moved=transform_part(m,rot,shift)
            if any(overlap_volume(moved,s)>settings.volume_tolerance for s in stationary):
                return dict(status='blocked',kind=kind,reason='rotation_or_approach_collision')
            rw=r@rot@r.T; tw=origin+r@shift-rw@origin
            poses.append(dict(rotation=rw.tolist(),translation=tw.tolist()))
        mode='axial_then_rotation'
    else:
        from assembly.joints.snap_fit import SnapFitSpec,check_snap_motion,tongue_shape
        spec=SnapFitSpec(**description['spec'])
        checked=check_snap_motion(donor,receiver,{'spec':description['spec']},geometry)
        body=donor.cut(tongue_shape(spec)).clean()
        for sample in checked['poses']:
            budget.check(); offset=np.array([0.,0.,sample['axial_translation']])
            bent=body.fuse(tongue_shape(spec,sample['deflection'])).clean()
            if donor_moving:
                moved=bent.translate(tuple(offset)); obstacles=stationary
            else:
                moved=m.translate(tuple(-offset)); obstacles=list(stationary); obstacles[pair_index]=bent
            if any(overlap_volume(moved,s)>settings.volume_tolerance for s in obstacles):
                return dict(status='blocked',kind=kind,reason='deformation_or_approach_collision')
            shift=r@(offset if donor_moving else -offset)
            poses.append(dict(rotation=np.eye(3).tolist(),translation=shift.tolist(),
                              deflection=sample['deflection'],stage=sample['stage']))
        # Connect the near entry state to separated free space using the existing planner.
        near=moving.translate(tuple(poses[0]['translation']))
        outward=r[:,2]*(1 if donor_moving else -1)
        approach=sampled_path(near,fixed,[outward],geometry)
        if approach['status']!='sampled_clear': return dict(status='blocked',kind=kind,reason='approach_collision')
        start=np.array(poses[0]['translation'])+outward*approach['travel']
        poses.insert(0,dict(rotation=np.eye(3).tolist(),translation=start.tolist(),deflection=0.,stage='far_approach'))
        mode='prescribed_deformation'
    return dict(status='sampled_clear',kind=mode,poses=poses,continuous_path_proven=False,
        geometry_only=True,physical_elasticity_checked=False,physical_strength_checked=False,
        source_metadata_used=False,checked_positions=len(poses))


def check_installation(moving,world,fixed_name,evidence,settings,budget,*,
                       geometry_directions=(),moving_principal_axes=(),fixed_principal_axes=()):
    fixed=list(world.values()); failures=[]
    for desc in evidence.get('recognition',[]):
        if desc['kind'] not in ('bayonet','snap_fit'): continue
        desc=dict(desc,fixed_index=list(world).index(fixed_name))
        try:
            result=_special(moving,fixed,desc,settings,budget)
            if result['status']=='sampled_clear': return result
            failures.append(result)
        except Exception as error:
            from .search import Limit
            if isinstance(error,Limit): raise
            failures.append(dict(kind=desc['kind'],reason=type(error).__name__,detail=str(error)))
    # Do not silently downgrade an identified latch to an unrelated free translation.
    if failures: return dict(status='not_found',special_trials=failures,continuous_path_proven=False)
    directions=[]
    def add_axis(axis):
        axis=np.asarray(axis,float); length=float(np.linalg.norm(axis))
        if length<1e-10:return
        axis=axis/length
        for d in (axis,-axis):
            if not any(np.dot(d,old)>.999999 for old in directions): directions.append(d)
    add_axis(evidence.get('axis',[0.,0.,1.]))
    # Two independent supporting wall normals determine a slot's sliding
    # direction directly, even when it is absent from principal inertia axes.
    walls=evidence.get('surface_support',{}).get('directions',[])
    for i,first in enumerate(walls):
        for second in walls[i+1:]:
            add_axis(np.cross(first['normal'],second['normal']))
    # Principal axes and mating-face normals are computed from anonymous input
    # geometry and rotated into world space by the search worker.
    for axis in moving_principal_axes: add_axis(axis)
    for axis in fixed_principal_axes: add_axis(axis)
    for axis in geometry_directions: add_axis(axis)
    if not geometry_directions:
        for f in extract(moving,budget):
            for v in [f.axis,*f.tangents]: add_axis(v)
    directions=directions[:settings.max_path_directions]
    geometry=AssemblySettings(volume_tolerance=settings.volume_tolerance,path_steps=settings.path_steps)
    trials=[]
    for d in directions:
        budget.check()
        try: result=sampled_path(moving,fixed,[d],geometry)
        except Exception as error:
            from .search import Limit
            if isinstance(error,Limit): raise
            trials.append(dict(direction=d.tolist(),reason=type(error).__name__))
            continue
        if result['status']=='sampled_clear':
            poses=[dict(rotation=np.eye(3).tolist(),translation=(d*x).tolist()) for x in result['distances']]
            return dict(result,kind='linear',poses=poses,source_metadata_used=False,
                geometry_only=True,thread_geometry=False,helical_motion_checked=False,
                semantic_ambiguity=['smooth_cylindrical_fit','symbolic_thread'] if evidence['type']=='cylinder' else [])
        trials.extend(result.get('failed_trials',[]))
    return dict(status='not_found',failed_trials=trials,continuous_path_proven=False)
