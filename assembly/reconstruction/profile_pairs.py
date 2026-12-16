"""Geometry-only discovery of complementary groove and tongue part pairs.

This module intentionally reads only the individual ``part_N.step`` files.
It does not load assembly metadata, source transforms, joint graphs or paths.
An exported STL is a ranked *hypothesis* for manual inspection, never a claim
that the pair is a known source connection.
"""
from __future__ import annotations

from itertools import combinations
import json
from pathlib import Path
import re
import time

import cadquery as cq
import numpy as np

from assembly.design.assembly_validation import overlap_volume, transform_part
from assembly.design.geometry_analysis import load_part
from .features import extract
from .matching import pair_candidates, potentially_compatible
from .preparation import save_json
from .search import Budget, Limit, Settings


_PART_FILE = re.compile(r"^part_(\d+)\.step$", re.IGNORECASE)


def load_component_parts(folder: Path) -> dict[str, cq.Shape]:
    """Load only the assembly's individual part_N STEP files."""
    folder = Path(folder)
    paths = sorted(
        (p for p in folder.iterdir() if p.is_file() and _PART_FILE.match(p.name)),
        key=lambda p: int(_PART_FILE.match(p.name).group(1)),
    )
    if len(paths) < 2:
        # Also support a clean folder containing only individual STEP solids.
        paths = sorted(folder.glob("*.step"))
    if len(paths) < 2:
        raise ValueError(f"Expected individual STEP parts in {folder}")
    parts = {}
    for path in paths:
        shape = load_part(path)
        solids = shape.Solids()
        if not shape.isValid() or len(solids) != 1 or solids[0].Volume() <= 0:
            raise ValueError(f"{path.name}: expected one valid positive-volume solid")
        parts[path.stem] = solids[0]
    return parts


def _canonical_normal(normal: np.ndarray) -> np.ndarray:
    value = np.asarray(normal, dtype=float)
    value = value / max(np.linalg.norm(value), 1e-15)
    for component in value:
        if abs(component) > 1e-8:
            if component < 0:
                value = -value
            break
    return value


def _axis_group(groups: list[dict], normal: np.ndarray) -> dict:
    canonical = _canonical_normal(normal)
    for group in groups:
        if abs(float(np.dot(canonical, group["normal"]))) > 0.999:
            return group
    group = {"normal": canonical, "area": 0.0, "best_coverage": 0.0,
             "matched_face_pairs": 0, "max_gap": 0.0}
    groups.append(group)
    return group


def _projected_planar_matches(fixed: cq.Shape, moving: cq.Shape,
                              max_clearance: float, budget: Budget) -> list[dict]:
    """Measure overlap of opposed planar faces after projecting across a gap.

    Projecting one face onto the other's plane lets us recognize designed
    clearance fits. The area intersection is still computed by OCC on the
    actual B-rep faces; bounding boxes or face-centre proximity alone do not
    count as a profile match.
    """
    faces_a = [f for f in fixed.Faces() if f.geomType() == "PLANE"]
    faces_b = [f for f in moving.Faces() if f.geomType() == "PLANE"]
    groups: list[dict] = []
    for face_a in faces_a:
        budget.check()
        area_a = float(face_a.Area())
        if area_a <= 1e-14:
            continue
        center_a = np.asarray(face_a.Center().toTuple(), dtype=float)
        normal_a = np.asarray(face_a.normalAt().toTuple(), dtype=float)
        normal_a /= max(np.linalg.norm(normal_a), 1e-15)
        for face_b in faces_b:
            normal_b = np.asarray(face_b.normalAt().toTuple(), dtype=float)
            normal_b /= max(np.linalg.norm(normal_b), 1e-15)
            if float(np.dot(normal_a, normal_b)) > -0.999:
                continue
            center_b = np.asarray(face_b.Center().toTuple(), dtype=float)
            signed_gap = float(np.dot(center_b - center_a, normal_a))
            area_b = float(face_b.Area())
            if area_b <= 1e-14:
                continue
            # Clearance should scale with the small feature. This admits the
            # 4-6% offsets used by CADGen profiles without allowing an
            # unrelated distant plane to count as a fit.
            local_limit = min(max_clearance,
                              max(1e-8, 0.085 * np.sqrt(min(area_a, area_b))))
            if abs(signed_gap) > local_limit:
                continue
            budget.check()
            try:
                projected_b = transform_part(face_b, np.eye(3), -signed_gap * normal_a)
                common = float(face_a.intersect(projected_b).Area())
            except Exception:
                continue
            if common <= max(1e-14, min(area_a, area_b) * 1e-8):
                continue
            coverage = min(1.0, common / min(area_a, area_b))
            # Tiny slivers at adjacent B-rep boundaries are not evidence.
            if coverage < 0.35:
                continue
            group = _axis_group(groups, normal_a)
            group["area"] += common
            group["best_coverage"] = max(group["best_coverage"], coverage)
            group["matched_face_pairs"] += 1
            group["max_gap"] = max(group["max_gap"], abs(signed_gap))
    groups = [g for g in groups if g["best_coverage"] >= 0.55]
    groups.sort(key=lambda g: (-g["area"], -g["best_coverage"]))
    return [{"normal": np.round(g["normal"], 6).tolist(),
             "projected_overlap_area": float(g["area"]),
             "best_face_coverage": float(g["best_coverage"]),
             "matched_face_pairs": int(g["matched_face_pairs"]),
             "max_surface_gap": float(g["max_gap"])} for g in groups]


def _validate_profile_fit(fixed: cq.Shape, moving: cq.Shape, candidate,
                          features_a, features_b, settings: Settings,
                          budget: Budget) -> dict | None:
    placed = transform_part(moving, candidate.rotation, candidate.translation)
    min_volume = min(float(fixed.Volume()), float(placed.Volume()))
    collision = overlap_volume(fixed, placed)
    collision_ratio = collision / max(min_volume, 1e-30)
    # Both absolute and relative limits matter because this dataset includes
    # very small profiles as well as multi-millimetre ones.
    if collision > settings.volume_tolerance or collision_ratio > 1e-5:
        return None

    evidence = candidate.evidence
    if evidence.get("type") == "plane":
        support=evidence.get('surface_support',{})
        if support.get('measurement')=='projected_brep':
            # pair_candidates already measured these exact surfaces at this
            # pose. Reuse that certificate instead of extracting and Boolean-
            # intersecting every face pair for a second time.
            groups=[dict(normal=g['normal'],projected_overlap_area=g['area'],
                         best_face_coverage=g['coverage'],max_surface_gap=g['max_gap'])
                    for g in support['directions']]
        else:
            groups = _projected_planar_matches(fixed, placed,
                                                settings.max_radial_clearance, budget)
        # A single broad face is only flat contact. At least two different
        # profile-wall directions must overlap to qualify as a groove fit.
        if len(groups) < 2:
            return None
        coverage = [g["best_face_coverage"] for g in groups[:4]]
        profile_score = 10.0 * len(groups) + sum(coverage)
        family = "multiwall_profile"
    elif evidence.get("type") == "cylinder":
        gap = float(evidence.get("radial_clearance", float("inf")))
        engagement = float(evidence.get("axial_engagement", 0.0))
        feature_a = next((f for f in features_a
                          if f.face_id == evidence.get("fixed_face") and f.kind == "cylinder"), None)
        feature_b = next((f for f in features_b
                          if f.face_id == evidence.get("moving_face") and f.kind == "cylinder"), None)
        # Coaxial cylinders alone can be a pin/bore rather than an open groove.
        # Require meaningful engagement and small relative clearance; label
        # this only as a curved profile hypothesis for visual review.
        if feature_a is None or feature_b is None or {feature_a.role, feature_b.role} != {"inner", "outer"}:
            return None
        radius = min(feature_a.radius, feature_b.radius)
        if gap > min(settings.max_radial_clearance, 0.08 * max(radius, 1e-8)):
            return None
        if engagement < 0.5 * min(feature_a.length, feature_b.length):
            return None
        if min(feature_a.angle, feature_b.angle) < 2.2:
            return None
        groups = []
        profile_score = 8.0 + min(1.0, engagement / max(1e-12, min(feature_a.length, feature_b.length)))
        family = "curved_profile"
    else:
        return None

    recognition = evidence.get("recognition") or []
    recognized_profiles = []
    for item in recognition:
        profile = item.get("profile") or {}
        label = profile.get("kind") or item.get("kind")
        if label:
            recognized_profiles.append(str(label))
    profile_score += 8.0 * len(recognized_profiles)
    profile_score += min(4.0, np.log1p(sum(g.get("projected_overlap_area", 0.0)
                                           for g in groups)))
    return {
        "profile_fit": True,
        "profile_family": family,
        "recognized_profiles": sorted(set(recognized_profiles)),
        "profile_surface_directions": groups,
        "profile_surface_direction_count": len(groups),
        "intersection_volume": float(collision),
        "relative_intersection_volume": float(collision_ratio),
        "profile_score": float(profile_score),
        "pose": {"rotation": candidate.rotation.tolist(),
                 "translation": candidate.translation.tolist()},
        "matcher_evidence": evidence,
    }


def detect_profile_pairs(parts: dict[str, cq.Shape], *, max_seconds: float = 300.0,
                         max_pair_trials: int = 96, max_pair_options: int = 12,
                         max_exports: int = 10) -> dict:
    """Find and rank groove/tongue mating hypotheses from STEP geometry only."""
    if len(parts) < 2:
        raise ValueError("Need at least two separate solids")
    settings = Settings(max_seconds=max_seconds,
                        max_pair_trials=max_pair_trials,
                        max_pair_options=max_pair_options,
                        max_radial_clearance=0.25,
                        check_paths=False)
    settings.validate()
    budget = Budget(max_seconds)
    features = {name: extract(shape, budget) for name, shape in parts.items()}
    pair_rows = []
    counts = {"possible_pairs": len(parts) * (len(parts) - 1) // 2,
              "prefiltered_pairs": 0, "pairs_with_pose_candidates": 0,
              "profile_fit_pairs": 0, "flat_contact_rejected": 0,
              "pair_errors": 0}
    status = "complete"
    try:
        for name_a, name_b in combinations(sorted(parts), 2):
            budget.check()
            if not potentially_compatible(features[name_a], features[name_b], settings):
                continue
            counts["prefiltered_pairs"] += 1
            try:
                candidates, search_counts = pair_candidates(
                    parts[name_a], parts[name_b], features[name_a], features[name_b],
                    settings, budget)
            except Limit:
                raise
            except Exception as error:
                counts["pair_errors"] += 1
                pair_rows.append({"part_a": name_a, "part_b": name_b,
                                  "status": "search_error",
                                  "error": f"{type(error).__name__}: {error}"[:400]})
                continue
            if candidates:
                counts["pairs_with_pose_candidates"] += 1
            fits = []
            flat_rejections = 0
            for candidate in candidates:
                budget.check()
                fit = _validate_profile_fit(parts[name_a], parts[name_b], candidate,
                                            features[name_a], features[name_b], settings, budget)
                if fit is None:
                    if candidate.evidence.get("type") == "plane":
                        flat_rejections += 1
                    continue
                fit.update(part_a=name_a, part_b=name_b,
                           score=float(candidate.score + fit["profile_score"]))
                fits.append(fit)
            counts["flat_contact_rejected"] += flat_rejections
            if fits:
                counts["profile_fit_pairs"] += 1
                fits.sort(key=lambda row: -row["score"])
                pair_rows.append({"part_a": name_a, "part_b": name_b,
                                  "status": "profile_fit_candidate",
                                  "search_counts": search_counts,
                                  "best": fits[0],
                                  "other_profile_fits": len(fits) - 1})
            elif candidates:
                pair_rows.append({"part_a": name_a, "part_b": name_b,
                                  "status": "flat_or_unmatched_contact_rejected",
                                  "search_counts": search_counts})
    except Limit:
        status = "time_limit_partial"

    pair_rows = [row for row in pair_rows if row.get("status") == "profile_fit_candidate"]
    pair_rows.sort(key=lambda row: -row["best"]["score"])
    return {
        "geometry_only": True,
        "source_pose_graph_and_trajectory_used": False,
        "status": status,
        "elapsed_seconds": round(time.monotonic() - budget.start, 3),
        "parts_scanned": len(parts),
        "counts": counts,
        "ranked_profile_pairs": pair_rows,
        "requested_stl_count": max_exports,
        "note": ("These are geometry-derived mating hypotheses for manual review. "
                 "A single planar contact is excluded; a profile hypothesis is "
                 "not a verified source joint or installation trajectory."),
    }


def run_profile_pair_detection(parts_folder: Path, output_folder: Path, *,
                               max_seconds: float = 300.0,
                               max_pair_trials: int = 96,
                               max_pair_options: int = 12,
                               max_exports: int = 10) -> dict:
    """Run the detector and export the top non-duplicate pair poses as STL."""
    parts_folder, output_folder = Path(parts_folder), Path(output_folder)
    parts = load_component_parts(parts_folder)
    output_folder.mkdir(parents=True, exist_ok=True)
    if any(output_folder.iterdir()):
        raise FileExistsError(f"Output folder is not empty: {output_folder}")
    report = detect_profile_pairs(parts, max_seconds=max_seconds,
                                  max_pair_trials=max_pair_trials,
                                  max_pair_options=max_pair_options,
                                  max_exports=max_exports)
    exported = []
    for row in report["ranked_profile_pairs"][:max_exports]:
        best = row["best"]
        a_name, b_name = row["part_a"], row["part_b"]
        pose = best["pose"]
        placed_b = transform_part(parts[b_name], np.asarray(pose["rotation"]),
                                  np.asarray(pose["translation"]))
        index = len(exported) + 1
        filename = f"pair_{index:02d}_{a_name}_{b_name}.stl"
        compound = cq.Compound.makeCompound([parts[a_name], placed_b])
        cq.exporters.export(compound, str(output_folder / filename),
                            exportType="STL", tolerance=0.05,
                            angularTolerance=0.1)
        exported.append({"index": index, "file": filename,
                         "part_a": a_name, "part_b": b_name,
                         "profile_family": best["profile_family"],
                         "recognized_profiles": best["recognized_profiles"],
                         "score": best["score"],
                         "profile_surface_direction_count": best["profile_surface_direction_count"],
                         "profile_surface_directions": best["profile_surface_directions"],
                         "candidate_pose": best["pose"]})
    report["stl_files_written"] = len(exported)
    report["stl_pairs"] = exported
    report["output_folder"] = str(output_folder.resolve())
    save_json(output_folder / "report.json", report)
    return report
