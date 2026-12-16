"""Joint retries keep source/decomposition fixed and preserve geometric validation."""
from copy import deepcopy
import json
from types import SimpleNamespace

import cadquery as cq
import pytest

from assembly.design.assembly_geometry import AssemblySettings, difference_volume, split_model
from assembly.design.decomposition import DecompositionSettings
from assembly.design.decomposition_assembly import assemble_partition_with_retries
from assembly.joints.joint_design import propose_joints, materialize
from assembly.design.assembly_planning import validate_partition


def state():
    geometry = AssemblySettings(path_steps=4)
    original = cq.Workplane("XY").box(60, 60, 50).val()
    split = split_model(original, [0, 0, 0], [0, 0, 1], geometry)
    return SimpleNamespace(original=original, raw={"a": split.upper, "b": split.lower},
        checks={"decomposition_complete_within_search": True}, joints=[], sequence=[], assembly={},
        cuts=[], stops={}, trials=[]), split, geometry


def test_retry_stops_on_success_and_preserves_partition(monkeypatch):
    import assembly.design.decomposition_assembly as module
    current, _, geometry = state()
    original_raw = dict(current.raw)
    baseline = deepcopy(current.checks)
    calls, reports = [], []
    real_assemble = module.assemble_partition

    def first_rejected_then_real(s, seed, *args, **kwargs):
        assert s.checks == baseline
        assert s.raw == original_raw
        calls.append((seed, kwargs["variant"]))
        if len(calls) == 1:
            s.assembly = dict(success=False, status="failed", reason="controlled first failure")
            s.checks["stale_failed_check"] = True
        else:
            real_assemble(s, seed, *args, **kwargs)

    monkeypatch.setattr(module, "assemble_partition", first_rejected_then_real)
    assemble_partition_with_retries(current, 42, geometry, DecompositionSettings(),
        connection="mortise_tenon", joint_attempts=5,
        attempt_callback=lambda n, report: reports.append(deepcopy(report)))
    assert current.assembly["success"]
    assert len(calls) == 2 and calls[0] == (42, 0) and calls[1][1] == 1
    assert calls[0][0] != calls[1][0]
    assert current.assembly["joint_attempts_used"] == 2
    assert not reports[0]["success"] and reports[1]["success"]
    assert current.sequence == [] and not current.checks["assembly_sequence_checked"]
    for name, shape in original_raw.items():
        assert difference_volume(current.raw[name], shape) < geometry.volume_tolerance


def test_retry_limit_and_seed_reproducibility(monkeypatch):
    import assembly.design.decomposition_assembly as module
    calls = []
    def reject(s, seed, *args, **kwargs):
        calls.append((seed, kwargs["variant"]))
        s.assembly = dict(success=False, status="technical_limit_reached", search_states=256)
        s.joints, s.sequence = [], []
    monkeypatch.setattr(module, "assemble_partition", reject)
    for _ in range(2):
        current, _, geometry = state()
        assemble_partition_with_retries(current, 17, geometry, DecompositionSettings(), joint_attempts=3)
        assert not current.assembly["success"] and current.assembly["joint_attempts_used"] == 3
    assert calls[:3] == calls[3:]
    assert len({seed for seed, _ in calls[:3]}) == 3


@pytest.mark.parametrize("limit", [0, -1, 1.5, True])
def test_bad_limits_do_not_start_search(limit):
    with pytest.raises(ValueError, match="joint_attempts"):
        assemble_partition_with_retries(None, 42, None, None, joint_attempts=limit)


def test_single_component_does_not_retry(monkeypatch):
    import assembly.design.decomposition_assembly as module
    current, _, geometry = state()
    current.raw = {"a": current.original}
    monkeypatch.setattr(module, "assemble_partition", lambda *a, **k: pytest.fail("No interface"))
    assemble_partition_with_retries(current, 42, geometry, DecompositionSettings())
    assert not current.assembly["success"] and current.assembly["joint_attempts_used"] == 0


def test_variants_change_real_features_and_repeat_exactly():
    current, split, geometry = state()
    results = []
    for variant in (0, 1, 2, 1):
        joint = propose_joints(split, ("a", "b"), "j", 42, geometry,
                               "mortise_tenon", variant=variant)[0]
        parts = materialize(current.raw, [joint], geometry)
        checks, _ = validate_partition(current.original, current.raw, parts, [joint],
                                       geometry, 256, check_sequence=False)
        assert checks["geometry_verified"]
        assert max(checks["final_intersection_volumes"].values()) <= geometry.volume_tolerance
        results.append(parts)
    assert difference_volume(results[0]["a"], results[1]["a"]) > geometry.volume_tolerance
    assert difference_volume(results[1]["a"], results[2]["a"]) > geometry.volume_tolerance
    assert difference_volume(results[1]["a"], results[3]["a"]) < geometry.volume_tolerance


@pytest.mark.parametrize("success", [True, False])
def test_batch_retries_without_new_source_and_saves_each_report(tmp_path, monkeypatch, success):
    import assembly.design.auto_assembly as batch
    import assembly.design.decomposition_assembly as assembly
    current, _, geometry = state()
    counts = dict(source=0, decomposition=0, search=0, export=0)
    def source(*args, **kwargs):
        counts["source"] += 1
        return current.original, {"generator": "test"}, None
    def decompose(*args, **kwargs):
        counts["decomposition"] += 1
        return current
    def search(s, *args, **kwargs):
        counts["search"] += 1
        ok = success and counts["search"] == 2
        s.assembly = dict(success=ok, status="geometry_verified" if ok else "failed", reason="test")
        s.checks["assembly_sequence_checked"] = False
    def export(*args, **kwargs):
        counts["export"] += 1
    monkeypatch.setattr(batch, "generate_source", source)
    monkeypatch.setattr(batch, "decompose_geometry", decompose)
    monkeypatch.setattr(batch, "export_geometry", lambda s, p, *a: p.mkdir(parents=True))
    monkeypatch.setattr(batch, "export_auto", export)
    monkeypatch.setattr(assembly, "assemble_partition", search)
    # This test exercises batch control/reporting only; no dataset CAD exports.
    monkeypatch.setattr(batch.cq.exporters, "export", lambda *a, **k: None)
    manifest = batch.generate_auto_batch(tmp_path/"batch", max_attempts=1, joint_attempts=3,
                                         seed=42, geometry=geometry)
    assert counts["source"] == counts["decomposition"] == 1
    assert counts["search"] == (2 if success else 3)
    assert counts["export"] == int(success)
    assert manifest["successful_count"] == int(success)
    reports = sorted((tmp_path/"batch").glob("*/joint_attempts/*.json"))
    assert len(reports) == counts["search"]
    last = json.loads(reports[-1].read_text(encoding="utf-8"))
    assert last["success"] == success
    assert len(last["joint_attempts"]) == counts["search"]
