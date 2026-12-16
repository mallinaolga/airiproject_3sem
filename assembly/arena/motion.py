"""Read-only step views. A path inferred after submission never changes a score."""

import json
from functools import lru_cache

import numpy as np

from assembly.harness.__main__ import load_task
from assembly.harness.dataset import read
from assembly.harness.judge import check_path
from assembly.harness.protocol import decode
from assembly.stl_assembly.geometry import Budget, MeshQuery, SearchLimit, Settings
from assembly.stl_assembly.planning import contacts, plan_order
from assembly.stl_assembly.trajectory_views import step_view


def trajectory(case, seed, trial):
    result = read(trial / "result.json")
    if result.get("geometry") is not True:
        return empty("geometry_failed")
    answer = (trial / "answer.json").read_text(encoding="utf-8")
    config = read(trial.parent / "config.json")
    return _build(
        json.dumps(case, sort_keys=True),
        seed,
        answer,
        result["tolerance"],
        result["plan"],
        result.get("clear_steps", 0),
        config["protocol"]["steps"],
    )


def empty(reason):
    return {"status": reason, "steps": [], "order": [], "source": "none"}


def infer(target, parts, poses, tol, steps):
    budget = Budget(7)
    settings = Settings(path_steps=steps)
    queries = {
        k: MeshQuery(mesh, settings.samples, 42 + i)
        for i, (k, mesh) in enumerate(parts.items())
        if k in poses
    }
    reference = MeshQuery(target)
    scale = float(np.linalg.norm(target.extents))
    pairs = contacts(queries, poses, tol, scale, budget)
    plan = plan_order(
        queries, poses, reference, tol, settings, budget, connections=pairs
    )
    order = plan["order"]
    if not order:
        status = {
            "collision_detected": "final_collision",
            "not_checked": "open_mesh",
        }.get(plan["status"], "not_found")
        return [], {}, status, 0
    directions = {s["part"]: np.array(s["direction"]) for s in plan["steps"]}
    status, clear = check_path(
        queries, poses, order, directions, scale, tol, steps, budget
    )
    return order, directions, status, clear


def diagram(placed, scale, status):
    """Illustrative exploded view only. Grow from a large base by nearest bounds."""
    keys = sorted(placed)
    boxes = np.stack([placed[k].bounds for k in keys])
    lo, hi = boxes[:, 0], boxes[:, 1]
    centers = (lo + hi) / 2
    current = int(np.argmax(np.linalg.norm(hi - lo, axis=1)))
    order = [keys[current]]
    pending = np.ones(len(keys), dtype=bool)
    distance = np.full(len(keys), np.inf)
    neighbor = np.zeros(len(keys), dtype=int)
    views = []
    # Update nearest neighbors once per part, without sampling every mesh pair.
    for _ in range(len(keys) - 1):
        pending[current] = False
        separation = np.maximum(0, np.maximum(lo - hi[current], lo[current] - hi))
        score = np.linalg.norm(separation, axis=1) + 1e-4 * np.linalg.norm(
            centers - centers[current], axis=1
        )
        closer = score < distance
        neighbor[closer] = current
        distance[closer] = score[closer]
        current = int(np.argmin(np.where(pending, distance, np.inf)))
        other = neighbor[current]
        overlap = np.minimum(hi[current], hi[other]) - np.maximum(
            lo[current], lo[other]
        )
        # Slide from an exposed side towards the surface nearest the previous part.
        axis = int(np.argmin(overlap))
        sign = 1 if centers[current, axis] >= centers[other, axis] else -1
        outward = np.eye(3)[axis] * sign
        mesh = placed[keys[current]]
        front = float((mesh.vertices @ outward).min())
        tip = mesh.vertices[(mesh.vertices @ outward) <= front + scale * 1e-5].mean(
            axis=0
        )
        gap = scale * 0.26
        clearance = (hi[:, axis].max() if sign > 0 else -lo[:, axis].min()) - front
        offset = outward * (gap + max(0, clearance))
        views.append(
            dict(
                part=keys[current],
                receiver=None,
                **{"from": (tip + offset).tolist()},
                to=tip.tolist(),
                offset=offset.tolist(),
                status="unchecked",
            )
        )
        order.append(keys[current])
    return {"order": order, "source": "diagram", "status": status, "steps": views}


@lru_cache(maxsize=64)
def _build(case_json, seed, answer, tol, status, clear, steps):
    case = json.loads(case_json)
    target, parts, _ = load_task(case, seed)
    poses, _, order, directions = decode(answer, parts, case["allow_extras"])
    if len(poses) < 2:
        return empty("single")
    source = "submitted"
    if not order and status not in ("final_collision", "open_mesh"):
        source = "planner"
        try:
            order, directions, status, clear = infer(target, parts, poses, tol, steps)
        except SearchLimit:
            status = "judge_timeout"
    scale = float(np.linalg.norm(target.extents))
    placed = {k: parts[k].apply_transform(poses[k]) for k in poses}
    if not order:
        return diagram(placed, scale, status)
    stationary = {order[0]: placed[order[0]]}
    views = []
    for i, k in enumerate(order[1:], 1):
        direction = directions[k] / np.linalg.norm(directions[k])
        # Slide out along the actual insertion axis. Only show the final stretch.
        incoming = placed[k]
        travel = scale * 1.5 + np.linalg.norm(incoming.extents)
        start = poses[k].copy()
        start[:3, 3] -= direction * travel
        view = step_view(incoming, stationary, [start, poses[k]], tol)
        tip = np.asarray(view["arrow_end"])
        gap = scale * 0.26
        front = float((incoming.vertices @ direction).max())
        offset = min(travel, max(gap, front - tip @ direction + gap))
        tail = tip - direction * min(gap, offset)
        state = (
            "sampled_clear"
            if i <= clear
            else "path_collision"
            if status == "path_collision" and i == clear + 1
            else "unchecked"
        )
        views.append(
            {
                "part": k,
                "receiver": view["receiver"],
                "from": tail.tolist(),
                "to": tip.tolist(),
                "offset": (-direction * offset).tolist(),
                "status": state,
            }
        )
        stationary[k] = incoming
    return {"status": status, "source": source, "steps": views, "order": order}
