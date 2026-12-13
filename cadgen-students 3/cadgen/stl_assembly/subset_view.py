"""Lay out unused components alongside the assembled reference-frame model."""

import numpy as np
import trimesh


def export_with_extras(assembly, extras, tolerance, output):
    """Export a display scene, with disjoint bounding boxes along reference X."""
    meshes = [assembly]
    previous_right = assembly.bounds[1, 0]
    gap = max(float(np.linalg.norm(assembly.extents)) * .08, tolerance * 8)
    placements = {}
    if extras:
        (output / 'extras').mkdir()
    for name, mesh in extras.items():
        low, high = mesh.bounds
        # Use a gap that also survives STL's float32 coordinates.
        rounding = abs(float(np.spacing(np.float32(abs(previous_right) + high[0] - low[0] + gap))))
        left = previous_right + max(gap, 8 * rounding)
        translation = np.array([left - low[0], assembly.bounds[:, 1].mean() - (low[1] + high[1]) / 2,
                                assembly.bounds[0, 2] - low[2]])
        moved = mesh.copy()
        moved.apply_translation(translation)
        moved.visual.face_colors = [240, 145, 52, 255]
        moved.export(output / 'extras' / (name + '.stl'))
        stored_x = np.asarray(moved.bounds[:, 0], dtype=np.float32).astype(float)
        clearance = stored_x[0] - np.float32(previous_right)
        if clearance <= 0:
            raise ValueError(f'Недостаточная точность STL для размещения {name}')
        placements[name] = dict(translation=translation.tolist(), bounds=moved.bounds.tolist(),
                                gap_from_previous_x=float(clearance))
        previous_right = stored_x[1]
        meshes.append(moved)
    scene = trimesh.util.concatenate(meshes)
    colors = scene.visual.face_colors.copy()
    colors[:len(assembly.faces)] = [68, 130, 220, 255]
    scene.visual.face_colors = colors
    scene.export(output / 'assembled_with_extras.stl')
    scene.export(output / 'assembled_with_extras.ply')
    return meshes, dict(coordinate_frame='reference_STL', axis='X', order=list(extras), placements=placements)
