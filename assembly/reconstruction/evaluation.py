"""Independent, post-search reference registration and B-rep comparison."""
from itertools import combinations
import time
import numpy as np
from scipy.optimize import linear_sum_assignment
from .features import extract, basis
from .matching import plane_compatible
from .search import Settings, Budget, Limit
from .export import placed_shapes
from assembly.design.assembly_validation import transform_part, overlap_volume
from assembly.design.assembly_geometry import difference_volume
from assembly.design.decomposition import union


def alignments(moving, fixed, settings):
    """Same-facing congruent base surfaces; allow base symmetry and permutation."""
    fixed_features, moving_features=extract(fixed),extract(moving)
    for a in fixed_features:
        for b in moving_features:
            if a.kind != 'plane' or b.kind != 'plane' or not plane_compatible(a,b,settings): continue
            for u in a.tangents:
                for v in b.tangents:
                    for sign in (-1,1):
                        r = basis(sign*u,a.axis)@basis(v,b.axis).T
                        yield r, a.origin-r@b.origin


def verify_connections(shapes, report):
    """Recompute mating evidence in the final world poses, independently of scores."""
    settings=Settings(**report['settings']); rows=[]
    features={n:{f.face_id:f for f in extract(s)} for n,s in shapes.items()}
    for edge in report['solution']['connections']:
        evidence=edge['evidence']; a=features[edge['fixed']][evidence['fixed_face']]
        b=features[edge['moving']][evidence['moving_face']]
        row=dict(fixed=edge['fixed'],moving=edge['moving'],type=evidence['type'],valid=False)
        if a.kind==b.kind=='plane':
            common=a.face.intersect(b.face).Area()
            larger=common/max(a.area,b.area); smaller=common/min(a.area,b.area)
            measure=evidence.get('coverage_measure','congruent_face')
            coverage=larger if measure=='congruent_face' else smaller
            row.update(coverage=larger,smaller_face_coverage=smaller,
                       coverage_measure=measure,valid=bool(np.dot(a.axis,b.axis)<-.999999 and
                       coverage>=evidence.get('required_coverage',1-settings.face_relative_tolerance)))
            if evidence.get('surface_support',{}).get('multiwall'):
                from .mating import SurfaceIndex,measure_support
                support=measure_support(SurfaceIndex(list(features[edge['fixed']].values())),
                    SurfaceIndex(list(features[edge['moving']].values())),np.eye(3),np.zeros(3),
                    settings,Budget(settings.max_seconds),exact=True)
                row['surface_support']=support
                row['valid']=bool(row['valid'] and support['multiwall'])
        elif a.kind==b.kind=='cylinder':
            from .matching import angular_overlap
            hole,pin=(a,b) if a.role=='inner' else (b,a)
            gap=hole.radius-pin.radius
            offset=b.origin-a.origin; start=np.dot(offset,a.axis)
            end=start+np.dot(a.axis,b.axis)*b.length
            engagement=min(a.length,max(start,end))-max(0.,min(start,end))
            row.update(radial_clearance=gap,axial_engagement=engagement,
                angular_engagement=angular_overlap(a,b,np.eye(3)),
                valid=bool({a.role,b.role}=={'inner','outer'} and
                -settings.distance_tolerance<=gap<=settings.max_radial_clearance and
                np.linalg.norm(np.cross(a.axis,b.axis))<1e-6 and
                np.linalg.norm(np.cross(offset,a.axis))<=settings.distance_tolerance and
                engagement>=.8*min(a.length,b.length) and
                angular_overlap(a,b,np.eye(3))>=.8*min(a.angle,b.angle)))
        rows.append(row)
    return rows


def _evaluate_one(parts, report, reference, *, truth=None, max_seconds=30):
    shapes = placed_shapes(parts,report['solution']); tolerance = report['settings']['volume_tolerance']
    intersections = [dict(first=a,second=b,volume=overlap_volume(shapes[a],shapes[b]))
                     for a,b in combinations(shapes,2)]
    checks=verify_connections(shapes,report)
    result = dict(installed_parts=len(shapes), expected_parts=len(reference),
        all_valid=all(s.isValid() and len(s.Solids())==1 for s in shapes.values()),
        intersections=intersections, collision_free=all(c['volume']<=tolerance for c in intersections),
        installation_path_checked=report.get('installation_path_checked',False),
        continuous_path_proven=False, physical_strength_checked=False, connection_checks=checks,
        connections_valid=len(checks)==len(shapes)-1 and all(c['valid'] for c in checks),
        reference_used_by_search=False, symmetric_difference_volume=None,
        matches_reference=False, registration_complete=False)
    budget=Budget(max_seconds); best=float('inf'); seen=set(); registrations=0
    reference_union=union(reference.values()); assembled=union(shapes.values()); base=report['solution']['order'][0]
    def proposals():
        if truth and base in truth:
            p=truth[base]; r=np.array(p['rotation']).T; t=-r@np.array(p['translation'])
            yield r,t
        for fixed in reference.values():
            if abs(fixed.Volume()-shapes[base].Volume()) <= tolerance:
                yield from alignments(shapes[base], fixed, Settings(**report['settings']))
    try:
        for r,t in proposals():
            budget.check()
            key=tuple(np.round(r.flatten(),6))+tuple(np.round(t,5))
            if key in seen: continue
            seen.add(key)
            if len(seen)>256: raise Limit('registration_candidate_limit')
            # Registration must actually align the complete base, not only one face.
            transformed_base=transform_part(shapes[base],r,t)
            same_volume=[s for s in reference.values() if abs(s.Volume()-transformed_base.Volume())<=tolerance]
            try:
                if not any(difference_volume(transformed_base,s)<=tolerance for s in same_volume): continue
            except Exception as error:
                # Imported near-coincident STEP faces can make an OCC Boolean
                # return a null shape. That registration is unconfirmed; do
                # not abort all other candidates or report it as an exact fit.
                result.setdefault('registration_errors',[]).append(type(error).__name__)
                continue
            registrations+=1
            error=difference_volume(transform_part(assembled,r,t),reference_union)
            if error<best:
                best=error
                moved=[transform_part(s,r,t) for s in shapes.values()]
                costs=np.array([[difference_volume(s,q) for q in reference.values()] for s in moved])
                rows,cols=linear_sum_assignment(costs)
                result.update(symmetric_difference_volume=error,
                    global_alignment=dict(rotation=r.tolist(),translation=t.tolist()),
                    component_difference_volumes=costs[rows,cols].tolist(),
                    component_assignment=[dict(reconstructed=list(shapes)[i],reference=list(reference)[j]) for i,j in zip(rows.tolist(),cols.tolist())])
                result['matches_reference']=(len(shapes)==len(reference) and result['all_valid'] and
                    result['collision_free'] and result['connections_valid'] and error<=tolerance and bool(np.all(costs[rows,cols]<=tolerance)))
                if result['matches_reference']: break
        result['registration_complete']=True
        result['registration_termination']='exact_match' if result['matches_reference'] else 'finite_candidates_exhausted'
    except Limit as error: result['registration_termination']=str(error)
    result['registrations_tested']=registrations
    result['interpretation']='reference_match' if result['matches_reference'] else ('partial' if len(shapes)<len(reference) else 'reference_not_matched_within_registration_search')
    return result


def evaluate(parts,report,reference,*,truth=None,max_seconds=30):
    started=time.monotonic()
    result=_evaluate_one(parts,report,reference,truth=truth,max_seconds=max_seconds)
    result['alternatives']=[]
    for index,solution in enumerate(report.get('solutions',[])):
        if solution==report['solution']: continue
        remaining=max_seconds-(time.monotonic()-started)
        if remaining<=0:
            result['alternatives_evaluation_truncated']=True
            break
        alternative=_evaluate_one(parts,dict(report,solution=solution),reference,truth=truth,max_seconds=remaining)
        result['alternatives'].append(dict(index=index,matches_reference=alternative['matches_reference'],
            symmetric_difference_volume=alternative['symmetric_difference_volume'],
            registration_termination=alternative['registration_termination']))
    result['any_retained_alternative_matches']=result['matches_reference'] or any(a['matches_reference'] for a in result['alternatives'])
    result['selected_solution_unchanged_by_evaluation']=True
    from .assessment import summarize
    result['assessment']=summarize(parts,report,result,reference,truth)
    return result
