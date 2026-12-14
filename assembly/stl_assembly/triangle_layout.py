"""Recover poses from STL assemblies that preserve the input triangle streams."""

from functools import lru_cache
from itertools import permutations
from pathlib import Path

import numpy as np
import trimesh

from .geometry import rigid_fit, transform


_ORDERS = np.asarray(list(permutations(range(3))))


def _read_triangles(path):
    # Mesh processing can merge vertices or reverse faces. Preserve the STL
    # triangle stream for this check, independently of the meshes used to plan.
    return np.asarray(trimesh.load_mesh(path, process=False).triangles)


def _edge_lengths(triangles):
    return np.sort(np.linalg.norm(triangles - np.roll(triangles, 1, axis=1), axis=2), axis=1)


def _fit_block(source, target, sample, limit):
    original = source[sample]
    expected = target[sample]
    if np.max(np.abs(_edge_lengths(original) - _edge_lengths(expected))) > limit * 2:
        return None

    source_points = original.reshape(-1, 3)
    target_points = expected.reshape(-1, 3)
    if np.array_equal(source, target):
        return np.eye(4), 0., 0.
    matrix = rigid_fit(source_points, target_points)

    def errors(pose, points, triangles):
        placed = transform(points, pose)
        direct = np.linalg.norm(placed - triangles, axis=2)
        if direct.max() <= limit:
            return direct
        # Compare each triangle as an unordered set of three corners, with
        # one-to-one corner matching. Facet order in the stream stays fixed.
        distances = np.stack([
            np.linalg.norm(placed - triangles[:, order], axis=2) for order in _ORDERS
        ], axis=1)
        best = distances.max(axis=2).argmin(axis=1)
        return distances[np.arange(len(points)), best]

    if errors(matrix, original, expected).max() > limit:
        # A writer may have changed the order of the corners. The largest
        # triangle gives a stable starting frame for each of its six matchings.
        pivot = sample[0]
        for order in _ORDERS:
            candidate = rigid_fit(source[pivot], target[pivot, order])
            if errors(candidate, original, expected).max() <= limit:
                matrix = candidate
                break
        else:
            return None

    residuals = errors(matrix, source, target)
    maximum = float(residuals.max())
    if maximum > limit:
        return None
    return matrix, maximum, float(np.sum(residuals**2))


def recover_triangle_layout(reference_path, input_files, names, tolerance, budget, max_states,
                            *, allow_extras=False):
    """Verify a partition of the entire reference stream, including multiplicity.

    Part names only associate files with output transforms. The placement and
    order of blocks are inferred by rigid triangle matching. A reference with
    a Boolean union or with reordered facets falls through to mesh registration.
    """
    if len(input_files) != len(names):
        return None
    budget.check()
    target = _read_triangles(reference_path)
    inputs = {Path(path).stem: _read_triangles(path) for path in input_files}
    input_triangles = sum(map(len, inputs.values()))
    if set(inputs) != set(names) or input_triangles < len(target):
        return None
    if not allow_extras and input_triangles != len(target):
        return None
    if not np.isfinite(target).all() or any(not np.isfinite(tri).all() for tri in inputs.values()):
        return None

    limit = tolerance / 4
    samples = {}
    by_first_triangle = {}
    for name, triangles in inputs.items():
        cross = np.cross(triangles[:, 1] - triangles[:, 0], triangles[:, 2] - triangles[:, 0])
        pivot = int(np.linalg.norm(cross, axis=1).argmax())
        samples[name] = np.r_[pivot, np.linspace(0, len(triangles) - 1, min(32, len(triangles)), dtype=int)]
        by_first_triangle.setdefault(triangles[0].tobytes(), []).append(name)

    @lru_cache(maxsize=max_states)
    def match(offset, name):
        budget.check()
        source = inputs[name]
        block = target[offset:offset + len(source)]
        pose = _fit_block(source, block, samples[name], limit)
        return pose

    states = 0
    failed = set()

    def visit(offset, remaining):
        nonlocal states
        budget.check()
        if offset == len(target):
            return [] if allow_extras or not remaining else None
        if sum(len(inputs[name]) for name in remaining) < len(target) - offset:
            return None
        key = (offset, remaining)
        if key in failed or states >= max_states + len(inputs):
            return None
        states += 1
        # Prefer an already placed part, then the best geometric fit. This
        # preserves input positions when identical parts fit different blocks.
        exact_names = by_first_triangle.get(target[offset].tobytes(), ())
        checked = set()
        for name in exact_names:
            if name not in remaining or offset + len(inputs[name]) > len(target):
                continue
            end = offset + len(inputs[name])
            pose = match(offset, name)
            if pose is not None and np.array_equal(pose[0], np.eye(4)):
                checked.add(name)
                rest = visit(end, tuple(other for other in remaining if other != name))
                if rest is not None:
                    return [(name, offset, end, pose), *rest]
        options = []
        for name in remaining:
            if name in checked or offset + len(inputs[name]) > len(target):
                continue
            pose = match(offset, name)
            if pose is not None:
                matrix, maximum, _ = pose
                options.append((not np.array_equal(matrix, np.eye(4)), maximum, name, pose))
        for _, _, name, pose in sorted(options, key=lambda row: row[:3]):
            end = offset + len(inputs[name])
            rest = visit(end, tuple(other for other in remaining if other != name))
            if rest is not None:
                return [(name, offset, end, pose), *rest]
        failed.add(key)
        return None

    result = visit(0, tuple(inputs))
    if result is None:
        return None
    poses = {name: pose[0] for name, _, _, pose in result}
    blocks = {name: dict(first_triangle=start, triangles=end - start, max_vertex_error=pose[1])
              for name, start, end, pose in result}
    maximum = max(pose[1] for _, _, _, pose in result)
    rms = float(np.sqrt(sum(pose[2] for _, _, _, pose in result) / (3 * len(target))))
    placement = dict(states=states, unresolved=[], all_parts_placed=len(poses) == len(inputs), reference_verified=True,
        coverage=dict(reference_surface_coverage=1., reference_surface_rms=rms, reference_surface_max=maximum),
        independent_validation=dict(checked=True, passed=True, method='complete_triangle_layout',
            reference_triangles=len(target), vertex_tolerance=limit, parts=blocks,
            coordinate_frame='reference_STL', additional_alignment_applied=False),
        candidate_indices={name: 0 for name in poses}, interrupted=None)
    return poses, placement
