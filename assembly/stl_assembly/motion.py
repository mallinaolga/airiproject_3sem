"""Translation segments in the reference frame, shared by search and verification."""
import numpy as np

from .geometry import collision, inverse_points, placed_bounds, transform


def outside(bounds, stationary, offset):
    """The start must be outside the whole installed assembly, not in an internal void."""
    return bool(np.any(bounds[0] + offset >= stationary[:, 1].max(axis=0)) or
                np.any(bounds[1] + offset <= stationary[:, 0].min(axis=0)))


def overlap_interval(moving, fixed, start, delta, tolerance):
    """Clip segment time to the open Minkowski box, ignoring tangential contact."""
    low = fixed[0] - moving[1] + tolerance - start
    high = fixed[1] - moving[0] - tolerance - start
    still = delta == 0
    if np.any(still & ((low >= 0) | (high <= 0))):
        return None
    speed = np.where(still, 1, delta)
    a, b = low / speed, high / speed
    enter = np.max(np.where(still, 0, np.minimum(a, b)), initial=0.)
    leave = np.min(np.where(still, 1, np.maximum(a, b)), initial=1.)
    return (enter, leave) if enter < leave else None


def swept_witness(source, pose, target, fixed, start, delta, tol):
    """Probe between ray crossings, including thin walls between regular samples."""
    probes = source.probe[np.linspace(0, len(source.probe) - 1, min(96, len(source.probe)), dtype=int)]
    points = inverse_points(transform(probes, pose) + start, fixed)
    travel = np.linalg.norm(delta)
    direction = (delta @ fixed[:3, :3]) / travel
    hits, rays, _ = target.mesh.ray.intersects_location(
        points, np.broadcast_to(direction, points.shape), multiple_hits=True
    )
    if not len(hits):
        return False
    depth = (hits - points[rays]) @ direction
    valid = (depth > 0) & (depth < travel)
    if not valid.any():
        return False
    rays, depth = rays[valid], depth[valid]
    order = np.lexsort((depth, rays))
    rays, depth = rays[order], depth[order]
    previous = np.where(rays == np.roll(rays, 1), np.roll(depth, 1), 0.)
    previous[0] = 0.
    # Include the last interval when a segment ends inside a wall.
    last = np.r_[rays[1:] != rays[:-1], True]
    distances = np.r_[(previous + depth) / 2, (depth[last] + travel) / 2]
    probes = points[np.r_[rays, rays[last]]] + distances[:, None] * direction
    return bool(target.deep_inside(probes, tol).any())


def _boxes(query, matrix):
    """Recognize unions of disjoint solid cuboids, never fill a nested cavity."""
    rotation = matrix[:3, :3]
    key = rotation.tobytes()
    if key not in query._motion_boxes:
        boxes = []
        mesh = query.mesh
        if query.closed and len(mesh.faces) <= 384 and len(mesh.faces) % 12 == 0:
            bodies = [mesh] if mesh.body_count == 1 else mesh.split(only_watertight=False, repair=False)
            for body in bodies:
                if len(body.faces) != 12 or len(body.vertices) != 8 or not body.is_volume:
                    boxes.clear()
                    break
                points = body.vertices @ rotation.T
                lo, hi = points.min(axis=0), points.max(axis=0)
                box = np.array([lo, hi])
                if (not np.isclose(body.volume, np.prod(hi - lo), atol=0, rtol=1e-10)
                        or np.any(np.minimum(points - lo, hi - points) > 1e-10 * (hi - lo))
                        or any(np.all(hi > b[0]) and np.all(lo < b[1]) for b in boxes)):
                    boxes.clear()
                    break
                boxes.append(box)
        query._motion_boxes[key] = np.asarray(boxes) if boxes else None
    result = query._motion_boxes[key]
    return None if result is None else result + matrix[:3, 3]


def clear_segment(a, ta, b, tb, start, end, tol, spacing, budget):
    """Both offsets are relative to the exact final pose of a. Never snap that pose."""
    budget.check()
    delta = end - start
    interval = overlap_interval(placed_bounds(a, ta), placed_bounds(b, tb), start, delta, tol)
    if interval is None:
        return True
    moving, fixed = _boxes(a, ta), _boxes(b, tb)
    if moving is not None and fixed is not None:
        return all(overlap_interval(x, y, start, delta, tol) is None for x in moving for y in fixed)
    length = np.linalg.norm(delta)
    first, last = interval
    count = max(1, int(np.ceil((last - first) * length / spacing)))
    # Check clipped intervals even when a whole obstacle lies between two frames.
    samples = np.linspace(first, last, count + 1)
    near = tol * np.array([2, 4, 8]) / max(length, tol)
    samples = np.unique(np.r_[samples, (first + last) / 2, first + near, last - near])
    matrix = ta.copy()
    for t in samples[(samples >= first) & (samples <= last)]:
        budget.check()
        matrix[:3, 3] = ta[:3, 3] + start + t * delta
        if collision(a, matrix, b, tb, tol):
            return False
    if length * (last - first) > 2 * tol:
        budget.check()
        if swept_witness(a, ta, b, tb, start, delta, tol):
            return False
        budget.check()
        if swept_witness(b, tb, a, ta, -start, -delta, tol):
            return False
    return True


def straight_path(bounds, envelope, outward, scale):
    """Stop as soon as one axis has cleared the assembly plus a visible margin."""
    exits = np.where(outward > 0, envelope[1] - bounds[0], bounds[1] - envelope[0])
    travel = np.min(np.divide(exits + .12 * scale, np.abs(outward),
                              out=np.full(3, np.inf), where=outward != 0))
    return np.array([outward * travel, np.zeros(3)])


def path_offsets(path, scale, mesh):
    """Legacy inward vectors and explicit installation waypoints share a verifier."""
    if path.ndim == 2:
        return path
    travel = scale * 1.5 + np.linalg.norm(mesh.extents)
    return np.array([-path / np.linalg.norm(path) * travel, np.zeros(3)])
