"""Search all part pairs for geometry that can mate at a groove entrance.

This is a candidate finder only. It proposes rigid placements from geometric
features, checks actual B-rep contact/interference, and retains interfaces for
which the existing connector recognizer identifies an integral profile.
It does not use component names, source poses, assembly graphs, or trajectories.
"""
from __future__ import annotations

from itertools import combinations
from pathlib import Path
import time

import numpy as np

from .features import extract
from .grooves import find_grooves
from .matching import pair_candidates, potentially_compatible
from .preparation import load_inputs
from .search import Budget, Limit, Settings


def _jsonable_candidate(candidate):
    return {
        "score": candidate.score,
        "rotation": candidate.rotation.tolist(),
        "translation": candidate.translation.tolist(),
        "evidence": candidate.evidence,
    }


def search_part_set(parts, *, max_seconds=120.0, max_pair_trials=128,
                    max_pair_options=6, max_radial_clearance=0.25):
    """Find possible groove/entry mating pairs in an unordered set of solids.

    Every part is scanned for open groove candidates first. Then every
    potentially compatible unordered pair is checked with the project pose
    hypotheses and exact B-rep contact/interference checks. Results are only
    called *recognized candidates* when the existing interface recognizer
    finds a profile such as rectangular, v, trapezoid, round, dovetail, or t.
    """
    if len(parts) < 2:
        raise ValueError("Need at least two separate parts")
    settings = Settings(max_seconds=max_seconds, max_pair_trials=max_pair_trials,
                        max_pair_options=max_pair_options,
                        max_radial_clearance=max_radial_clearance,
                        check_paths=False)
    settings.validate()
    budget = Budget(max_seconds)

    records = {}
    features = {}
    for name, shape in parts.items():
        budget.check()
        features[name] = extract(shape, budget)
        records[name] = {
            "open_groove_candidates": find_grooves(shape,budget=budget),
            "feature_count": len(features[name]),
        }

    pair_rows = []
    counts = {"pairs_total": 0, "pairs_prefiltered": 0,
              "pairs_with_geometric_candidates": 0,
              "pairs_with_recognized_profiles": 0,
              "pair_search_errors": 0}
    for name_a, name_b in combinations(sorted(parts), 2):
        budget.check()
        counts["pairs_total"] += 1
        if not potentially_compatible(features[name_a], features[name_b], settings):
            continue
        counts["pairs_prefiltered"] += 1
        try:
            candidates, search_counts = pair_candidates(
                parts[name_a], parts[name_b], features[name_a], features[name_b],
                settings, budget)
        except Limit:
            raise
        except Exception as exc:
            counts["pair_search_errors"] += 1
            pair_rows.append({"part_a": name_a, "part_b": name_b,
                              "status": "error", "error": str(exc)[:500]})
            continue
        recognized = [candidate for candidate in candidates
                      if candidate.evidence.get("recognition")]
        if candidates:
            counts["pairs_with_geometric_candidates"] += 1
        if recognized:
            counts["pairs_with_recognized_profiles"] += 1
        pair_rows.append({
            "part_a": name_a,
            "part_b": name_b,
            "status": "recognized_profile" if recognized else
                     "geometric_contact_only" if candidates else "no_candidate",
            "search_counts": search_counts,
            "candidates": [_jsonable_candidate(c) for c in (recognized or candidates)],
        })

    return {
        "geometry_only": True,
        "source_pose_or_graph_used": False,
        "status": "complete",
        "elapsed_seconds": round(time.monotonic() - budget.start, 3),
        "parts_scanned": len(records),
        "parts_with_open_groove_candidates": sum(
            bool(row["open_groove_candidates"]) for row in records.values()),
        "counts": counts,
        "parts": records,
        "pair_candidates": pair_rows,
        "note": (
            "A recognized profile is a geometric mating hypothesis, not proof "
            "that the pair belongs together in the original assembly. Candidate "
            "placements are listed for inspection and later trajectory checking."
        ),
    }


def search_part_root(root, *, max_seconds=120.0, max_pair_trials=128,
                     max_pair_options=6, max_radial_clearance=0.25):
    """Search each STEP component set under a root (e.g. six model folders)."""
    root = Path(root)
    folders = sorted({p.parent for p in root.rglob("*.step")
                      if p.parent.name == "reference_parts"})
    if not folders:
        # Also permit a direct folder of STEP parts.
        if len(list(root.glob("*.step"))) >= 2:
            folders = [root]
        else:
            raise ValueError(f"No reference_parts folders or STEP set found under {root}")
    results = {}
    started = time.monotonic()
    for folder in folders:
        remaining = max_seconds - (time.monotonic() - started)
        if remaining <= 0:
            results[str(folder.relative_to(root))] = {"status": "not_started_time_limit"}
            continue
        label = str(folder.relative_to(root)) if folder != root else root.name
        try:
            result = search_part_set(load_inputs(folder), max_seconds=remaining,
                                     max_pair_trials=max_pair_trials,
                                     max_pair_options=max_pair_options,
                                     max_radial_clearance=max_radial_clearance)
        except Limit:
            results[label] = {"status": "time_limit", "parts_folder": str(folder)}
            continue
        result["parts_folder"] = str(folder)
        results[label] = result
    return {"geometry_only": True, "source_root": str(root.resolve()),
            "max_seconds_total": max_seconds,
            "status": "complete" if all(v.get("status") == "complete" for v in results.values()) else "partial",
            "models": results}
