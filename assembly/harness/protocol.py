"""Compact, anonymous mesh observations and strict rigid-motion answer format."""
import json

import numpy as np
from scipy.spatial import cKDTree

from assembly.stl_assembly.geometry import rigid_fit
from assembly.stl_assembly.triangle_layout import _edge_lengths


INSTRUCTIONS = """Solve this STL assembly in reference XYZ coordinates. Use only the attached JSON.
Return one JSON object. No commentary or tool calls. Each input ID must appear once in poses or extras.
All parts are mandatory unless allow_extras is true. Reconstruct the entire target.
Each part has an anchor triangle. targets lists possible target triangles filtered ONLY by side
lengths. Some can be false matches. Use reference triangle IDs and coordinates to reason about
which placements fit together. Pick the target and list the permutation of its corner indices
corresponding to anchor corners 0,1,2. A rigid fit is computed only for your chosen correspondence.
Or give a rigid 4x4 homogeneous matrix directly, with translation in the last column.
Give assembly order, base first. For each later part provide an inward XYZ translation direction.
Example syntax: {"poses":{"p0":{"target":52,"corners":[0,1,2]},"p1":{"matrix":[[1,0,0,1],
[0,1,0,0],[0,0,1,0],[0,0,0,1]]}},"extras":["p2"],"order":["p0","p1"],"directions":{"p1":[1,0,0]}}.
Use only actual IDs. If unsure of the path, omit order and directions together."""


class InvalidAnswer(ValueError):
    pass


def describe_mesh(mesh):
    return dict(faces=len(mesh.faces), area=float(mesh.area), bounds=mesh.bounds.tolist(),
                centroid=mesh.centroid.tolist(), volume=abs(float(mesh.volume)) if mesh.is_watertight else None)


def observation(target, parts, tolerance, extras, choices):
    triangles = target.triangles
    tree = cKDTree(_edge_lengths(triangles))
    data = dict(reference=describe_mesh(target), tolerance=tolerance, allow_extras=extras,
                parts={}, triangles={})
    for key, mesh in parts.items():
        # Keep a well-conditioned, distinctive anchor without testing assembled poses.
        indices = np.argsort(-mesh.area_faces)[:12]
        nearby = tree.query_ball_point(_edge_lengths(mesh.triangles[indices]), 2*tolerance, p=np.inf)
        best = min(range(len(indices)), key=lambda i: (not len(nearby[i]), len(nearby[i])))
        matches = sorted(nearby[best])
        sample = np.linspace(0, len(matches)-1, min(len(matches), choices), dtype=int)
        ids = [int(matches[i]) for i in sample]
        data["parts"][key] = dict(describe_mesh(mesh), anchor=mesh.triangles[indices[best]].tolist(),
                                  targets=ids, candidates_total=len(matches))
        for index in ids:
            data["triangles"][str(index)] = triangles[index].tolist()
    return data


def unique_object(items):
    result = dict(items)
    if len(items) != len(result):
        raise InvalidAnswer("duplicate_json_key")
    return result


def numeric(value, shape):
    array = np.asarray(value)
    if array.shape != shape or array.dtype.kind not in "ifu":
        raise InvalidAnswer("invalid_numeric_array")
    array = array.astype(float)
    if not np.isfinite(array).all() or np.max(np.abs(array)) > 1e15:
        raise InvalidAnswer("nonfinite_or_excessive_number")
    return array


def pose_matrix(item, key, observation):
    if not isinstance(item, dict):
        raise InvalidAnswer("invalid_pose")
    if set(item) == {"matrix"}:
        matrix = numeric(item["matrix"], (4, 4))
        rotation = matrix[:3, :3]
        if (not np.allclose(matrix[3], [0, 0, 0, 1], atol=1e-9, rtol=0)
                or not np.allclose(rotation.T @ rotation, np.eye(3), atol=1e-6, rtol=0)
                or abs(np.linalg.det(rotation) - 1) > 1e-6):
            raise InvalidAnswer("not_rigid")
        return matrix
    if observation is None or set(item) != {"target", "corners"}:
        raise InvalidAnswer("invalid_anchor")
    part = observation["parts"][key]
    target, corners = item["target"], item["corners"]
    if type(target) is not int or target not in part["targets"]:
        raise InvalidAnswer("unknown_target")
    if (not isinstance(corners, list) or not all(type(i) is int for i in corners)
            or sorted(corners) != [0, 1, 2]):
        raise InvalidAnswer("invalid_permutation")
    return rigid_fit(np.asarray(part["anchor"]), np.asarray(observation["triangles"][str(target)])[corners])


def decode(text, keys, allow_extras, data=None):
    try:
        answer = json.loads(text, object_pairs_hook=unique_object)
        if not isinstance(answer, dict) or set(answer) not in (
                {"poses", "extras"}, {"poses", "extras", "order", "directions"},
                {"poses", "extras", "order", "paths"}):
            raise InvalidAnswer("invalid_fields")
        poses, extras = answer["poses"], answer["extras"]
        if not isinstance(poses, dict) or not poses or not isinstance(extras, list):
            raise InvalidAnswer("invalid_components")
        if (len(set(extras)) != len(extras) or set(poses).intersection(extras)
                or set(poses).union(extras) != set(keys) or (extras and not allow_extras)):
            raise InvalidAnswer("invalid_partition")
        matrices = {key: pose_matrix(item, key, data) for key, item in poses.items()}
        order, directions = answer.get("order", []), answer.get("paths", answer.get("directions", {}))
        if not isinstance(order, list) or not isinstance(directions, dict):
            raise InvalidAnswer("invalid_order")
        if "order" in answer and (len(order) != len(poses) or set(order) != set(poses)
                                  or set(directions) != set(order[1:])):
            raise InvalidAnswer("invalid_order")
        if "paths" in answer:
            paths = {}
            for key, values in directions.items():
                if not isinstance(values, list) or not 2 <= len(values) <= 1024:
                    raise InvalidAnswer("invalid_path_length")
                offsets = numeric(values, (len(values), 3))
                if offsets[-1].any() or (np.linalg.norm(np.diff(offsets, axis=0), axis=1) <= 1e-12).any():
                    raise InvalidAnswer("invalid_path_endpoint_or_segment")
                paths[key] = offsets
            return matrices, extras, order, paths
        vectors = {key: numeric(value, (3,)) for key, value in directions.items()}
        if any(np.linalg.norm(vector) <= 1e-12 for vector in vectors.values()):
            raise InvalidAnswer("zero_direction")
        return matrices, extras, order, vectors
    except InvalidAnswer:
        raise
    except (ValueError, KeyError, TypeError, RecursionError, OverflowError) as error:
        raise InvalidAnswer("invalid_json_or_shape") from error
