"""Score only submitted poses and paths. No registration or planning for the solver."""
from itertools import permutations

import numpy as np
from scipy.sparse import csr_matrix
from scipy.sparse.csgraph import maximum_bipartite_matching
from scipy.spatial import cKDTree

from assembly.stl_assembly.geometry import Budget, MeshQuery, SearchLimit, collision, transform
from assembly.stl_assembly.subset import volume_check
from assembly.stl_assembly.triangle_layout import _fit_block
from assembly.stl_assembly.validation import validate_assignment


def triangle_metrics(actual, target, tolerance, budget):
    """Match triangle multisets even if facet order and vertex winding changed."""
    index = cKDTree(target.mean(axis=1))
    centers = actual.mean(axis=1)
    rows, columns = [], []
    for start in range(0, len(actual), 1024):
        budget.check()
        groups = index.query_ball_point(centers[start:start+1024], tolerance)
        counts = [len(group) for group in groups]
        if not sum(counts):
            continue
        left = np.repeat(np.arange(len(groups)) + start, counts)
        right = np.concatenate(groups).astype(int)
        match = np.zeros(len(left), dtype=bool)
        for corners in permutations(range(3)):
            delta = actual[left] - target[right][:, corners]
            match |= (np.linalg.norm(delta, axis=2) <= tolerance).all(axis=1)
        rows.extend(left[match])
        columns.extend(right[match])
    graph = csr_matrix((np.ones(len(rows)), (rows, columns)), shape=(len(actual), len(target)))
    matched = int((maximum_bipartite_matching(graph, perm_type="column") >= 0).sum())
    return dict(triangle_recall=matched / len(target), triangle_precision=matched / len(actual),
                geometry=matched == len(actual) == len(target))


def check_path(queries, poses, order, directions, scale, tolerance, steps, budget):
    if not all(query.closed for query in queries.values()):
        return "open_mesh", 0
    keys = order or list(poses)
    for i, key in enumerate(keys):
        for other in keys[:i]:
            budget.check()
            if collision(queries[key], poses[key], queries[other], poses[other], tolerance):
                return "final_collision", 0
    if not order:
        return "missing", 0
    for i, key in enumerate(order[1:], 1):
        inward = directions[key] / np.linalg.norm(directions[key])
        distance = scale * 1.5 + np.linalg.norm(queries[key].mesh.extents)
        offsets = np.unique(np.r_[tolerance*np.array([2, 4, 8]), scale*np.array([.002,.005,.01,.025,.05]),
                                  np.linspace(0, distance, steps)[1:]])
        for offset in offsets[::-1]:
            matrix = poses[key].copy()
            matrix[:3, 3] -= inward * offset
            for other in order[:i]:
                budget.check()
                if collision(queries[key], matrix, queries[other], poses[other], tolerance):
                    return "path_collision", i - 1
    return "sampled_clear", len(order)-1


def equivalent_spares(expected, predicted, names, parts, tolerance, budget):
    """Match exchanged copies by rigid congruence, including repeated identical parts."""
    ids = {stem: key for key, stem in names.items()}
    missing = sorted(expected - predicted)
    unexpected = sorted(predicted - expected)
    if len(missing) != len(unexpected):
        return False
    if not missing:
        return True
    pairs = np.zeros((len(missing), len(missing)), dtype=bool)
    for i, original in enumerate(missing):
        source = parts[ids[original]]
        sample = np.r_[source.area_faces.argmax(),
                       np.linspace(0, len(source.faces)-1, min(32, len(source.faces)), dtype=int)]
        for j, spare in enumerate(unexpected):
            budget.check()
            other = parts[ids[spare]]
            if len(source.faces) == len(other.faces):
                pairs[i, j] = _fit_block(source.triangles, other.triangles, sample, tolerance) is not None
    return bool((maximum_bipartite_matching(csr_matrix(pairs)) >= 0).all())


def evaluate(case, target, parts, names, solution, tolerance, settings, metric, seconds):
    poses, extras, order, directions = solution
    budget = Budget(seconds)
    expected = case["extras"]
    result = dict(used=len(poses), extra_count=len(extras), plan="missing", clear_steps=0)
    if expected is not None:
        predicted = {names[key] for key in extras}
        true = set(expected)
        hits = len(true & predicted)
        result.update(extras_exact=true == predicted, hits=hits, actual_extras=len(true),
                      extra_f1=2*hits/(len(predicted)+len(true)) if true or predicted else 1.)
    actual = np.concatenate([transform(parts[key].triangles, pose) for key, pose in poses.items()])
    ref = target.triangles
    scale = float(np.linalg.norm(target.extents))
    a, b = actual.reshape(-1, 3), ref.reshape(-1, 3)
    distances = np.r_[cKDTree(a).query(b)[0], cKDTree(b).query(a)[0]]
    result["vertex_max_relative"] = float(distances.max() / scale)
    result["vertex_rms_relative"] = float(np.sqrt(np.mean(distances**2)) / scale)
    queries = {k: MeshQuery(parts[k], settings.samples, 42+i)
               for i, k in enumerate(parts) if k in poses}
    if metric == "triangles":
        result.update(triangle_metrics(actual, ref, tolerance, budget))
    else:
        reference = MeshQuery(target, max(512, settings.samples*2), 100)
        check = validate_assignment(queries, poses, reference, tolerance, settings, budget)
        volume = volume_check(queries, poses, reference, tolerance)
        result["geometry"] = check["passed"] and volume.get("matches", True)
        result["material_checked"] = check.get("material", {}).get("checked", False)
    if expected is not None:
        result["extras_equivalent"] = equivalent_spares(true, predicted, names, parts, tolerance, budget)
        result["geometry_and_extras"] = result["geometry"] and result["extras_equivalent"]
    if result["geometry"]:
        try:
            result["plan"], result["clear_steps"] = check_path(
                queries, poses, order, directions, scale, tolerance, settings.path_steps, budget)
        except SearchLimit:
            result["plan"] = "judge_timeout"
    else:
        result["plan"] = "geometry_failed"
    result["full_success"] = result["geometry"] and result["plan"] == "sampled_clear"
    return result
