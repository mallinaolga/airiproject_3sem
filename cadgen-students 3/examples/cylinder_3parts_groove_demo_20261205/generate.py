"""Generate one long cylinder, divide it into three sections, and add two
standard CADGen rectangular groove/tongue joints. No reconstruction search is
run by this script.
"""
from __future__ import annotations

from dataclasses import asdict
import json
from pathlib import Path
import random

import cadquery as cq
import numpy as np

from cadgen.assembly_geometry import AssemblySettings, Split, build_groove, frame
from cadgen.assembly_validation import transform_part


OUTPUT = Path(__file__).resolve().parent
RADIUS = 20.0
LENGTH = 120.0
PART_COUNT = 3
PART_LENGTH = LENGTH / PART_COUNT
CLEARANCE = 0.2


def export_shape(shape, path: Path) -> None:
    cq.exporters.export(shape, str(path), tolerance=0.05, angularTolerance=0.1)


def clipped_part(source, z0: float, z1: float):
    pad = RADIUS + 2.0
    slab = cq.Solid.makeBox(2 * pad, 2 * pad, z1 - z0,
                            cq.Vector(-pad, -pad, z0))
    solids = source.intersect(slab).Solids()
    if len(solids) != 1 or not solids[0].isValid() or solids[0].Volume() <= 0:
        raise RuntimeError(f"Cylinder slice [{z0}, {z1}] did not produce one valid solid")
    return solids[0]


def local_split(lower_world, upper_world, interface_z: float, rotation: np.ndarray) -> Split:
    origin = np.array([0.0, 0.0, interface_z])
    to_local = lambda shape: transform_part(shape, rotation.T, -rotation.T @ origin)
    original = cq.Compound.makeCompound([lower_world, upper_world])
    return Split(to_local(original), to_local(lower_world), to_local(upper_world),
                 rotation, origin,
                 dict(source="explicit_third_length_plane", interface_z=interface_z))


def generate_joint(lower, upper, interface_z, joint_index, settings, rotation):
    split = local_split(lower, upper, interface_z, rotation)
    last_error = None
    for attempt in range(1, 21):
        rng = random.Random(4200 + joint_index * 100 + attempt)
        try:
            connection = build_groove(split, rng, settings, "rectangular", adaptive=False)
            break
        except Exception as error:
            last_error = error
    else:
        raise RuntimeError(f"Could not create rectangular groove at z={interface_z}: {last_error}")
    by_name = dict(connection.components)
    # CADGen's shared-profile builder returns the upper donor as part_1 and
    # the lower receiving part as part_2, both in this joint's local frame.
    new_lower = split.world(by_name["part_2"])
    new_upper = split.world(by_name["part_1"])
    return new_lower, new_upper, connection.parameters


def main() -> None:
    OUTPUT.mkdir(parents=True, exist_ok=True)
    original = cq.Solid.makeCylinder(RADIUS, LENGTH,
                                    cq.Vector(0, 0, 0), cq.Vector(0, 0, 1))
    raw = [clipped_part(original, i * PART_LENGTH, (i + 1) * PART_LENGTH)
           for i in range(PART_COUNT)]

    settings = AssemblySettings(clearance=CLEARANCE, min_wall=1.0,
                                feature_attempts=16, path_steps=12)
    settings.validate()
    rotation = frame(np.array([0.0, 0.0, 1.0]))
    parts = list(raw)
    joints = []
    for joint_index, interface_z in enumerate((PART_LENGTH, 2 * PART_LENGTH), start=1):
        lower_index = joint_index - 1
        upper_index = joint_index
        lower, upper, parameters = generate_joint(
            parts[lower_index], parts[upper_index], interface_z,
            joint_index, settings, rotation)
        parts[lower_index], parts[upper_index] = lower, upper
        joints.append(dict(index=joint_index,
                           lower_part=f"part_{lower_index + 1}",
                           upper_part=f"part_{upper_index + 1}",
                           interface_z=interface_z,
                           parameters=parameters))

    original_dir = OUTPUT / "original"
    raw_dir = OUTPUT / "raw_parts"
    final_dir = OUTPUT / "grooved_parts"
    for folder in (original_dir, raw_dir, final_dir):
        folder.mkdir(exist_ok=True)

    export_shape(original, original_dir / "long_cylinder.step")
    export_shape(original, original_dir / "long_cylinder.stl")
    for index, shape in enumerate(raw, start=1):
        export_shape(shape, raw_dir / f"part_{index}_cylinder_slice.step")
        export_shape(shape, raw_dir / f"part_{index}_cylinder_slice.stl")
    for index, shape in enumerate(parts, start=1):
        export_shape(shape, final_dir / f"part_{index}.step")
        export_shape(shape, final_dir / f"part_{index}.stl")

    assembly = cq.Assembly(name="three_piece_grooved_cylinder")
    colors = [(0.25, 0.55, 0.95), (0.95, 0.55, 0.2), (0.3, 0.8, 0.4)]
    for index, shape in enumerate(parts, start=1):
        assembly.add(shape, name=f"part_{index}", color=cq.Color(*colors[index - 1]))
    assembly.save(str(OUTPUT / "grooved_cylinder_assembly.step"), exportType="STEP")
    cq.exporters.export(cq.Compound.makeCompound(parts),
                        str(OUTPUT / "grooved_cylinder_assembly.stl"),
                        tolerance=0.05, angularTolerance=0.1)

    metadata = dict(
        status="generated",
        source=dict(shape="cylinder", radius=RADIUS, length=LENGTH, axis="Z", units="mm"),
        decomposition=dict(method="two explicit transverse cuts", part_count=PART_COUNT,
                           part_length=PART_LENGTH, interfaces=[PART_LENGTH, 2 * PART_LENGTH]),
        joint_generation=dict(builder="cadgen.assembly_geometry.build_groove",
                              profile="rectangular", clearance=CLEARANCE,
                              reconstruction_search_run=False),
        settings=asdict(settings), joints=joints,
        files=dict(original="original/long_cylinder.step",
                   raw_parts="raw_parts/", grooved_parts="grooved_parts/",
                   assembly_step="grooved_cylinder_assembly.step",
                   assembly_stl="grooved_cylinder_assembly.stl"),
    )
    (OUTPUT / "generation.json").write_text(
        json.dumps(metadata, indent=2, ensure_ascii=False), encoding="utf-8")
    print(json.dumps({"status": "generated", "parts": len(parts),
                      "joints": len(joints), "output": str(OUTPUT.resolve()),
                      "assembly_stl": str((OUTPUT / "grooved_cylinder_assembly.stl").resolve()),
                      "profiles": [j["parameters"]["profile"]["kind"] for j in joints]},
                     ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
