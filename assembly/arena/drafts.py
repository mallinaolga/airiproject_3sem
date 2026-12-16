"""Visual diagnostics for direct agents. Never treated as scored answers."""

from assembly.harness.dataset import read


def draft(trial, row, case, seed):
    if row["status"] != "no_submission" or "actions" not in row:
        return None
    saved = trial / "draft.json"
    if saved.is_file():
        return read(saved)
    # Older trials have no snapshot. Replay only successful pose edits locally.
    from assembly.harness.__main__ import load_task
    from assembly.harness.direct import Table

    target, parts, _ = load_task(case, seed)
    table = Table(target, parts, row["tolerance"], case["allow_extras"], 1)
    reason = "missing_finish"
    for turn in range(1, row["agent_rounds"] + 1):
        trace = trial / f"turn_{turn:02d}" / "actions.json"
        if not trace.exists():
            return None
        for item in read(trace):
            cmd = item.get("action")
            if not isinstance(cmd, dict):
                continue
            op = cmd.get("op")
            result = item.get("result", {})
            if op == "finish":
                reason = result.get("error", "invalid_finish")
            if "error" not in result and op in (
                "place",
                "move",
                "align",
                "rotate",
                "remove",
                "undo",
            ):
                table.act(cmd)
    return {
        "poses": {k: {"matrix": v.tolist()} for k, v in table.poses.items()},
        "reason": reason,
    }
