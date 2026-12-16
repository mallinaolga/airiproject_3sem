"""Bounded placement retries. Only poses submitted by the model are eligible."""

import json

import numpy as np

from assembly.stl_assembly.geometry import Budget, MeshQuery, Settings, transform
from assembly.stl_assembly.subset import volume_check
from assembly.stl_assembly.validation import validate_assignment

from .judge import triangle_metrics

INSTRUCTION = """A finish is checked against the reference STL. A mismatch keeps the table open.
If repair is present, fix the flagged parts first. Keep good placements. Similar faces may flip a part by 180 degrees.
Prefer an unused option via select. Otherwise use align with a different target from untried_default_targets (omit face and corners). If exhausted, inspect another face or corner order.
Never resubmit unchanged poses. Send finish after your edits in the SAME reply, listing every unplaced ID as extras."""


def instructions(prompt):
    return (
        prompt.replace(
            "A valid finish ends the task.", "A matching finish ends the task."
        )
        + "\n"
        + INSTRUCTION
    )


class Refinement:
    def __init__(self, metric, row):
        self.metric = metric
        self.row = row
        row.update(geometry_checks=0, geometry_rejections=0)
        self.best = None
        self.best_score = -1
        self.attempts = {}
        self.failed = {}
        self.poses = {}
        self.report = None
        self.last_signature = None
        self.same = 0

    def observe(self, table, command, result):
        # Record measurements already returned to the model. Undo restores the
        # corresponding record by matrix, without editing the table here.
        if "max_vertex_distance" not in result:
            return
        key = command["part"]
        deviation = max(
            result["max_face_center_distance"], result["max_vertex_distance"]
        )
        target = command.get("target") if command["op"] == "align" else None
        self.poses[key, table.poses[key].tobytes()] = (deviation, target)
        if (
            self.metric == "triangles"
            and deviation > table.tol
            and target is not None
            and command.get("face", table.default[key]) == table.default[key]
            and command.get("corners", [0, 1, 2]) == [0, 1, 2]
        ):
            self.failed.setdefault(key, set()).add(target)

    @staticmethod
    def signature(table):
        return tuple(sorted((k, m.tobytes()) for k, m in table.poses.items()))

    def hints(self, table):
        changed = (
            self.last_signature is not None
            and self.signature(table) != self.last_signature
        )
        problems = {}
        occupied = {}
        for key, matrix in table.poses.items():
            error, target = self.poses.get((key, matrix.tobytes()), (0, None))
            if self.metric == "triangles" and error > table.tol:
                problems[key] = {"max_error": float(f"{error:.5g}")}
            if target is not None:
                if target in occupied and self.metric == "triangles":
                    problems.setdefault(key, {})["same_target_as"] = occupied[target]
                occupied[target] = key
            if key in problems and target is not None:
                problems[key]["target"] = target
        if self.report and not changed:
            for k in self.report.get("outside", []):
                if k in table.poses:
                    problems.setdefault(k, {})["outside"] = True
        if not problems and not self.report:
            return None
        for key in list(problems)[:12]:
            data = table.act(
                {"op": "inspect_part", "part": key, "ordered": True, "ids_only": True}
            )
            failed = self.failed.get(key, set())
            options = [n for n in data["ids"] if n not in failed and n not in occupied]
            problems[key]["untried_default_targets"] = options[:8]
            if failed:
                problems[key]["failed_default_targets"] = sorted(failed)[:8]
        hints = {"check_parts": dict(list(problems.items())[:12])}
        if self.report:
            hints["last_finish"] = self.report
            hints["unplaced"] = sorted(table.parts.keys() - table.poses.keys())
            if changed and not problems:
                hints["next"] = (
                    "Poses changed since the rejected finish. Submit finish now to check them."
                )
            elif self.same:
                hints["repeated_geometry"] = self.same
            if not problems and not changed:
                hints["next"] = (
                    "Check for missing, extra or overlapping parts. Do not repeat finish without edits."
                )
        return hints

    def check(self, table, answer, turn, seconds):
        # Do not consult component labels, spare lists, Python answers or any
        # hidden transforms. Check only the public target and submitted poses.
        signature = self.signature(table)
        self.last_signature = signature
        if signature in self.attempts:
            self.same += 1
        else:
            self.same = 0
            budget = Budget(seconds)
            if self.metric == "triangles":
                actual = np.concatenate(
                    [
                        transform(table.parts[k].triangles, m)
                        for k, m in table.poses.items()
                    ]
                )
                target = table.target.triangles
                scores = triangle_metrics(actual, target, table.tol, budget)
                matched = round(scores["triangle_recall"] * len(target))
                report = {
                    "geometry": scores["geometry"],
                    "missing_faces": len(target) - matched,
                    "excess_faces": len(actual) - matched,
                }
                score = 2 * matched / (len(actual) + len(target))
            else:
                report, score = surface_check(table, budget)
            self.attempts[signature] = report, score
        report, score = self.attempts[signature]
        self.report = report
        self.row["geometry_checks"] += 1
        if not report["geometry"]:
            self.row["geometry_rejections"] += 1
        if score > self.best_score or report["geometry"]:
            self.best_score = score
            self.best = json.dumps(answer, allow_nan=False)
            self.row["best_turn"] = turn
        return report


def surface_check(table, budget):
    settings = Settings(tolerance=table.tol)
    queries = {
        k: MeshQuery(mesh, settings.samples, 42 + i)
        for i, (k, mesh) in enumerate(table.parts.items())
        if k in table.poses
    }
    reference = MeshQuery(table.target, max(512, settings.samples * 2), 100)
    check = validate_assignment(
        queries, table.poses, reference, table.tol, settings, budget
    )
    passed = check["passed"]
    if passed:
        passed = volume_check(queries, table.poses, reference, table.tol).get(
            "matches", True
        )
    failed = [k for k, part in check["parts"].items() if not part["passed"]]
    report = {"geometry": bool(passed), "outside": failed}
    if not passed:
        report["reason"] = check.get("failure", "volume_mismatch")
    # Prefer poses with more successful checks if no submission fully passed.
    score = sum(d["passed"] for d in check["parts"].values()) / len(queries)
    for name in ("features", "independent_surface"):
        score += check.get("reference", {}).get(name, {}).get("coverage", 0)
    return report, score
