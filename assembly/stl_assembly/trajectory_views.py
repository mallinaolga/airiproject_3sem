"""Visualize saved piecewise linear installation steps in the reference coordinates."""

from base64 import b64encode
import json
from pathlib import Path
from urllib.parse import quote

import numpy as np
import trimesh


_INSTALLED = (67, 117, 175, 255)
_INCOMING = (250, 158, 53, 255)
_ARROW = (213, 53, 43, 255)


def _entry_point(incoming, stationary, direction, travel, tolerance):
    """Use nearby mating surfaces to locate the arrow in the approach lane."""
    length = max(float(np.linalg.norm(incoming.extents)), tolerance)
    points, faces = trimesh.sample.sample_surface(incoming, 256, seed=103)
    best = None
    best_distances = None
    for name, mesh in stationary.items():
        # AABB distance is a lower bound for all the sampled point distances.
        gap = np.maximum(0, np.maximum(incoming.bounds[0] - mesh.bounds[1],
                                       mesh.bounds[0] - incoming.bounds[1]))
        if best is not None and np.linalg.norm(gap) > best[0]:
            continue
        closest, distance, face = trimesh.proximity.closest_point(mesh, points)
        score = float(distance.min())
        if best is None or score < best[0]:
            best = (score, name, mesh, closest, face)
            best_distances = distance
    distance, name, receiver, closest, face = best
    if distance > max(length * .012, tolerance * 4):
        # A saved order may contain several separate groups. A placement at
        # the reference position is not a joint to the nearest other group.
        front = points[np.argmax(points @ direction)]
        return front, None
    near = best_distances <= distance + max(length * .012, tolerance * 2)
    opposing = np.einsum('ij,ij->i', incoming.face_normals[faces], receiver.face_normals[face]) < -.4
    if (near & opposing).any():
        near &= opposing
    anchor = points[near].mean(axis=0)
    origin = anchor - direction * travel
    hits, _, _ = receiver.ray.intersects_location(origin[None], direction[None])
    depth = (np.asarray(hits).reshape(-1, 3) - origin) @ direction
    candidates = depth[(depth >= 0) & (depth <= travel + tolerance)]
    if len(candidates):
        return origin + direction * candidates.min(), name
    # A ray through an open slot may miss all faces. Use the nearest mating
    # patch to estimate the entry plane while keeping the same approach line.
    plane = np.min(closest[near] @ direction)
    return anchor + direction * (plane - anchor @ direction), name


def step_view(incoming, stationary, poses, tolerance):
    poses = np.asarray(poses, dtype=float)
    if poses.ndim != 3 or poses.shape[1:] != (4, 4) or len(poses) < 2:
        raise ValueError('Для движения нужны минимум две позы 4×4')
    offsets = poses[:, :3, 3] - poses[-1, :3, 3]
    travel = np.linalg.norm(offsets[-2])
    if travel <= 0 or not np.allclose(poses[:, :3, :3], poses[-1, :3, :3]):
        raise ValueError('Ожидается линейная траектория с ненулевой длиной')
    direction = -offsets[-2] / travel
    tip, receiver = _entry_point(incoming, stationary, direction, travel, tolerance)
    front = (incoming.vertices @ direction).max()
    size = float(np.linalg.norm(incoming.extents))
    gaps = tip @ direction - front - offsets @ direction
    separated = np.flatnonzero(gaps >= max(size * .18, tolerance * 8))
    start_index = int(separated[-1]) if len(separated) else 0
    if len(offsets) > 2 and not np.allclose(np.cross(offsets, direction), 0):
        start_index = 0
    # Put the visible arrow between the front of the incoming part and the
    # receiving location. Its axis follows the actual translation.
    arrow_length = min(travel, max(float(gaps[start_index]), min(travel * .75, size * .15)))
    tail = tip - direction * arrow_length
    return dict(receiver=receiver, start_index=start_index, offsets=offsets.tolist(),
                arrow_start=tail.tolist(), arrow_end=tip.tolist(), direction=direction.tolist())


def _arrow_mesh(start, end, size):
    length = float(np.linalg.norm(end - start))
    direction = (end - start) / length
    head_length = min(length * .33, size * .18)
    radius = min(head_length * .25, size * .025)
    head_base = end - direction * head_length
    head = trimesh.creation.cone(radius=radius * 1.85, height=head_length, sections=16)
    head.apply_transform(trimesh.geometry.align_vectors([0, 0, 1], direction))
    head.apply_translation(head_base)
    sections = []
    for lower, upper in zip(np.linspace(0, .8, 5), np.linspace(.12, 1., 5)):
        section = np.array([start + (head_base - start) * t for t in (lower, upper)])
        sections.append(trimesh.creation.cylinder(radius=radius * .55, segment=section, sections=10))
    return trimesh.util.concatenate([*sections, head])


def _colored(mesh, color):
    copy = mesh.copy()
    copy.visual.face_colors = color
    return copy


def export_trajectories(placed, plan, tolerance, output):
    """Write additive previews and keep the original sampled poses available."""
    from .workflow import save_json

    if plan['status'] != 'sampled_sequence_found' or not plan['steps']:
        return
    output = Path(output)
    folder = output / 'trajectories'
    assembly_steps = output / 'assembly_steps'
    folder.mkdir(exist_ok=True)
    assembly_steps.mkdir(exist_ok=True)
    order = plan['order']
    placed[order[0]].export(assembly_steps / 'step_000.stl')
    views = []
    for index, step in enumerate(plan['steps'], start=1):
        stem = f'step_{index:03d}'
        name = step['part']
        fixed = {part: placed[part] for part in order[:index]}
        incoming = placed[name]
        view = step_view(incoming, fixed, step['poses'], tolerance)
        view.update(part=name, number=index, stationary=list(fixed),
                    path=f'{stem}_path.ply', stl=f'{stem}_path.stl', arrow=f'{stem}_arrow.stl',
                    assembled=f'../assembly_steps/{stem}.stl', poses=f'{stem}.json',
                    component=f'../components/{quote(name + ".stl")}')
        views.append(view)
        save_json(folder / f'{stem}.json', step)
        far = incoming.copy()
        far.apply_translation(view['offsets'][0])
        trimesh.util.concatenate([*fixed.values(), far]).export(folder / f'{stem}_start.stl')
        trimesh.util.concatenate([*fixed.values(), incoming]).export(assembly_steps / f'{stem}.stl')

        start = incoming.copy()
        start.apply_translation(view['offsets'][view['start_index']])
        arrow = _arrow_mesh(np.asarray(view['arrow_start']), np.asarray(view['arrow_end']),
                            float(np.linalg.norm(incoming.extents)))
        arrow.export(folder / view['arrow'])
        scene = trimesh.util.concatenate([*(_colored(mesh, _INSTALLED) for mesh in fixed.values()),
                                          _colored(start, _INCOMING), _colored(arrow, _ARROW)])
        scene.export(folder / view['path'])
        scene.export(folder / view['stl'])

    save_json(folder / 'index.json', dict(coordinate_frame='reference_STL', order=order, steps=views))
    meshes = {name: b64encode(placed[name].triangles.astype('<f4').tobytes()).decode('ascii') for name in order}
    payload = json.dumps(dict(meshes=meshes, order=order, steps=views), ensure_ascii=False,
                         allow_nan=False, separators=(',', ':')).replace('<', '\\u003c')
    template = Path(__file__).with_name('trajectory_viewer.html').read_text(encoding='utf-8')
    (folder / 'index.html').write_text(template.replace('/*ASSEMBLY_DATA*/', payload), encoding='utf-8')
