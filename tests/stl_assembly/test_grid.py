"""Motion regressions using a dogleg passage and obstacles thinner than a frame."""
import json

import numpy as np
import pytest
import trimesh

from assembly.harness.judge import check_path
from assembly.harness.protocol import InvalidAnswer, decode
from assembly.stl_assembly.geometry import Budget, MeshQuery, Settings
from assembly.stl_assembly.planning import plan_order
from assembly.stl_assembly.trajectory_views import step_view


def block(lo, hi):
    return trimesh.creation.box(np.subtract(hi, lo)).apply_translation(np.add(lo, hi) / 2)


def passage():
    return trimesh.util.concatenate([
        block([-2, -2, -2], [6, 6, -1]),
        block([-2, -2, 1], [6, 6, 2]),
        block([-2, -2, -.99], [-1, 6, .99]),
        block([5, -2, -.99], [6, 6, .99]),
        block([-.99, -2, -.99], [4.99, -1, .99]),
        block([-.99, 1, -.99], [3, 6, .99]),
    ])


def test_dogleg_export_and_recheck():
    rail, pin = passage(), trimesh.creation.box()
    queries = {"rail": MeshQuery(rail), "pin": MeshQuery(pin)}
    poses = {k: np.eye(4) for k in queries}
    settings = Settings(path_steps=8)
    budget = Budget(30)
    plan = plan_order(queries, poses, MeshQuery(rail), .001, settings, budget)
    assert plan["order"] == ["rail", "pin"]
    step, = plan["steps"]
    assert step["kind"] == "grid" and 0 < plan["grid_states"] <= settings.max_states
    view = step_view(pin, {"rail": rail}, step["poses"], .001)
    assert len(step["offsets"]) == 3  # one turn, no extra sidesteps
    assert view["offsets"] == step["offsets"]
    assert view["start_index"] == 0
    np.testing.assert_array_equal(step["poses"][-1], poses["pin"])
    answer = dict(poses={k: {"matrix": p.tolist()} for k, p in poses.items()},
                  extras=[], order=plan["order"], paths={"pin": step["offsets"]})
    decoded, _, order, paths = decode(json.dumps(answer), queries, False)
    args = np.linalg.norm(rail.extents), .001, settings.path_steps, budget
    assert check_path(queries, decoded, order, paths, *args) == ("sampled_clear", 1)
    # Keeping only the endpoints would take the pin straight through the wall.
    paths["pin"] = paths["pin"][[0, -1]]
    assert check_path(queries, decoded, order, paths, *args) == ("path_collision", 0)


def test_thin_wall_and_internal_start():
    wall = block([3.17, -1, -1], [3.18, 1, 1])
    pin = trimesh.creation.box([.02] * 3)
    queries = {"wall": MeshQuery(wall), "pin": MeshQuery(pin)}
    poses = {k: np.eye(4) for k in queries}
    def check(offset):
        path = np.array([offset, [0., 0., 0.]])
        return check_path(queries, poses, list(poses), {"pin": path}, 10, .0001, 4, Budget(5))[0]
    assert check([9, 0, 0]) == "path_collision"
    assert check([3.175, 0, 0]) == "invalid_start"


@pytest.mark.parametrize("path", [[], [[0, 0, 0]], [[1, 0, 0], [.1, 0, 0]],
                                   [[1, 0, 0], [1, 0, 0], [0, 0, 0]], [[1, 2], [0, 0]]])
def test_bad_path(path):
    item = {"matrix": np.eye(4).tolist()}
    answer = dict(poses={"a": item, "b": item}, extras=[], order=["a", "b"], paths={"b": path})
    with pytest.raises(InvalidAnswer):
        decode(json.dumps(answer), ["a", "b"], False)
