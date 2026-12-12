"""Bounded placement assignment and reverse disassembly in target coordinates."""
import numpy as np
from .geometry import collision,transform,inverse_points,surface_frame,placed_bounds,SearchLimit


def reference_coverage(queries,poses,reference,tolerance):
    points=reference.points
    distances=np.full(len(points),np.inf)
    for name,matrix in poses.items():
        _,d,_=queries[name].near(inverse_points(points,matrix))
        distances=np.minimum(distances,d)
    return dict(reference_surface_coverage=float(np.mean(distances<=tolerance*1.5)),
                reference_surface_rms=float(np.sqrt(np.mean(distances**2))),
                reference_surface_max=float(distances.max()))


def assign(queries,candidates,reference,tolerance,settings,budget):
    from .validation import validate_assignment
    observable=[n for n in queries if candidates[n]]
    unresolved=[n for n in queries if not candidates[n]]
    best={}; best_coverage=None; best_indices={}; states=0
    pair_cache={}; part_validation_cache={}; rejected=[]; validated=None; cache_hits=0
    def compatible(name,index,other,other_index):
        nonlocal cache_hits
        key=tuple(sorted(((name,index),(other,other_index))))
        if key in pair_cache: cache_hits+=1; return pair_cache[key]
        budget.check()
        pair_cache[key]=not collision(queries[name],candidates[name][index]['matrix'],
                                     queries[other],candidates[other][other_index]['matrix'],tolerance)
        return pair_cache[key]
    def visit(remaining,poses,indices):
        nonlocal best,best_coverage,best_indices,states,validated
        budget.check()
        if states>=settings.max_states: raise SearchLimit('state_limit')
        states+=1
        if len(poses)>len(best): best=dict(poses); best_indices=dict(indices); best_coverage=None
        if not remaining:
            coverage=reference_coverage(queries,poses,reference,tolerance)
            rank=lambda c:(c['reference_surface_coverage'],-c['reference_surface_rms'])
            if best_coverage is None or rank(coverage)>rank(best_coverage):
                best=dict(poses); best_indices=dict(indices); best_coverage=coverage
            if coverage['reference_surface_coverage']<.985: return False
            validation=validate_assignment(queries,poses,reference,tolerance,settings,budget,part_validation_cache)
            if validation['passed']:
                # Never return a previous, equally well-covered but unverified branch.
                best=dict(poses); best_indices=dict(indices); best_coverage=coverage; validated=validation
                return True
            if len(rejected)<12: rejected.append(dict(candidate_indices=dict(indices),validation=validation))
            return False
        # Forward checking chooses the most constrained remaining component.
        viable=[]
        for name in sorted(remaining):
            options=[i for i in range(len(candidates[name]))
                if all(compatible(name,i,other,j) for other,j in indices.items())]
            if not options: return False
            viable.append((len(options),-queries[name].mesh.area,name,options))
        _,_,name,options=min(viable)
        for index in options:
            poses[name]=candidates[name][index]['matrix']; indices[name]=index
            if visit(remaining-{name},poses,indices): return True
            poses.pop(name); indices.pop(name)
        return False
    interrupted=None
    try: accepted=visit(set(observable),{},{}) if observable else False
    except SearchLimit as exc: accepted=False; interrupted=str(exc)
    if best and best_coverage is None: best_coverage=reference_coverage(queries,best,reference,tolerance)
    return best,dict(states=states,unresolved=unresolved,all_parts_placed=len(best)==len(queries),
        reference_verified=bool(accepted and not unresolved),coverage=best_coverage,interrupted=interrupted,
        candidate_indices=best_indices,pair_compatibility_checks=len(pair_cache),pair_cache_hits=cache_hits,
        independent_validation=validated or dict(checked=False,passed=False,reason='no_verified_full_assignment'),
        rejected_assignments=rejected)


def contacts(queries,poses,tolerance,scale,budget):
    names=list(poses); rows=[]
    gap=max(tolerance*4,scale*5e-4)
    for index,a in enumerate(names):
        for b in names[index+1:]:
            budget.check()
            qa,qb=queries[a],queries[b]; ta,tb=poses[a],poses[b]
            ba,bb=placed_bounds(qa,ta),placed_bounds(qb,tb)
            if np.any(ba[0]>bb[1]+gap) or np.any(bb[0]>ba[1]+gap): continue
            points=transform(qa.points,ta)
            local=inverse_points(points,tb)
            _,distance,faces=qb.near(local)
            na=qa.normals@ta[:3,:3].T; nb=qb.mesh.face_normals[faces]@tb[:3,:3].T
            mask=(distance<=gap)&(np.einsum('ij,ij->i',na,nb)<-.5)
            if mask.any():
                rows.append(dict(first=a,second=b,near_surface_samples=int(mask.sum()),
                    approximate_contact_area=float(qa.mesh.area*np.mean(mask)),
                    min_surface_gap=float(distance.min()),joint_type='not_inferred',mechanical_fixation_checked=False))
    return rows


def directions(query,matrix,reference_center):
    _,axes=surface_frame(query.mesh)
    world_axes=(matrix[:3,:3]@axes).T
    values=[*world_axes,*-world_axes,*np.eye(3),*-np.eye(3)]
    radial=transform(query.mesh.centroid[None],matrix)[0]-reference_center
    if np.linalg.norm(radial)>1e-10: values.extend((radial,-radial))
    normals=query.mesh.face_normals@matrix[:3,:3].T
    values.extend(normals[np.argsort(query.mesh.area_faces)[::-1][:24]])
    result=[]
    for vector in values:
        vector=np.asarray(vector); norm=np.linalg.norm(vector)
        if norm<1e-10: continue
        vector=vector/norm
        if any(np.dot(vector,old)>.99995 for old in result): continue
        result.append(vector)
        if len(result)>=24: break
    return result


def _removal_priority(remaining, neighbors, queries):
    """Keep a connected prefix when reversing removal into installation."""
    pending=set(remaining)
    ranks={}
    while pending:
        start=min(pending)
        group={start}
        queue=[start]
        while queue:
            adjacent=(neighbors[queue.pop()] & remaining)-group
            group.update(adjacent)
            queue.extend(adjacent)
        pending.difference_update(group)
        for name in group:
            others=group-{name}
            connected=set()
            if others:
                first=min(others)
                connected.add(first)
                queue=[first]
                while queue:
                    adjacent=(neighbors[queue.pop()] & others)-connected
                    connected.update(adjacent)
                    queue.extend(adjacent)
            ranks[name]=(connected!=others,len(group),queries[name].mesh.area,name)
    return sorted(remaining,key=ranks.__getitem__)


def plan_order(queries,poses,reference,tolerance,settings,budget,*,connections=()):
    if len(poses)!=len(queries): return dict(status='not_checked',reason='Не все положения найдены',order=[],steps=[])
    names=list(poses); states=0; failed=set(); removal=[]
    neighbors={name:set() for name in names}
    for pair in connections:
        first,second=pair['first'],pair['second']
        if first in neighbors and second in neighbors:
            neighbors[first].add(second)
            neighbors[second].add(first)
    scale=float(np.linalg.norm(reference.mesh.extents)); center=reference.mesh.centroid
    world_centers={n:transform(queries[n].mesh.centroid[None],poses[n])[0] for n in names}
    motion_directions={n:directions(queries[n],poses[n],center) for n in names}
    motion_distances={n:np.unique(np.r_[0,tolerance*np.array([2,4,8]),scale*np.array([.002,.005,.01,.025,.05]),
        np.linspace(0,scale*1.5+np.linalg.norm(queries[n].mesh.extents),settings.path_steps)]) for n in names}
    path_cache={}; path_cache_hits=0
    def clear_pair(name,direction_index,other):
        nonlocal path_cache_hits
        key=(name,direction_index,other)
        if key in path_cache: path_cache_hits+=1; return path_cache[key]
        direction=motion_directions[name][direction_index]
        for distance in motion_distances[name][1:]:
            budget.check()
            matrix=poses[name].copy(); matrix[:3,3]+=direction*distance
            if collision(queries[name],matrix,queries[other],poses[other],tolerance):
                path_cache[key]=False; return False
        path_cache[key]=True; return True
    for i,a in enumerate(names):
        for b in names[i+1:]:
            budget.check()
            if queries[a].closed and queries[b].closed and collision(queries[a],poses[a],queries[b],poses[b],tolerance):
                return dict(status='collision_detected',reason=f'Обнаружено проникновение {a} / {b}',order=[],steps=[])
    if not all(q.closed for q in queries.values()):
        return dict(status='not_checked',reason='Для проверки траектории нужны замкнутые STL-компоненты',order=[],steps=[])
    def remove(remaining):
        nonlocal states,path_cache_hits
        budget.check(); states+=1
        if states>settings.max_states or remaining in failed: return None
        if len(remaining)==1: return list(remaining)[0]
        for name in _removal_priority(remaining,neighbors,queries):
            distances=motion_distances[name]
            others=sorted(remaining-{name},key=lambda n:np.linalg.norm(world_centers[n]-world_centers[name]))
            trials=list(enumerate(motion_directions[name]))
            mate=next((other for other in others if other in neighbors[name]),None)
            if mate is not None:
                # Try moving away from the adjacent part along its mating axis
                # before paths that enter sideways and merely avoid overlap.
                outward=world_centers[name]-world_centers[mate]
                trials.sort(key=lambda trial:-np.dot(trial[1],outward))
            for direction_index,direction in trials:
                budget.check()
                if any(path_cache.get((name,direction_index,n)) is False for n in others):
                    path_cache_hits+=1; continue
                if not all(clear_pair(name,direction_index,n) for n in others): continue
                step=dict(part=name,direction=direction.tolist(),distances=distances.tolist(),
                    stationary=sorted(remaining-{name}),kind='linear',status='sampled_clear')
                removal.append(step)
                base=remove(remaining-{name})
                if base is not None: return base
                removal.pop()
        failed.add(remaining); return None
    base=remove(frozenset(names))
    if base is None:
        return dict(status='not_found_within_linear_search',reason='Линейная последовательность не найдена в исследованных направлениях; поворот и деформация не исследованы.',
                    order=[],steps=[],states=states,pair_path_checks=len(path_cache),path_cache_hits=path_cache_hits)
    steps=[]
    for row in reversed(removal):
        name=row['part']; direction=np.asarray(row['direction']); matrices=[]
        for distance in reversed(row['distances']):
            matrix=poses[name].copy(); matrix[:3,3]+=direction*distance
            matrices.append(matrix.tolist())
        steps.append(dict(row,poses=matrices,distances=list(reversed(row['distances'])),direction=(-direction).tolist()))
    return dict(status='sampled_sequence_found',order=[base]+[row['part'] for row in steps],steps=steps,
                states=states,pair_path_checks=len(path_cache),path_cache_hits=path_cache_hits,
                continuous_path_proven=False,rotational_motion_searched=False,elastic_deformation_searched=False)
