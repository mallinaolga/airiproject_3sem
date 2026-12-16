"""Compact observations for the same virtual assembly table."""

from math import floor, log10

from .protocol import InvalidAnswer

SLOT_GUIDE = """Prefer options over raw face IDs. Each slot is a rigid fit of ONE part. max_error means all
triangles checked. surface_rms means a sampled surface fit. Slots are global. Use each slot at most once. First options favor unused regions.
Choose a listed slot for every required part. If extras are allowed, leave unmatched parts out.
For exact triangles check total faces. Submit both actions together, using actual IDs and all unplaced IDs as extras:
{"actions":[{"op":"select","slots":{"p0":0,"p1":1}},{"op":"finish","extras":[]}]}
Omit order and directions. The table plans paths. If no suitable option exists, use manual tools."""


def expand_selections(batch, slots):
    commands = []
    for action in batch:
        if isinstance(action, dict) and action.get("op") == "select":
            choices = action.get("slots")
            if not isinstance(choices, dict) or not choices or any(
                type(s) is not int or (k, s) not in slots for k, s in choices.items()
            ):
                raise InvalidAnswer("Choose one listed slot per selected part.")
            if len(set(choices.values())) != len(choices):
                raise InvalidAnswer("Use distinct slots for different parts.")
            commands.extend(dict(op="seat", part=k, slot=s) for k, s in choices.items())
        else:
            commands.append(action)
    if len(commands) > max(48, len({k for k, _ in slots}) + 1):
        raise InvalidAnswer("too_many_commands")
    return commands


PROMPT = """Operate a persistent STL assembly table. No external tools or code. JSON only.
parts: faces, XYZ bounds, placed, ids = possible reference face IDs for its default largest face (ordered edges, not verified). For manual fit, pick one ID from EACH part’s own ids. Never use a target twice. Fit assigns poses. Match the reference face count. No extras unless allow_extras.
Reply e.g. {"actions":[{"op":"fit","targets":{"p0":3,"p1":8}},{"op":"finish","extras":[]}]} using YOUR IDs. Paths are planned automatically. extras lists all unplaced IDs.
Fit and finish together if confident. Otherwise check max errors vs tolerance then correct and finish. Last turn must finish. Other actions: {"op":"inspect_part","part":"p0","face":4,"offset":0,"ordered":true,"ids_only":true}, {"op":"align","part":"p0","face":4,"target":3,"corners":[0,1,2]}, {"op":"remove","part":"p0"}, {"op":"check_collision","part":"p0"}. Never repeat identical inspections."""


def candidates(table):
    result = {}
    for key in table.parts:
        data = table.act(
            {"op": "inspect_part", "part": key, "ordered": True, "ids_only": True}
        )
        ids = data["ids"][: max(12, table.choices)]
        result[key] = {"ids": ids}
        if data["count"] > len(ids):
            result[key]["total_ids"] = data["count"]
    return result


def short(value, digits):
    if isinstance(value, float):
        n = round(value, digits)
        return int(n) if n.is_integer() else n
    if isinstance(value, list):
        return [short(v, digits) for v in value]
    if isinstance(value, dict):
        return {k: short(v, digits) for k, v in value.items()}
    return value


def observation(table, ids, history, turn, rounds, extra):
    digits = max(0, 2 - floor(log10(table.tol)))
    view = table.view()
    view["reference"].pop("largest_face", None)
    for key, part in view["parts"].items():
        part.update(ids[key])
    # Exact geometry stays on the table. Round display coordinates only.
    view = short(view, digits)
    feedback = []
    if history:
        for record in history[-1]["feedback"]:
            result = record.get("result")
            if not isinstance(result, dict):
                feedback.append(record)
                continue
            if "max_vertex_distance" in result:
                action = record["action"]
                feedback.append(
                    {
                        "part": action["part"],
                        **({"slot": action["slot"]} if action["op"] == "seat"
                           else {"target": action.get("target")}),
                        "max_error": round(
                            max(
                                result["max_vertex_distance"],
                                result["max_face_center_distance"],
                            ),
                            digits,
                        ),
                    }
                )
            elif "reference" not in result:
                feedback.append(short(record, digits))
    return {
        "instructions": PROMPT,
        "additional_instructions": extra,
        "turn": turn,
        "turns_left_including_this": rounds - turn + 1,
        "current": view,
        "history": feedback,
    }


def expand(batch, ids):
    """Expand only explicit choices. Never pick an ID or submit for the model."""
    commands = []
    for action in batch:
        if isinstance(action, dict) and action.get("op") == "fit":
            targets = action.get("targets")
            if (
                not isinstance(targets, dict)
                or not targets
                or not targets.keys() <= ids.keys()
            ):
                raise InvalidAnswer(
                    "fit needs a nonempty targets object keyed by part IDs."
                )
            for key, target in targets.items():
                if type(target) is not int or target not in ids[key]["ids"]:
                    raise InvalidAnswer(
                        f"Choose a listed ID for {key} or inspect another face and use align."
                    )
            commands.extend(
                {"op": "align", "part": key, "target": target}
                for key, target in targets.items()
            )
        else:
            commands.append(action)
        if len(commands) > max(48, len(ids) + 1):
            raise InvalidAnswer("too_many_commands")
    assigned = {}
    for command in commands:
        if not isinstance(command, dict) or command.get("op") != "align":
            continue
        target, key = command.get("target"), command.get("part")
        if (
            type(target) is int
            and isinstance(key, str)
            and assigned.setdefault(target, key) != key
        ):
            raise InvalidAnswer(
                f"Target {target} is repeated. Choose distinct IDs for different parts."
            )
    return commands
