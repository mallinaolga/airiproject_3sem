from types import SimpleNamespace
import json
import cadquery as cq
import numpy as np

from assembly.design.assembly_geometry import AssemblySettings, GeometryRejected
from assembly.design.assembly_trajectories import export_trajectories, motion_annotation
from assembly.design.assembly_validation import overlap_volume


def fixture():
    parts = {f"part_{i+1}": cq.Workplane("XY").box(20, 20, 10).translate((0, 0, i*10)).val()
             for i in range(3)}
    joints = [SimpleNamespace(id=f"j{i}", owners=(f"part_{i+1}", f"part_{i}"), hardware=[],
        axis=np.array([0., 0., 1.]), directions=[np.array([0., 0., 1.])],
        parameters=dict(type="groove", cut_origin=[0, 0, i*10-5], cut_to_world_rotation=np.eye(3).tolist(),
                        center_in_cut_frame=[0, 0, 0])) for i in (1, 2)]
    state = SimpleNamespace(raw=parts, joints=joints, original=cq.Compound.makeCompound(list(parts.values())))
    return state, parts, {n:n for n in parts}


def test_progressive_views_have_only_installed_parts_and_next_part(tmp_path):
    state, parts, names = fixture()
    target = tmp_path/"trajectories"
    result = export_trajectories(state, parts, names, target, AssemblySettings(path_steps=4))
    assert result["status"] == "sampled_clear" and result["export_complete"]
    report = json.loads((target/"trajectories.json").read_text())
    assert len(report["steps"]) == 2
    installed = [report["base_component"]]
    for step in report["steps"]:
        assert step["installed_components"] == installed
        moving = parts[step["moving_component"]].translate(tuple(step["start_translation"]))
        for name in installed:
            assert parts[name].distance(moving) > 0
            assert overlap_volume(parts[name], moving) < 1e-5
        bodies = cq.importers.importStep(str(target/step["step_file"])).solids().vals()
        assert len(bodies) == len(installed)+1+step["dash_count"]
        assert (target/step["stl_file"]).stat().st_size > 84
        installed.append(step["moving_component"])
    assert set(installed) == set(parts)


def test_failed_plan_is_explicitly_schematic(tmp_path, monkeypatch):
    import assembly.design.assembly_trajectories as module
    state, parts, names = fixture()
    def reject(*args):
        raise GeometryRejected("blocked by another component")
    monkeypatch.setattr(module, "find_sequence", reject)
    result = export_trajectories(state, parts, names, tmp_path/"views", AssemblySettings())
    assert result["status"] == "schematic_unverified" and result["export_complete"]
    report = json.loads((tmp_path/"views/trajectories.json").read_text())
    assert "blocked" in report["reason"]
    assert all(s["step_file"].startswith("schematic_") for s in report["steps"])
    assert all(s["checked_positions"] is None for s in report["steps"])


def test_export_failure_is_reported_not_passed(tmp_path, monkeypatch):
    state, parts, names = fixture()
    def fail(*a, **k):
        raise RuntimeError("export failed")
    monkeypatch.setattr(cq.Assembly, "save", fail)
    result = export_trajectories(state, parts, names, tmp_path/"views", AssemblySettings(path_steps=4))
    assert result["status"] == "export_failed" and not result["export_complete"]
    report = json.loads((tmp_path/"views/trajectories.json").read_text())
    assert "export failed" in report["error"]


def test_screw_helix_pitch_and_reversed_world_axis():
    state, _, _ = fixture()
    j = state.joints[0]
    j.parameters.update(joint_type="threaded", nominal_diameter=6., engagement_length=6., nominal_pitch=2.)
    rotation = np.array([[0., 0., 1.], [1., 0., 0.], [0., 1., 0.]])
    j.parameters["cut_to_world_rotation"] = rotation.tolist()
    anchor = np.array([10., 20., 30.])
    for sign in (1., -1.):
        curves, info = motion_annotation(j, j.owners[0], anchor, np.array([sign*50, 0, 0]))
        assert info["motion_kind"] == "helical" and not info["pitch_assumed"]
        assert info["turns"] == 3 and info["turn_degrees"] == -sign*1080
        assert np.allclose(curves[0][-1], curves[1][0])
        local = (curves[1]-anchor)@rotation
        assert np.allclose(np.linalg.norm(local[:, :2], axis=1), 3.6)
        assert np.isclose(local[0, 2], sign*6) and np.isclose(local[-1, 2], 0)


def test_bayonet_draws_arc_and_bolt_is_inserted_nut_is_screwed():
    state, _, _ = fixture()
    j = state.joints[0]
    j.parameters.update(joint_type="bayonet", spec=dict(radius=6., lug_projection=2.), turn_angle_degrees=60.)
    curves, info = motion_annotation(j, j.owners[0], np.zeros(3), np.array([0., 0., 50.]))
    assert info["motion_kind"] == "axial_then_rotation" and info["start_rotation_degrees"] == -60
    assert np.allclose(curves[1][:, 2], 0)  # arc, not a helix
    j.parameters.update(joint_type="bolted", bolts=[dict(shaft_diameter=4., nut=dict(height=3.))])
    j.hardware = [("j_bolt_1", None), ("j_nut_1", None)]
    assert motion_annotation(j, "j_bolt_1", np.zeros(3), np.array([0., 0., 50.]))[1]["motion_kind"] == "linear"
    info = motion_annotation(j, "j_nut_1", np.zeros(3), np.array([0., 0., -50.]))[1]
    assert info["motion_kind"] == "helical" and info["pitch_assumed"]


def test_screw_export_preserves_schematic_label(tmp_path):
    state, parts, names = fixture()
    state.joints[0].parameters.update(type="threaded", joint_type="threaded", nominal_diameter=6., engagement_length=6.)
    result = export_trajectories(state, parts, names, tmp_path/"views", AssemblySettings(path_steps=4))
    assert result["export_complete"] and result["status"] == "schematic_unverified"
    report = json.loads((tmp_path/"views/trajectories.json").read_text())
    helical = [s for s in report["steps"] if "helical" in s["step_file"]]
    assert helical and helical[0]["motions"][0]["pitch_assumed"]
    step = helical[0]
    assert step["arrow_solid_count"] > 10
    motion = step["motions"][0]
    assert motion["rotation_arrow"]["radius_mm"] > motion["radius_mm"]
    bodies = cq.importers.importStep(str(tmp_path/"views"/step["step_file"])).solids().vals()
    assert len(bodies) == len(step["installed_components"])+1+step["dash_count"]+step["arrow_solid_count"]
