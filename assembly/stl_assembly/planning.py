"""Bounded placement assignment and reverse disassembly in target coordinates."""
import numpy as np

from .grid import escape
from .motion import clear_segment, straight_path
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


def _enclosed(inner, pose, outer, fixed, tol):
    # A nested closed shell separates a sealed cavity from the exterior.
    # An open channel has a connected boundary and must still be searched.
    if outer.mesh.body_count < 2:
        return False
    point = inverse_points(transform(inner.vertices[:1], pose), fixed)
    for shell in outer.mesh.split(only_watertight=False, repair=False):
        if not shell.is_watertight:
            continue
        low, high = shell.bounds
        if np.all(point > low + tol) and np.all(point < high - tol):
            if shell.contains(point)[0] and shell.nearest.on_surface(point)[1][0] > tol:
                return True
    return False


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
    spacing = scale / settings.path_steps
    bounds = {n: placed_bounds(queries[n], poses[n]) for n in names}
    boxes = np.stack(list(bounds.values()))
    envelope = np.array([boxes[:, 0].min(axis=0), boxes[:, 1].max(axis=0)])
    path_cache = {}
    path_cache_hits = grid_states = 0

    def clear_pair(name, direction_index, other, path):
        nonlocal path_cache_hits
        key = (name, direction_index, other)
        if key in path_cache:
            path_cache_hits += 1
            return path_cache[key]
        path_cache[key] = clear_segment(
            queries[name], poses[name], queries[other], poses[other],
            *path, tolerance, spacing, budget
        )
        return path_cache[key]

    for i,a in enumerate(names):
        for b in names[i+1:]:
            budget.check()
            if queries[a].closed and queries[b].closed and collision(queries[a],poses[a],queries[b],poses[b],tolerance):
                return dict(status='collision_detected',reason=f'Обнаружено проникновение {a} / {b}',order=[],steps=[])
    if not all(q.closed for q in queries.values()):
        return dict(status='not_checked',reason='Для проверки траектории нужны замкнутые STL-компоненты',order=[],steps=[])
    for a in names:
        for b in names:
            if a == b or not np.all(bounds[a][0] > bounds[b][0]) or not np.all(bounds[a][1] < bounds[b][1]):
                continue
            budget.check()
            if _enclosed(queries[a], poses[a], queries[b], poses[b], tolerance):
                return dict(status='not_found_within_search', reason=f'{a} внутри замкнутой оболочки {b}',
                            order=[], steps=[], grid_states=0)

    def routes(remaining):
        nonlocal grid_states
        ranked = _removal_priority(remaining, neighbors, queries)
        tried = set()
        for name in ranked:
            others = sorted(remaining - {name}, key=lambda n: (
                np.linalg.norm(world_centers[n] - world_centers[name]), n))
            trials = list(enumerate(motion_directions[name]))
            mate = next((other for other in others if other in neighbors[name]), None)
            if mate is not None:
                outward = world_centers[name] - world_centers[mate]
                trials.sort(key=lambda trial: -np.dot(trial[1], outward))
            for index, direction in trials:
                path = straight_path(bounds[name], envelope, direction, scale)
                if all(clear_pair(name, index, other, path) for other in others):
                    tried.add(name)
                    yield name, path
                    # The next state depends only on the remaining parts.
                    break

        for name in ranked:
            if name in tried:
                continue
            if grid_states >= settings.max_states:
                return
            others = sorted(remaining - {name})

            def clear(start, end):
                return all(clear_segment(queries[name], poses[name], queries[n], poses[n],
                                         start, end, tolerance, spacing, budget) for n in others)

            path, count = escape(bounds[name], np.stack([bounds[n] for n in others]),
                                 tolerance, settings.max_states - grid_states, clear, budget)
            grid_states += count
            if path is not None and all(clear(a, b) for a, b in zip(path, path[1:])):
                yield name, path

    def remove(remaining):
        nonlocal states
        budget.check()
        if states >= settings.max_states or remaining in failed:
            return None
        states += 1
        if len(remaining) == 1:
            return next(iter(remaining))
        for name, path in routes(remaining):
            base = remove(remaining - {name})
            if base is not None:
                removal.append((name, path, sorted(remaining - {name})))
                return base
        failed.add(remaining)
        return None

    base = remove(frozenset(names))
    stats = dict(states=states, grid_states=grid_states, pair_path_checks=len(path_cache),
                 path_cache_hits=path_cache_hits, continuous_path_proven=False,
                 rotational_motion_searched=False, elastic_deformation_searched=False)
    if base is None:
        return dict(status='not_found_within_search',
                    reason='В пределах лимита не найден прямой путь или обход по сетке.',
                    order=[], steps=[], **stats)
    steps = []
    for name, path, stationary in removal:
        direction = -path[-2] / np.linalg.norm(path[-2])
        matrices = np.repeat(poses[name][None], len(path), axis=0)
        matrices[:, :3, 3] += path
        lengths = np.linalg.norm(np.diff(path, axis=0), axis=1)
        steps.append(dict(part=name, stationary=stationary, status='sampled_clear',
                          kind='linear' if len(path) == 2 else 'grid',
                          direction=direction.tolist(), offsets=path.tolist(),
                          distances=np.r_[np.cumsum(lengths[::-1])[::-1], 0].tolist(),
                          poses=matrices.tolist()))
    return dict(status='sampled_sequence_found', order=[base] + [s['part'] for s in steps],
                steps=steps, **stats)


def plan_poses(target, parts, poses, tol, settings, budget):
    """Plan for an already assembled subset. Never change its poses or membership."""
    from .geometry import MeshQuery

    queries = {
        k: MeshQuery(mesh, settings.samples, 42 + i)
        for i, (k, mesh) in enumerate(parts.items())
        if k in poses
    }
    reference = MeshQuery(target)
    scale = float(np.linalg.norm(target.extents))
    pairs = contacts(queries, poses, tol, scale, budget)
    return plan_order(
        queries, poses, reference, tol, settings, budget, connections=pairs
    )
