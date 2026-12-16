"""Stateful virtual assembly table. Only explicit agent actions change poses."""
import json
import subprocess
import time

import numpy as np
from scipy.spatial import cKDTree
from scipy.spatial.transform import Rotation

from assembly.stl_assembly.geometry import Budget, MeshQuery, SearchLimit, collision, rigid_fit, transform
from assembly.stl_assembly.triangle_layout import _edge_lengths
from . import compact, refinement
from .placements import suggestions
from .cloud import MODELS, cloud_answer
from .codex_cli import CODEX_MODEL, codex_answer
from .dataset import read, write
from .local import ContextLimit, local_answer
from .protocol import InvalidAnswer, decode, numeric, pose_matrix, unique_object
from .solvers import opencode_answer, record_usage


PROMPT = """Operate the 3D assembly table. Choose placements. A geometric planner computes installation paths. No code.
Recreate the reference STL in its XYZ frame. Return ONLY JSON {"actions":[...]}.
Batch up to 48 actions per turn. Commands execute in order. The table persists across turns.
Observe feedback, revise, then finish before the turn limit. The final judge is separate.
Your initial view lists bounds, face counts and one large face per mesh (zero based).
Unplaced parts start in their input coordinates. Commands:
{"op":"inspect_part","part":"p0","face":5,"offset":0} inspect this local face and page
through reference faces with similar edge lengths. Omit face for the default large face.
Add "ids_only":true to get up to 256 similar reference face IDs without coordinates.
Set "ordered":true to require similar edges in the same vertex order as well.
These geometric measurements are not verified matches. Choose faces and corners yourself.
{"op":"align","part":"p0","face":5,"target":240,"corners":[0,1,2]} position a part
by pairing its three input vertices to the specified reference face corners in this order.
Omit face to use the default face, omit corners to keep original vertex order.
{"op":"move","part":"p0","delta":[1,2,3]} translate relative to current position in world axes.
{"op":"rotate","part":"p0","axis":[0,0,1],"degrees":90} rotate about current vertex mean.
{"op":"place","part":"p0","matrix":[[1,0,0,1],[0,1,0,0],[0,0,1,0],[0,0,0,1]]} set absolute pose.
Each placement gives approximate nearest reference vertex and triangle center distances and bounds. These are one-way only.
{"op":"view_assembly"} view positions. {"op":"check_collision","part":"p0"} check against placed parts.
{"op":"measure_distance","part":"p0","to":"p1"} minimum vertex distance (or to "reference").
{"op":"undo"} undo last pose edit. {"op":"remove","part":"p0"} unplace.
{"op":"finish","extras":["p2"]}
Submit placed parts only. List ALL unplaced IDs as extras, permitted only if allow_extras.
Omit order and directions for automatic planning. A valid finish ends the task.
align already sets the pose. Do not follow it with place. Check feedback first.
Never repeat an identical inspection. After inspecting, align using the returned IDs.
If allow_extras is false, extras MUST be []. Installed IDs must never be in extras.
On your last turn include finish after any remaining edits, even if unsure of the path.
Examples are syntax only. Never copy example values without measuring."""


def vector(value):
    v = numeric(value, (3,))
    length = np.linalg.norm(v)
    if length <= 1e-12:
        raise InvalidAnswer("zero_vector")
    return v / length


def index(value, size):
    if type(value) is not int or not 0 <= value < size:
        raise InvalidAnswer("invalid_index")
    return value


class Table:
    def __init__(self, target, parts, tolerance, extras, choices):
        self.slots = {}
        self.target, self.parts = target, parts
        self.tol, self.extras = tolerance, extras
        self.choices = min(choices, 32)
        self.poses, self.undo, self.queries = {}, [], {}
        self.vertices = cKDTree(target.vertices)
        self.centers = cKDTree(target.triangles_center)
        self.edges = cKDTree(_edge_lengths(target.triangles))
        self.default = {k: int(m.area_faces.argmax()) for k, m in parts.items()}

    def points(self, key):
        return transform(self.parts[key].vertices, self.poses.get(key, np.eye(4)))

    def view(self):
        def describe(mesh, points):
            return dict(faces=len(mesh.faces), bounds=[points.min(0).tolist(), points.max(0).tolist()],
                        largest_face=int(mesh.area_faces.argmax()))
        return dict(allow_extras=self.extras, tolerance=self.tol,
                    reference=describe(self.target, self.target.vertices),
                    parts={k: dict(placed=k in self.poses, **describe(m, self.points(k)))
                           for k, m in self.parts.items()})

    def inspect(self, source, offset, ordered, ids_only):
        matches = sorted(self.edges.query_ball_point(_edge_lengths(source[None])[0], 2*self.tol, p=np.inf))
        if ordered and matches:
            def lengths(triangles):
                return np.linalg.norm(triangles - np.roll(triangles, 1, axis=-2), axis=-1)
            delta = lengths(self.target.triangles[matches]) - lengths(source)
            matches = np.asarray(matches)[np.max(np.abs(delta), axis=1) <= 2*self.tol].tolist()
        if ids_only:
            return dict(count=len(matches), offset=offset, ids=matches[offset:offset+256])
        page = matches[offset:offset+self.choices]
        return dict(input_triangle=source.tolist(), count=len(matches), offset=offset,
                    reference_faces={str(i): self.target.triangles[i].tolist() for i in page})

    def act(self, command):
        if not isinstance(command, dict):
            raise InvalidAnswer("expected_action_object")
        op = command["op"]
        if op == "view_assembly":
            return self.view()
        if op == "undo":
            if not self.undo:
                raise InvalidAnswer("empty_history")
            key, previous = self.undo.pop()
            if previous is None:
                self.poses.pop(key, None)
            else:
                self.poses[key] = previous
            return dict(restored=key, placed=key in self.poses)
        if op == "finish":
            answer = dict(poses={k: {"matrix": p.tolist()} for k, p in self.poses.items()},
                          extras=command["extras"])
            for name in ("order", "directions"):
                if name in command:
                    answer[name] = command[name]
            decode(json.dumps(answer), self.parts, self.extras)
            return dict(answer=answer)
        key = command["part"]
        if key not in self.parts:
            raise InvalidAnswer("unknown_part")
        if op == "remove":
            if key not in self.poses:
                raise InvalidAnswer("not_placed")
            self.undo.append((key, self.poses.pop(key)))
            return dict(removed=key)
        if op == "measure_distance":
            to = command["to"]
            tree = self.vertices if to == "reference" else cKDTree(self.points(to))
            return dict(min_vertex_distance=float(tree.query(self.points(key))[0].min()))
        if op == "check_collision":
            for k in [key, *self.poses]:
                if k not in self.queries:
                    self.queries[k] = MeshQuery(self.parts[k])
            hits, unknown = [], []
            for other, pose in self.poses.items():
                if key == other:
                    continue
                a, b = self.queries[key], self.queries[other]
                if not a.closed or not b.closed:
                    unknown.append(other)
                elif collision(a, self.poses.get(key, np.eye(4)), b, pose, self.tol):
                    hits.append(other)
            return dict(collisions=hits, open_mesh=unknown)
        matrix = self.poses.get(key, np.eye(4)).copy()
        if op in ("align", "inspect_part"):
            mesh = self.parts[key]
            face = index(command.get("face", self.default[key]), len(mesh.faces))
            source = mesh.triangles[face]
            if op == "inspect_part":
                offset = index(command.get("offset", 0), len(self.target.faces)+1)
                return self.inspect(source, offset, command.get("ordered", False),
                                    command.get("ids_only", False))
            dst = index(command["target"], len(self.target.faces))
            corners = command.get("corners", [0, 1, 2])
            if not isinstance(corners, list) or sorted(index(i, 3) for i in corners) != [0, 1, 2]:
                raise InvalidAnswer("invalid_corners")
            matrix = rigid_fit(source, self.target.triangles[dst][corners])
        elif op == "seat":
            slot = command["slot"]
            if type(slot) is not int or (key, slot) not in self.slots:
                raise InvalidAnswer("unknown_slot")
            matrix = self.slots[key, slot]
            if any(k != key and self.slots.get((k, slot)) is pose for k, pose in self.poses.items()):
                raise InvalidAnswer("occupied_slot")
        elif op == "move":
            matrix[:3, 3] += numeric(command["delta"], (3,))
        elif op == "rotate":
            angle = np.deg2rad(numeric(command["degrees"], ()))
            rot = Rotation.from_rotvec(angle*vector(command["axis"])).as_matrix()
            center = self.points(key).mean(0)
            matrix[:3, :3] = rot @ matrix[:3, :3]
            matrix[:3, 3] = center + rot @ (matrix[:3, 3] - center)
        elif op == "place":
            matrix = pose_matrix({"matrix": command["matrix"]}, key, None)
        else:
            raise InvalidAnswer("unknown_action")
        points = transform(self.parts[key].vertices, matrix)
        d = self.vertices.query(points)[0]
        centers = transform(self.parts[key].triangles_center, matrix)
        center_error = self.centers.query(centers)[0]
        self.undo.append((key, self.poses.get(key)))
        self.poses[key] = matrix
        return dict(max_face_center_distance=float(center_error.max()),
                    max_vertex_distance=float(d.max()), mean_vertex_distance=float(d.mean()),
                    bounds=[points.min(0).tolist(), points.max(0).tolist()])


def actions(text):
    data = json.loads(text, object_pairs_hook=unique_object)
    json.dumps(data, allow_nan=False)
    if not isinstance(data, dict) or set(data) != {"actions"}:
        raise InvalidAnswer("expected_actions")
    batch = data["actions"]
    if not isinstance(batch, list) or not 1 <= len(batch) <= 48:
        raise InvalidAnswer("expected_1_to_48_actions")
    return batch


def solve_direct(args, target, parts, tolerance, extras, folder, row, started):
    repair = refinement.Refinement(args.metric, row) if getattr(args, "refine", False) else None
    try:
        submitted = _play(args, target, parts, tolerance, extras, folder, row, started, repair)
    except subprocess.TimeoutExpired:
        if repair is None or repair.best is None:
            raise
        # The provider may have processed part of the unfinished request.
        row.update(refine_stop="timeout", usage_incomplete=True)
        return repair.best
    if repair is not None and submitted is None and repair.best is not None:
        row["refine_stop"] = row.get("status", "input_limit")
        return repair.best
    return submitted


def _play(args, target, parts, tolerance, extras, folder, row, started, repair):
    def remaining():
        seconds = args.seconds - (time.perf_counter() - started)
        if seconds <= 0:
            raise subprocess.TimeoutExpired("direct", args.seconds)
        return seconds

    table = Table(target, parts, tolerance, extras, args.choices)
    catalog = suggestions(table, Budget(min(remaining() * .2, 15)), getattr(args, "metric", "triangles"))
    row["parts_with_slots"] = sum(bool(v) for v in catalog.values())
    history = []
    brief = getattr(args,"compact",False)
    ids = compact.candidates(table) if brief else None
    replay = getattr(args,"resume",False) and (folder / "interrupted.json").is_file()
    reason = "missing_finish"
    row.update(agent_rounds=0, actions=0, action_errors=0, usage={}, task_bytes=0)
    for turn in range(1, args.rounds+1):
        turn_dir = folder / f"turn_{turn:02d}"
        turn_dir.mkdir(exist_ok=True)
        task = turn_dir / "task.json"
        if brief:
            request = compact.observation(table,ids,history,turn,args.rounds,args.prompt_text)
        else:
            request = dict(instructions=PROMPT, additional_instructions=args.prompt_text,
                           turn=turn, turns_left_including_this=args.rounds-turn+1,
                           current=table.view(), history=history)
        if table.slots:
            request["instructions"] = compact.SLOT_GUIDE + "\n" + request["instructions"]
            for key, options in catalog.items():
                part = request["current"]["parts"][key]
                part["options"] = options
                for option in options:
                    slot = option["slot"]
                    if table.slots[key, slot] is table.poses.get(key):
                        part["selected_slot"] = slot
        if repair is not None:
            request["instructions"] = refinement.instructions(request["instructions"])
            hints = repair.hints(table)
            if hints:
                request["repair"] = hints
            if repair.report is not None and not brief:
                # The correction summary replaces stale, often very large observations.
                request["history"] = history[-1:]
        payload=json.dumps(request, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
        saved = turn_dir / "actions.json"
        replay = replay and saved.is_file() and task.is_file() and task.read_text(encoding="utf-8")==payload
        if not replay:
            task.write_text(payload,encoding="utf-8")
        size = task.stat().st_size
        if size > args.max_bytes:
            row["status"] = "input_limit"
            return None
        row["task_bytes"] += size
        row["agent_rounds"] = turn
        if replay:
            # Restore the table, not a second paid request. The config and file hashes
            # have already been checked by the harness. New observations must match.
            cached = read(saved)
            commands = [event["action"] for event in cached if "action" in event]
            reply = ""
            usage = read(turn_dir/"usage.json") if (turn_dir/"usage.json").exists() else {}
            row["replayed_rounds"] = turn
        elif not args.local_port and args.model in (*MODELS, CODEX_MODEL):
            transport = codex_answer if args.model == CODEX_MODEL else cloud_answer
            reply, usage = transport(args.model, request, remaining(), online=args.online)
        elif args.local_port:
            try:
                reply, usage = local_answer(args.model, args.local_port, request, remaining())
            except ContextLimit:
                row.update(status="input_limit", error="lmstudio_context_limit")
                return None
        else:
            reply, usage = opencode_answer(args.model, turn_dir, remaining(), args.online,
                                           instruction="Operate the assembly table. Return only JSON actions.")
        if not replay:
            write(turn_dir / "usage.json", usage)
        record_usage(row, usage)
        trace = []
        try:
            if replay:
                batch = commands
                if not commands:
                    trace = cached
                    row["action_errors"] += 1
            else:
                batch = actions(reply)
                batch = compact.expand_selections(batch, table.slots)
                if brief:
                    batch = compact.expand(batch, ids)
        except InvalidAnswer as error:
            batch = []
            row["action_errors"] += 1
            trace.append(dict(error=str(error)[:150] if brief else "Return a JSON object with 1 to 48 actions."))
        except (ValueError, RecursionError):
            batch = []
            row["action_errors"] += 1
            trace.append(dict(error="Return a JSON object with 1 to 48 actions."))
        for command in batch:
            remaining()
            row["actions"] += 1
            try:
                result = table.act(command)
            except (TypeError, KeyError, ValueError, OverflowError) as error:
                row["action_errors"] += 1
                result = dict(error=str(error)[:150])
            if isinstance(command, dict) and command.get("op") == "finish" and "error" in result:
                reason = result["error"]
                if reason == "invalid_partition":
                    result["hint"] = ("extras must contain exactly the unplaced IDs" if extras else
                                      "This task has NO extras. Place all IDs and send extras: []")
            if repair is not None:
                repair.observe(table, command, result)
                if "answer" in result:
                    try:
                        report = repair.check(table, result["answer"], turn, remaining())
                    except (SearchLimit, subprocess.TimeoutExpired):
                        # A partial pre-check must never mark geometry as correct.
                        row["refine_stop"] = "check_timeout"
                        trace.append(dict(action=command, result={"check":"timeout"}))
                        write(turn_dir / "actions.json", trace)
                        return repair.best or json.dumps(result["answer"])
                    if not report["geometry"]:
                        trace.append(dict(action=command, result={"finish_rejected":report}))
                        break
                    row["refine_stop"] = "matched"
            trace.append(dict(action=command, result=result))
            if repair is None or "answer" not in result:
                remaining()
            if "answer" in result:
                write(turn_dir / "actions.json", trace)
                return json.dumps(result["answer"])
        if not replay:
            write(turn_dir / "actions.json", trace)
        history.append(dict(turn=turn, feedback=trace))
    if repair is not None:
        row["refine_stop"] = "round_limit"
        if repair.best is not None:
            return repair.best
    write(folder / "draft.json", dict(
        poses={k: {"matrix": p.tolist()} for k, p in table.poses.items()}, reason=reason))
    row["status"] = "no_submission"
    return None
