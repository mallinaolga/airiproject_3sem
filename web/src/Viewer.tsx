import { useEffect, useRef, useState } from "react";
import * as T from "three";
import { OrbitControls } from "three/examples/jsm/controls/OrbitControls.js";
import { STLLoader } from "three/examples/jsm/loaders/STLLoader.js";
import { Expand, Minimize2, Minus, Plus, Scan, LoaderCircle, Box } from "lucide-react";
import type { Step } from "./MotionViewer";
import type { Answer, Scene } from "./api";

type Meshes = Record<string, T.BufferGeometry>;
export type View = "result" | "input" | "reference";
export type CameraState = { position: number[]; target: number[]; zoom: number };
export type Sync = {
  enabled: boolean;
  listeners: Map<number, (s: CameraState) => void>;
  last?: CameraState;
};
export type Geometry = { meshes?: Meshes; error?: string; url: string };

export function useSTL(url: string, data?: Scene) {
  const [state, set] = useState<Geometry>({ url: "" });
  const ids = data ? Object.keys(data.parts).join(",") : "";
  useEffect(() => {
    if (!url || !ids) return;
    const stop = new AbortController(),
      loader = new STLLoader(),
      meshes: Meshes = {};
    set({ url });
    async function load() {
      const remaining = ["reference", ...ids.split(",")];
      async function worker() {
        while (remaining.length && !stop.signal.aborted) {
          const key = remaining.shift()!;
          const response = await fetch("/api/mesh/" + url + "/" + key, { signal: stop.signal });
          if (!response.ok) throw Error("Файл STL недоступен");
          const buffer = await response.arrayBuffer();
          if (stop.signal.aborted) return;
          const g = loader.parse(buffer);
          g.computeVertexNormals();
          g.computeBoundingBox();
          meshes[key] = g;
        }
      }
      await Promise.all(Array.from({ length: 5 }, worker));
      if (!stop.signal.aborted) set({ url, meshes });
    }
    load().catch((e) => {
      if (!stop.signal.aborted) set({ url, error: e.message });
    });
    return () => {
      stop.abort();
      Object.values(meshes).forEach((g) => g.dispose());
    };
  }, [url, ids]);
  return state.url === url ? state : { url };
}

export const palette = [
  "#7761ec",
  "#2eb9b0",
  "#ff9953",
  "#4883e5",
  "#d56cae",
  "#96ae4b",
  "#f2bf57",
  "#70badd",
  "#9c76c9",
  "#62c791",
];
export function color(id: string) {
  return palette[Number(id.slice(1)) % palette.length];
}

function drawPath(
  group: T.Group,
  step: Step,
  route: T.CurvePath<T.Vector3>,
  size: number,
  materials: T.Material[],
  geometries: T.BufferGeometry[],
) {
  const last = route.curves.at(-1);
  if (!last) return;
  const ink = new T.MeshBasicMaterial({
    color: step.status === "unchecked" ? 0xb45309 : 0xe32c41,
    depthTest: false,
    depthWrite: false,
  });
  materials.push(ink);
  const anchor = new T.Vector3().fromArray(step.to);
  const up = new T.Vector3(0, 1, 0);
  const head = Math.min(last.getLength() * 0.45, size * 0.055);
  const radius = Math.max(head * 0.09, size * 0.0015);
  const shaft = new T.CylinderGeometry(radius, radius, 1, 10);
  const cone = new T.ConeGeometry(Math.max(head * 0.38, radius), 1, 20);
  geometries.push(shaft, cone);
  const put = (geometry: T.BufferGeometry, start: T.Vector3, end: T.Vector3) => {
    const axis = end.clone().sub(start);
    const mesh = new T.Mesh(geometry, ink);
    mesh.scale.y = axis.length();
    mesh.position.copy(start).lerp(end, 0.5).add(anchor);
    mesh.quaternion.setFromUnitVectors(up, axis.normalize());
    mesh.renderOrder = 10;
    group.add(mesh);
  };
  for (const segment of route.curves) {
    const start = segment.getPoint(0);
    const end = segment.getPoint(1);
    if (segment === last) {
      const base = segment.getPoint(1 - head / segment.getLength());
      put(shaft, start, base);
      put(cone, base, end);
    } else {
      put(shaft, start, end);
    }
  }
}

function build(
  state: Meshes,
  answer: Props["answer"],
  mode: View,
  overlay: boolean,
  spares: boolean,
  isolated: string,
  step?: Step,
  order?: string[],
) {
  const center = new T.Vector3(),
    size = new T.Vector3();
  const bounds = state[isolated || "reference"].boundingBox!.clone();
  const group = new T.Group(),
    parts: Record<string, T.Group> = {};
  const renderables: T.Material[] = [],
    lines: T.BufferGeometry[] = [];
  const base = bounds.getSize(size).length() || 1;
  let cursor = bounds.max.x + base * 0.16;
  const route = new T.CurvePath<T.Vector3>();
  let finalPosition: T.Vector3 | undefined;
  if (step) {
    bounds.makeEmpty();
    const points = (step.offsets?.length ? step.offsets : [step.offset, [0, 0, 0]]).map((offset) =>
      new T.Vector3().fromArray(offset),
    );
    for (let i = 1; i < points.length; i++) {
      if (!points[i - 1].equals(points[i])) route.add(new T.LineCurve3(points[i - 1], points[i]));
    }
  }
  const add = (id: string, matrix: T.Matrix4, ghost = false) => {
    const geometry = state[id];
    const mat = new T.MeshStandardMaterial({
      color:
        step && id === step.part
          ? "#ff9634"
          : id === "reference"
            ? ghost
              ? "#5557ba"
              : "#7b8fa6"
            : color(id),
      side: T.DoubleSide,
      roughness: 0.55,
      metalness: 0.15,
      transparent: ghost,
      opacity: ghost ? 0.22 : 1,
      depthWrite: !ghost,
      polygonOffset: true,
      polygonOffsetFactor: 1,
      polygonOffsetUnits: 1,
    });
    renderables.push(mat);
    const part = new T.Group();
    part.add(new T.Mesh(geometry, mat));
    if (geometry.attributes.position.count < 160000) {
      const edges = new T.EdgesGeometry(geometry, 32);
      lines.push(edges);
      const edgeMat = new T.LineBasicMaterial({
        color: ghost ? "#5c4fea" : "#202445",
        transparent: true,
        opacity: ghost ? 0.38 : 0.23,
      });
      renderables.push(edgeMat);
      part.add(new T.LineSegments(edges, edgeMat));
    }
    part.applyMatrix4(matrix);
    parts[id] = part;
    group.add(part);
    if (step || mode === "input" || spares)
      bounds.union(geometry.boundingBox!.clone().applyMatrix4(matrix));
  };
  if (mode === "reference" || (overlay && mode === "result"))
    add("reference", new T.Matrix4(), mode === "result");
  for (const id of Object.keys(state).sort()) {
    if (id === "reference" || (isolated && id !== isolated)) continue;
    if (mode === "input") add(id, new T.Matrix4());
    if (mode !== "result" || !answer) continue;
    const pose = answer.poses[id];
    if (pose) {
      const matrix = new T.Matrix4().fromArray(pose.matrix.flat()).transpose();
      if (step && order) {
        if (order.indexOf(id) > order.indexOf(step.part) || !order.includes(id)) continue;
      }
      add(id, matrix);
      if (step && id === step.part && route.curves.length) {
        const part = parts[id];
        finalPosition = part.position.clone();
        part.position.add(route.getPoint(0));
        const finalBounds = state[id].boundingBox!.clone().applyMatrix4(matrix);
        for (const segment of route.curves) {
          bounds.union(finalBounds.clone().translate(segment.getPoint(0)));
          bounds.union(finalBounds.clone().translate(segment.getPoint(1)));
        }
      }
    } else if (spares && answer.extras?.includes(id)) {
      const box = state[id].boundingBox!,
        c = box.getCenter(new T.Vector3()),
        r = state.reference.boundingBox!.getCenter(new T.Vector3());
      add(id, new T.Matrix4().makeTranslation(cursor - box.min.x, r.y - c.y, r.z - c.z));
      cursor += box.max.x - box.min.x + base * 0.08;
    }
  }
  if (step) {
    const anchor = new T.Vector3().fromArray(step.to);
    for (const segment of route.curves) {
      bounds.expandByPoint(segment.getPoint(0).add(anchor));
      bounds.expandByPoint(segment.getPoint(1).add(anchor));
    }
    drawPath(group, step, route, base, renderables, lines);
  }
  bounds.getCenter(center);
  const scale = 2.65 / (bounds.getSize(size).length() || 1);
  group.scale.setScalar(scale);
  group.position.copy(center).multiplyScalar(-scale);
  return {
    group,
    parts,
    route,
    finalPosition,
    extents: size.multiplyScalar(scale),
    dispose: () => [...renderables, ...lines].forEach((m) => m.dispose()),
  };
}

export type Cut = { axis: "x" | "y" | "z"; depth: number; reverse: boolean };

type Props = {
  step?: Step;
  order?: string[];
  playback?: number;
  cut: Cut | null;
  geometry: Geometry;
  answer?: Pick<Answer, "poses"> & { extras?: string[] };
  isolated: string;
  wire: boolean;
  toggleWire: () => void;
  mode: View;
  sync: Sync;
  index: number;
  overlay: boolean;
  spares: boolean;
  hidden: string[];
  selected: string;
  pick: (id: string) => void;
};
export function Viewer({
  step,
  order,
  playback,
  geometry,
  isolated,
  cut,
  wire,
  toggleWire,
  answer,
  mode,
  sync,
  index,
  overlay,
  spares,
  hidden,
  selected,
  pick,
}: Props) {
  const ref = useRef<HTMLDivElement>(null),
    axis = useRef<SVGSVGElement>(null);
  const [full, setFull] = useState(false),
    [error, setError] = useState("");
  const update = useRef<(h: string[], s: string, w: boolean, cut: Cut | null) => void>(() => {}),
    act = useRef<(a: number) => void>(() => {}),
    play = useRef<() => void>(() => {});
  const latest = useRef(pick);
  latest.current = pick;
  useEffect(() => {
    const host = ref.current,
      meshes = geometry.meshes;
    if (!host || !meshes || (mode === "result" && !answer)) return;
    let renderer: T.WebGLRenderer;
    try {
      renderer = new T.WebGLRenderer({ antialias: true, alpha: true, preserveDrawingBuffer: false });
    } catch {
      setError("Для 3D включите WebGL в браузере");
      return;
    }
    const camera = new T.OrthographicCamera(-2, 2, 2, -2, 0.01, 100);
    camera.up.set(0, 0, 1);
    renderer.setPixelRatio(Math.min(window.devicePixelRatio, 2));
    const canvas = renderer.domElement;
    host.append(canvas);
    const scene = new T.Scene();
    const model = build(meshes, answer, mode, overlay, spares, isolated, step, order);
    scene.add(model.group, new T.HemisphereLight(0xfffcfa, 0xb8c3f4, 1.8));
    for (const [x, y, z, intensity] of [
      [4, -5, 7, 2.1],
      [-4, 3, 2, 1.4],
      [2, 4, 0, 1],
    ]) {
      const light = new T.DirectionalLight(0xffffff, intensity);
      light.position.set(x, y, z);
      scene.add(light);
    }
    const controls = new OrbitControls(camera, canvas);
    controls.minZoom = 0.08;
    controls.maxZoom = 80;
    controls.screenSpacePanning = true;
    const movingPart = step ? model.parts[step.part] : undefined;
    let applying = false,
      frame = 0,
      startedAt: number | undefined;
    function reset() {
      camera.position.set(4.7, -6.8, 4.1);
      controls.target.set(0, 0, 0);
      camera.zoom = 1;
      controls.update();
      camera.updateProjectionMatrix();
    }
    function draw(now: number) {
      frame = 0;
      if (startedAt !== undefined && movingPart && model.finalPosition) {
        const progress = T.MathUtils.clamp((now - startedAt) / 1600, 0, 1);
        movingPart.position.copy(model.finalPosition).add(model.route.getPoint(progress));
        if (progress < 1) schedule();
        else startedAt = undefined;
      }
      renderer.render(scene, camera);
      const inv = camera.quaternion.clone().invert();
      [new T.Vector3(1, 0, 0), new T.Vector3(0, 1, 0), new T.Vector3(0, 0, 1)].forEach((v, i) => {
        const g = axis.current?.children[i];
        if (!g) return;
        v.applyQuaternion(inv);
        g.children[0].setAttribute("x2", String(v.x * 18));
        g.children[0].setAttribute("y2", String(-v.y * 18));
        g.children[1].setAttribute("x", String(v.x * 25));
        g.children[1].setAttribute("y", String(-v.y * 25 + 3));
      });
    }
    const schedule = () => {
      if (!frame) frame = requestAnimationFrame(draw);
    };
    play.current = () => {
      if (!movingPart || !model.finalPosition) return;
      startedAt = performance.now();
      schedule();
    };
    function changed() {
      schedule();
      if (applying || !sync.enabled) return;
      const snapshot = {
        position: camera.position.toArray(),
        target: controls.target.toArray(),
        zoom: camera.zoom,
      };
      sync.last = snapshot;
      sync.listeners.forEach((f, i) => {
        if (index !== i) f(snapshot);
      });
    }
    function receive(s: CameraState) {
      applying = true;
      camera.position.fromArray(s.position);
      controls.target.fromArray(s.target);
      camera.zoom = s.zoom;
      camera.updateProjectionMatrix();
      controls.update();
      schedule();
      applying = false;
    }
    reset();
    if (sync.enabled && sync.last) receive(sync.last);
    sync.listeners.set(index, receive);
    controls.addEventListener("change", changed);
    const resize = new ResizeObserver(() => {
      const { clientWidth: w, clientHeight: h } = host!;
      if (!w || !h) return;
      const hh = 1.42 * Math.max(1, h / w);
      camera.left = (-hh * w) / h;
      camera.right = (hh * w) / h;
      camera.top = hh;
      camera.bottom = -hh;
      camera.updateProjectionMatrix();
      renderer.setSize(w, h);
      schedule();
    });
    resize.observe(host);
    act.current = (a) => {
      if (!a) reset();
      else camera.zoom = T.MathUtils.clamp(camera.zoom * a, 0.08, 80);
      camera.updateProjectionMatrix();
      changed();
    };
    update.current = (h, s, w, slice) => {
      if (slice) {
        const { axis, depth, reverse } = slice;
        const normal = new T.Vector3();
        normal[axis] = reverse ? 1 : -1;
        const c = (depth / 100 - 0.5) * model.extents[axis];
        renderer.clippingPlanes = [new T.Plane(normal, reverse ? -c : c)];
      } else renderer.clippingPlanes = [];
      for (const [id, obj] of Object.entries(model.parts)) {
        obj.visible = !h.includes(id);
        const mat = (obj.children[0] as T.Mesh).material as T.MeshStandardMaterial;
        if (mat.wireframe !== w) {
          mat.wireframe = w;
          mat.needsUpdate = true;
        }
        if (obj.children[1]) obj.children[1].visible = !w;
        mat.emissive.set(id === s ? "#755109" : "#000000");
      }
      schedule();
    };
    update.current(hidden, selected, wire, cut);
    const raycaster = new T.Raycaster();
    let start = [0, 0];
    canvas.onpointerdown = (e) => {
      start = [e.clientX, e.clientY];
    };
    canvas.onpointerup = (e) => {
      if (Math.hypot(start[0] - e.clientX, start[1] - e.clientY) > 4) return;
      const b = canvas.getBoundingClientRect();
      raycaster.setFromCamera(
        new T.Vector2(
          ((e.clientX - b.left) / b.width) * 2 - 1,
          (-(e.clientY - b.top) / b.height) * 2 + 1,
        ),
        camera,
      );
      const parts = Object.entries(model.parts).filter(([id, o]) => id !== "reference" && o.visible);
      const hit = raycaster
        .intersectObjects(
          parts.map(([, o]) => o.children[0]),
          false,
        )
        .find((hit) => renderer.clippingPlanes.every((plane) => plane.distanceToPoint(hit.point) >= 0));
      latest.current(parts.find(([, obj]) => obj === hit?.object.parent)?.[0] || "");
    };
    return () => {
      resize.disconnect();
      controls.dispose();
      sync.listeners.delete(index);
      cancelAnimationFrame(frame);
      model.dispose();
      renderer.dispose();
      renderer.forceContextLoss();
      canvas.remove();
      update.current = () => {};
      act.current = () => {};
      play.current = () => {};
    };
  }, [geometry.meshes, answer, mode, overlay, spares, sync, index, isolated, step, order]);
  useEffect(() => {
    if (playback) play.current();
  }, [playback]);
  useEffect(() => update.current(hidden, selected, wire, cut), [hidden, selected, wire, cut]);
  useEffect(() => {
    if (!full) return;
    const escape = (e: KeyboardEvent) => {
      if (e.key === "Escape") setFull(false);
    };
    window.addEventListener("keydown", escape);
    return () => window.removeEventListener("keydown", escape);
  }, [full]);
  const empty = mode === "result" && !answer;
  return (
    <div className={"viewport" + (full ? " fullscreen" : "")}>
      <div ref={ref} className="canvas" />
      {error || geometry.error || empty || !geometry.meshes ? (
        <div className="center">
          {error || geometry.error || (empty ? "Нет расстановки" : <LoaderCircle className="spin" />)}
        </div>
      ) : (
        <>
          <svg ref={axis} className="axis" viewBox="-32 -32 64 64">
            {["X", "Y", "Z"].map((l, i) => (
              <g key={l} color={["#d66964", "#16a37f", "#547bea"][i]}>
                <line stroke="currentColor" strokeWidth="1.8" />
                <text fill="currentColor" fontWeight="bold" fontSize="10" textAnchor="middle">
                  {l}
                </text>
              </g>
            ))}
          </svg>
          {full && (
            <button
              className={"wireFull " + (wire ? "lit" : "")}
              aria-pressed={wire}
              onClick={toggleWire}
            >
              <Box /> Каркас
            </button>
          )}
          <div className="zoom">
            {[
              [Plus, 1.25, "Приблизить"],
              [Minus, 0.8, "Отдалить"],
              [Scan, 0, "Сбросить вид"],
            ].map(([Icon, value, name]: any) => (
              <button key={name} title={name} onClick={() => act.current(value)}>
                <Icon size={16} />
              </button>
            ))}
          </div>
          <button
            className="expand"
            title={full ? "Свернуть" : "На весь экран"}
            onClick={() => setFull(!full)}
          >
            {full ? <Minimize2 size={17} /> : <Expand size={16} />}
          </button>
        </>
      )}
    </div>
  );
}
