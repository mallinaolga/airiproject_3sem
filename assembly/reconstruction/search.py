"""Bounded DFS on anonymous input solids. NO reference/seed poses are accepted."""
from dataclasses import dataclass, asdict
from copy import deepcopy
import math
import time
import cadquery as cq
import numpy as np
from .features import extract
from .matching import pair_candidates, potentially_compatible, pair_priority, Candidate
from assembly.design.assembly_geometry import require_solid
from assembly.design.assembly_validation import transform_part, overlap_volume


@dataclass(frozen=True)
class Settings:
    max_states: int = 200
    max_seconds: float = 30.
    max_pair_trials: int = 256
    max_pair_options: int = 24
    max_solutions: int = 3
    volume_tolerance: float = 1e-5
    distance_tolerance: float = 1e-5
    face_relative_tolerance: float = .001
    max_radial_clearance: float = .25
    min_contact_coverage: float = .45
    min_mating_patch_coverage: float = .90
    min_expanded_face_area_ratio: float = .10
    min_feature_face_fraction: float = .002
    max_pair_evaluations: int = 512
    max_branch_candidates: int = 96
    max_base_trials: int = 3
    path_steps: int = 16
    max_path_directions: int = 32
    check_paths: bool = True

    def validate(self):
        for key,value in asdict(self).items():
            if key=='check_paths':
                if not isinstance(value,bool): raise ValueError('check_paths must be boolean')
                continue
            if key=='max_radial_clearance' and value==0 and not isinstance(value,bool): continue
            if isinstance(value,bool) or not math.isfinite(value) or value <= 0:
                raise ValueError(f"{key} must be finite and positive")
        if self.min_contact_coverage>1: raise ValueError('min_contact_coverage must be <= 1')
        if self.min_mating_patch_coverage>1: raise ValueError('min_mating_patch_coverage must be <= 1')
        if self.min_expanded_face_area_ratio>1 or self.min_feature_face_fraction>1:
            raise ValueError('expanded face ratios must be <= 1')
        if self.path_steps<2: raise ValueError('path_steps must be >= 2')
        for key in ("max_states","max_pair_trials","max_pair_options","max_solutions",
                    'max_pair_evaluations','max_branch_candidates','max_base_trials','path_steps','max_path_directions'):
            if not isinstance(getattr(self,key),int): raise ValueError(f"{key} must be an integer")


class Limit(Exception): pass


class Budget:
    def __init__(self, seconds): self.start=time.monotonic(); self.seconds=seconds
    def check(self):
        if time.monotonic()-self.start >= self.seconds: raise Limit("time_limit")


def serial_pose(r,t): return dict(rotation=r.tolist(), translation=t.tolist())


def transform_evidence(evidence,r,t):
    result=deepcopy(evidence)
    if 'axis' in result: result['axis']=(r@np.array(result['axis'])).tolist()
    if 'origin' in result: result['origin']=(r@np.array(result['origin'])+t).tolist()
    if 'tangent' in result: result['tangent']=(r@np.array(result['tangent'])).tolist()
    for desc in result.get('recognition',[]):
        desc['rotation']=(r@np.array(desc['rotation'])).tolist()
        desc['origin']=(r@np.array(desc['origin'])+t).tolist()
    for key in ('surface_support','support_proposal'):
        for direction in result.get(key,{}).get('directions',[]):
            direction['normal']=(r@np.asarray(direction['normal'])).tolist()
    return result


def bbox_separate(a,b):
    return any(getattr(a,k+'min')>getattr(b,k+'max')+1e-7 or
               getattr(b,k+'min')>getattr(a,k+'max')+1e-7 for k in ('x','y','z'))


def reconstruct(parts, settings=None, checkpoint=None):
    settings=settings or Settings(); settings.validate()
    if len(parts)<2: raise ValueError("Expected at least two separate solids")
    parts={name:require_solid(shape,name) for name,shape in parts.items()}
    # Geometry-only base choice; stable input name breaks ties, no reference access.
    base=max(parts,key=lambda n:(parts[n].Volume(),n))
    poses={base:(np.eye(3),np.zeros(3))}
    initial=dict(placements={base:serial_pose(*poses[base])}, order=[base], connections=[], score=0.)
    report=dict(status="searching", base=base, requested_parts=len(parts), installed_parts=1,
        solution=initial, solutions=[], states=0, backtracks=0, global_collisions=0,
        dead_ends=0, path_rejections=0, pair_evaluations=0, base_trials=[],
        pair_reports={}, settings=asdict(settings), installation_path_checked=False,
        reference_used_by_search=False, exhaustive=False)
    if checkpoint: checkpoint(report)
    budget=Budget(settings.max_seconds); cache={}; visited=set()
    collision_cache={}; path_cache={}; rank_cache={}; geometry_cache={}
    try:
        features={n:extract(s,budget) for n,s in parts.items()}
        # The principal inertia axes are cheap, rigid-invariant approach
        # hypotheses. Together with the already extracted face normals and
        # edge tangents they cover common groove extrusion directions without
        # re-sectioning every candidate B-rep.
        inertia_axes={}
        for name,shape in parts.items():
            budget.check()
            try:
                _,vectors=np.linalg.eigh(np.asarray(cq.Shape.matrixOfInertia(shape),float))
                inertia_axes[name]=[vectors[:,index]/np.linalg.norm(vectors[:,index]) for index in range(3)]
            except Exception:
                inertia_axes[name]=[]
            budget.check()
        def options(a,b):
            if (a,b) not in cache:
                if (b,a) in cache:
                    inverted=[]
                    for c in cache[b,a]:
                        r=c.rotation.T; t=-r@c.translation
                        evidence=transform_evidence(c.evidence,r,t)
                        evidence['fixed_face'],evidence['moving_face']=evidence['moving_face'],evidence['fixed_face']
                        f=next(f for f in features[a] if f.face_id==evidence['fixed_face'])
                        evidence.update(axis=f.axis.tolist(),origin=f.origin.tolist())
                        for desc in evidence.get('recognition',[]): desc['donor']='fixed' if desc['donor']=='moving' else 'moving'
                        inverted.append(Candidate(r,t,c.score,evidence))
                    cache[a,b]=inverted
                    return inverted
                if not potentially_compatible(features[a],features[b],settings):
                    cache[a,b]=[]; return []
                if report['pair_evaluations']>=settings.max_pair_evaluations: raise Limit('pair_evaluation_limit')
                report['pair_evaluations']+=1
                from .mating import SurfaceIndex
                from .collision import CollisionProbe
                for name in (a,b):
                    if name not in geometry_cache:
                        budget.check()
                        geometry_cache[name]=(SurfaceIndex(features[name]),
                                              CollisionProbe(parts[name],settings.volume_tolerance))
                cache[a,b],counts=pair_candidates(parts[a],parts[b],features[a],features[b],settings,budget,
                                                 (geometry_cache[a],geometry_cache[b]))
                report["pair_reports"][a+"/"+b]=counts
            return cache[a,b]
        def visit(placed, world, order, connections, score):
            budget.check()
            if report["states"] >= settings.max_states: raise Limit("state_limit")
            signature=tuple((n,tuple(np.round(r.flatten(),6)),tuple(np.round(t,5))) for n,(r,t) in sorted(placed.items()))
            if signature in visited: return
            visited.add(signature); report["states"]+=1
            solution=dict(placements={n:serial_pose(r,t) for n,(r,t) in placed.items()},
                          order=list(order), connections=list(connections), score=score)
            if (len(placed),score) > (report["installed_parts"],report["solution"]["score"]):
                report.update(installed_parts=len(placed),solution=solution,base=order[0])
                if checkpoint: checkpoint(report)
            if len(placed)==len(parts):
                report["solutions"].append(solution)
                if len(report["solutions"])>=settings.max_solutions: raise Limit("solution_limit")
                return
            def branch_stream():
                pending=[]
                for b in parts:
                    if b in placed: continue
                    for a in placed:
                        if (a,b) in cache and not cache[a,b]: continue
                        key=tuple(sorted((a,b)))
                        if key not in rank_cache:
                            rank_cache[key]=pair_priority(features[a],features[b],settings)
                        pending.append((rank_cache[key],a,b))
                pending.sort()
                pool=[]; examined=0
                for _,a,b in pending:
                    ra,ta=placed[a]
                    candidates=options(a,b)
                    for c in candidates:
                        pool.append((c.score,a,b,ra@c.rotation,ra@c.translation+ta,
                                     transform_evidence(c.evidence,ra,ta)))
                    examined+=1
                    constrained=any(c.evidence.get('surface_support',{}).get('multiwall') or
                                    c.evidence.get('type')=='cylinder' for c in candidates)
                    # Explore a verified constrained mate immediately. The
                    # previous eager loop could spend the entire time budget
                    # on unrelated pairs before installing even one known key.
                    # Flat-only proposals are compared in small fair batches.
                    if constrained or examined>=3:
                        yield from sorted(pool,key=lambda item:-item[0])
                        pool=[]; examined=0
                yield from sorted(pool,key=lambda item:-item[0])
            progressed=False
            branch_seen=set()
            for value,a,b,r,t,evidence in branch_stream():
                budget.check()
                key=(b,tuple(np.round(r.flatten(),6)),tuple(np.round(t,5)))
                if key in branch_seen: continue
                if len(branch_seen)>=settings.max_branch_candidates:
                    report['branches_truncated']=report.get('branches_truncated',0)+1
                    break
                branch_seen.add(key)
                moved=transform_part(parts[b],r,t)
                colliding=[]
                for n,shape in world.items():
                    budget.check()
                    pose_n=placed[n]
                    def pose_key(p):
                        return tuple(np.round(p[0].ravel(),7)),tuple(np.round(p[1],5))
                    collision_key=(n,pose_key(pose_n),b,pose_key((r,t)))
                    volume=collision_cache.get(collision_key)
                    if volume is None:
                        volume=0. if bbox_separate(shape.BoundingBox(),moved.BoundingBox()) else overlap_volume(shape,moved)
                        collision_cache[collision_key]=volume
                    budget.check()
                    if volume > settings.volume_tolerance: colliding.append(dict(part=n,volume=volume))
                if colliding:
                    report["global_collisions"]+=1
                    if len(report.setdefault("collision_examples",[]))<20:
                        report["collision_examples"].append(dict(moving=b,conflicts=colliding))
                    continue
                if settings.check_paths:
                    from .paths import check_installation
                    world_key=tuple((n,pose_key(placed[n])) for n in sorted(placed))
                    pkey=(b,pose_key((r,t)),a,world_key,repr(evidence.get('recognition',[])))
                    path=path_cache.get(pkey)
                    if path is None:
                        local_directions=([r@v for f in features[b] for v in (f.axis,*f.tangents)] +
                                          [placed[a][0]@v for f in features[a] for v in (f.axis,*f.tangents)])
                        moving_axes=[r@axis for axis in inertia_axes[b]]
                        fixed_axes=[placed[a][0]@axis for axis in inertia_axes[a]]
                        path=check_installation(moved,world,a,evidence,settings,budget,
                            geometry_directions=local_directions,
                            moving_principal_axes=moving_axes,
                            fixed_principal_axes=fixed_axes)
                        path_cache[pkey]=path
                    if path['status']!='sampled_clear':
                        report['path_rejections']+=1
                        if len(report.setdefault('path_failure_examples',[]))<12:
                            report['path_failure_examples'].append(dict(moving=b,fixed=a,path=path))
                        continue
                    evidence=dict(evidence,installation_path_checked=True,path=path)
                edge=dict(fixed=a,moving=b,evidence=evidence)
                progressed=True
                visit(dict(placed,**{b:(r,t)}),dict(world,**{b:moved}),order+[b],connections+[edge],score+value)
                report["backtracks"]+=1
            if not progressed: report['dead_ends']+=1
        for chosen_base in sorted(parts,key=lambda n:(-parts[n].Volume(),n))[:settings.max_base_trials]:
            report['base_trials'].append(chosen_base)
            visit({chosen_base:(np.eye(3),np.zeros(3))},{chosen_base:parts[chosen_base]},[chosen_base],[],0.)
            if report['installed_parts']==len(parts): break
        report["termination"]="candidate_space_exhausted"
    except Limit as error:
        report["termination"]=str(error)
    report.update(status="complete_candidate" if report["installed_parts"]==len(parts) else "partial",
                  elapsed_seconds=time.monotonic()-budget.start,
                  alternatives_found=len(report["solutions"]),
                  correctness="not_evaluated_against_reference")
    report['cache_stats']=dict(pair_entries=len(cache),collision_entries=len(collision_cache),
                               path_entries=len(path_cache),visited_state_signatures=len(visited),
                               geometry_entries=len(geometry_cache))
    report['installation_path_checked']=bool(report['solution']['connections']) and all(
        e['evidence'].get('installation_path_checked',False) for e in report['solution']['connections'])
    report['continuous_path_proven']=False
    if checkpoint: checkpoint(report)
    return report
