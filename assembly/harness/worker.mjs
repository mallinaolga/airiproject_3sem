// Run one agent program in the browser build of CPython. Only the harness
// passes data in. The process has no filesystem, network or subprocess grants.
const runtime = globalThis.Deno;
const write = runtime.stdout.writeSync.bind(runtime.stdout);
const input = await new Response(runtime.stdin.readable).json();
const decode = value => Uint8Array.fromBase64(value);
const files = input.assets;
const output = [];
const log = message => {
  if (output.length < 60) output.push(String(message).slice(0, 1000));
};

// Expose a local, in-memory worker environment to the Pyodide loader.
for (const [key, value] of Object.entries({
  process: undefined, Deno: undefined, self: globalThis, location: new URL("https://local.invalid/worker.js")
})) Object.defineProperty(globalThis, key, {value, configurable:true});
globalThis.importScripts = url => {
  const name = new URL(url).pathname.split("/").pop();
  if (name !== "pyodide.asm.js") throw Error("Unexpected script");
  (0, eval)(new TextDecoder().decode(decode(files[name])));
};
globalThis.fetch = async url => {
  const name = new URL(String(url)).pathname.split("/").pop();
  if (!Object.hasOwn(files, name)) throw Error("Unknown asset");
  const type = name.endsWith(".wasm") ? "application/wasm" : "application/octet-stream";
  return new Response(decode(files[name]), {headers: {"Content-Type": type}});
};
const {loadPyodide} = await import("data:text/javascript;base64," + files["pyodide.mjs"]);
const py = await loadPyodide({indexURL: "https://local.invalid/", stdout: log, stderr: log, jsglobals: {}});
await py.loadPackage("numpy", {messageCallback: () => {}, errorCallback: log});
py.FS.mkdirTree("/task/inputs");
py.FS.chdir("/task");
for (const [name, value] of Object.entries(input.files)) {
  py.FS.writeFile(name, decode(value));
}
py.globals.set("_program", input.program);
const response = py.runPython(`
import json, traceback, numpy as np
from pathlib import Path
def triangles(path):
    data = Path(path).read_bytes()
    if len(data) >= 84 and 84 + 50*int.from_bytes(data[80:84], "little") == len(data):
        dtype = np.dtype([("normal", "<f4", (3,)), ("xyz", "<f4", (9,)), ("attribute", "<u2")])
        return np.frombuffer(data[84:], dtype=dtype)["xyz"].reshape(-1, 3, 3).astype(float)
    vertices = [fields[1:4] for line in data.splitlines()
                if (fields := line.split()) and fields[0].lower() == b"vertex"]
    return np.array(vertices, dtype=float).reshape(-1, 3, 3)
reference = triangles("reference.stl")
parts = {p.stem: triangles(p) for p in sorted(Path("inputs").glob("*.stl"))}
task = json.loads(Path("task.json").read_text())
answer = None
try:
    exec(compile(_program, "agent.py", "exec"), globals())
    serialized = json.dumps(answer, allow_nan=False)
except BaseException:
    traceback.print_exc()
    serialized = "null"
serialized
`);
const result = JSON.stringify({output:output.join("\n").slice(-5000), answer:JSON.parse(response)});
const bytes = new TextEncoder().encode(result);
let offset = 0;
while (offset < bytes.length) offset += write(bytes.subarray(offset));
