export type Task = { name: string; count: number; extras: boolean };
export type Dataset = { id: string; name: string; ready: boolean; cases: Task[] };
export type Agent = {
  id: string;
  name: string;
  model: string;
  cloud: boolean;
  mode: string;
  status: string;
};
export type Config = {
  title?: string;
  dataset_title?: string;
  dataset: string;
  agents: string[];
  seconds: number;
  rounds: number;
  compact?: boolean;
  refine_qwen?: boolean;
  choices: number;
  repeats: number;
  metric: string;
  tolerance: number;
  prompt: string;
  online: boolean;
  case: number | null;
  limit?: number | null;
};
export type Job = {
  title?: string;
  id: string;
  dataset: string;
  state: string;
  agents: string[];
  legacy: boolean;
  created: number;
  active: string;
  trial?: string;
  repeats: number;
};
export type Score = {
  status: string;
  geometry?: boolean;
  full_success?: boolean;
  plan?: string;
  used?: number;
  inputs: number;
  extras_exact?: boolean;
  extra_count?: number;
  solver_seconds?: number;
  triangle_recall?: number;
  triangle_precision?: number;
  usage?: { input: number; output: number; cached?: number };
  agent_rounds?: number;
  actions?: number;
  action_errors?: number;
  geometry_checks?: number;
  geometry_rejections?: number;
  best_turn?: number;
  refine_stop?: string;
  vertex_rms_relative?: number;
  clear_steps?: number;
};
export type Result = Job & {
  cases: Task[];
  done: number;
  total: number;
  solutions: Record<string, Record<string, Score>>;
  issues: Record<string, { reason: string; retry_at?: number }>;
  report: boolean;
  resume_blocked?: boolean;
  turn?: string;
  repair_parts?: string[];
  config?: Config;
};
export type Answer = {
  poses: Record<string, { matrix: number[][] }>;
  extras: string[];
  order?: string[];
};
export type Draft = { poses: Answer["poses"]; reason: string };
export type Scene = Task & {
  parts: Record<string, string>;
  answers: Record<string, Answer>;
  drafts?: Record<string, Draft>;
};
export const running = (x: string) => ["running", "queued", "stopping"].includes(x);
export const states: Record<string, string> = {
  running: "Выполняется",
  queued: "В очереди",
  done: "Завершён",
  failed: "Ошибка запуска",
  interrupted: "Прерван провайдером",
  stopped: "Остановлен",
  stopping: "Останавливается",
};
export const paths: Record<string, string> = {
  sampled_clear: "Пройдено по точкам",
  missing: "Нет траектории",
  invalid_start: "Старт внутри сборки",
  invalid_path: "Путь вне допустимых границ",
  path_collision: "Коллизия в движении",
  final_collision: "Коллизия в сборке",
  geometry_failed: "Пропущено",
  open_mesh: "Открытая сетка",
  judge_timeout: "Тайм-аут проверки",
};
export const scoreStatus: Record<string, string> = {
  no_submission: "Не отправлено",
  input_limit: "Лимит контекста",
  timeout: "Время истекло",
  invalid: "Неверный формат",
  unresolved: "Нет решения",
  input_error: "Ошибка входа",
  solver_error: "Ошибка решателя",
  judge_error: "Ошибка проверки",
  judge_timeout: "Тайм-аут проверки",
};
export const label = (s: string) =>
  s
    .replace(/^pilot0?(\d+)$/i, "Pilot $1")
    .replace(/^demo0?(\d+)$/i, "Demo $1")
    .replace("archive100", "Archive 100");
export const taskName = (s: string) =>
  s
    .replace(/^(extras|plain|original)\//, "")
    .replace("part_processing", "Part Processing")
    .replace("asap/", "ASAP/")
    .replace("fusion360/", "Fusion 360/")
    .replace(/\//g, " / ")
    .replace(/^plain$/, "Базовая сборка")
    .replace(/^extras$/, "С лишней деталью");
export const time = (n?: number) =>
  n == null ? "—" : n.toLocaleString("ru-RU", { maximumFractionDigits: 2 }) + " с";
export const pct = (n?: number) =>
  n == null ? "—" : (100 * n).toLocaleString("ru-RU", { maximumFractionDigits: 2 }) + " %";
export const keyFor = (i: number, r: number) =>
  "case_" + String(i + 1).padStart(4, "0") + "_r" + String(r).padStart(3, "0");
export const defaultCfg: Config = {
  dataset: "demo",
  agents: ["python", "qwen"],
  seconds: 180,
  rounds: 3,
  compact: true,
  refine_qwen: true,
  choices: 2,
  tolerance: 0,
  metric: "triangles",
  prompt: "",
  case: null,
  online: false,
  repeats: 1,
};
export async function api<T>(url: string, body?: object): Promise<T> {
  const post =
    body === undefined
      ? {}
      : body instanceof FormData
        ? { method: "POST", headers: { "X-AIRI": "arena" }, body }
        : {
            method: "POST",
            headers: { "X-AIRI": "arena", "Content-Type": "application/json" },
            body: JSON.stringify(body),
          };
  const r = await fetch("/api/" + url, post as RequestInit);
  const data = await r.json().catch(() => ({}));
  if (!r.ok)
    throw Error(
      typeof data.detail === "string"
        ? data.detail
        : data.detail?.[0]?.msg || "Ошибка сервера " + r.status,
    );
  return data;
}
