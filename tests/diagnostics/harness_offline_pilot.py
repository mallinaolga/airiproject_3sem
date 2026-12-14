"""Deterministic integration fixtures only. No model or network involved."""
import json
from pathlib import Path
import sys
from unittest.mock import patch

from assembly.harness.__main__ import main
from assembly.harness.dataset import read
from assembly.harness.report import compare


# A deliberately simple script: look for STL face blocks in sequence, no oracle.
SCRIPT = """
def edges(tri):
    return np.sort(np.linalg.norm(tri - np.roll(tri,1,axis=1),axis=2),axis=1)
start = 0
poses = {}
while start < len(reference):
    for k, mesh in parts.items():
        if k in poses:
            continue
        block = reference[start:start+len(mesh)]
        if len(mesh)!=len(block) or np.max(np.abs(edges(mesh)-edges(block)))>task['tolerance']*2:
            continue
        x,y = mesh.reshape(-1,3), block.reshape(-1,3)
        a,b = x.mean(axis=0), y.mean(axis=0)
        u,s,v = np.linalg.svd((x-a).T @ (y-b))
        r = v.T @ u.T
        if np.linalg.det(r)<0:
            v[-1]*=-1
            r = v.T @ u.T
        mat = np.eye(4)
        mat[:3,:3],mat[:3,3] = r, b-r@a
        if np.max(np.linalg.norm(x@r.T+mat[:3,3]-y,axis=1)) > task['tolerance']:
            continue
        poses[k] = {'matrix':mat.tolist()}
        start += len(mesh)
        break
    else:
        break
print('Faces placed:', start, 'of', len(reference))
answer = dict(poses=poses, extras=sorted(set(parts)-set(poses)),
              order=list(poses),directions={k:[0,0,-1] for k in list(poses)[1:]})
"""


def scripted_reply(model, folder, *args, **kwargs):
    assert model == "offline/scripted"
    data = read(folder / "task.json")
    if "current" not in data:
        return SCRIPT, {}
    parts = data["current"]["parts"]
    if not data["history"]:
        commands = []
        for k, item in parts.items():
            n = item["faces"]
            for face in sorted({item["largest_face"], 0, n//4, n//2, 3*n//4, n-1}):
                commands.append(dict(op="inspect_part",part=k,face=face,ordered=True,ids_only=True))
        return json.dumps({"actions":commands}), {}
    # Intersect several probe sets. The table never chooses a target or a pose.
    starts = {}
    for entry in data["history"][0]["feedback"]:
        command = entry["action"]
        k = command["part"]
        # A partial page cannot disprove a pairing. Ignore overly common probes.
        if entry["result"]["count"] > len(entry["result"]["ids"]):
            continue
        choices = {i-command["face"] for i in entry["result"]["ids"]}
        starts[k] = starts.get(k, choices) & choices
    order, commands = [], []
    offset = 0
    while offset < data["current"]["reference"]["faces"]:
        key = next((k for k in parts if k not in order and offset in starts.get(k, ())),None)
        if key is None:
            break
        commands.append(dict(op="align",part=key,target=offset+parts[key]["largest_face"]))
        order.append(key)
        offset += parts[key]["faces"]
    for k in parts:
        if k not in order and not data["current"]["allow_extras"]:
            commands.append(dict(op="move",part=k,delta=[0,0,0]))
            order.append(k)
    commands.append(dict(op="finish",extras=sorted(set(parts)-set(order)),order=order,
                         directions={k:[0,0,-1] for k in order[1:]}))
    return json.dumps(dict(actions=commands)), {}


def run(manifest, root):
    folders = []
    for solver in ("python","agent","direct"):
        out = root / ("offline_" + solver)
        argv = ["harness","run","--manifest",str(manifest),"--solver",solver,"--seconds","180",
                "--rounds","6","--out",str(out)]
        if solver != "python":
            argv += ["--model","offline/scripted","--online"]
        with patch.object(sys, "argv", argv), \
                patch("assembly.harness.direct.opencode_answer", scripted_reply), \
                patch("assembly.harness.agent.opencode_answer", scripted_reply), \
                patch("assembly.harness.solvers.opencode_answer", side_effect=AssertionError):
            if main():
                raise RuntimeError(solver)
        folders.append(out)
    compare(folders, root/"comparison")


if __name__ == "__main__":
    run(Path(sys.argv[1]), Path(sys.argv[2]))
