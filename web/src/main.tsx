import { useEffect, useRef, useState } from "react";
import { createRoot } from "react-dom/client";
import {
  ArrowRight,
  ArrowLeft,
  ChevronDown,
  CircleHelp,
  Cpu,
  Database,
  FileUp,
  History,
  LoaderCircle,
  PanelsTopLeft,
  Pencil,
  Plus,
  Upload,
  X,
} from "lucide-react";
import Arena, { AgentIcon } from "./Arena";
import { api, defaultCfg, label, running, states, taskName } from "./api";
import type { Agent, Config, Dataset, Job, Result } from "./api";
import "@fontsource-variable/manrope/index.css";
import "@fontsource/ibm-plex-mono/latin-500.css";
import "./style.css";

const pages = ["Арена", "Эксперименты", "Датасеты", "Агенты"];
const icons = [PanelsTopLeft, History, Database, Cpu];
const statuses: Record<string, string> = {
  ready: "Готов",
  chatgpt: "Вход через ChatGPT",
  codex_login: "Войдите через ChatGPT в Codex",
  codex_unavailable: "Не удалось проверить Codex",
  external: "Через OpenCode",
  configured: "Ключ настроен",
  unconfigured: "Ключ не настроен",
  listening: "Порт LM Studio открыт",
  autostart: "Автозапуск LM Studio",
  missing: "Не установлен",
};
function unavailable(a: Agent) {
  return ["missing", "unconfigured", "codex_login", "codex_unavailable"].includes(a.status);
}
function source(a: Agent) {
  if (a.model.startsWith("codex/")) return "Codex · ChatGPT";
  if (!a.cloud) return "Локально";
  if (a.model.startsWith("cloudflare/")) return "Cloudflare";
  if (a.model.startsWith("groq/")) return "Groq";
  return "OpenCode";
}
function datasetName(j: Job, datasets: Dataset[]) {
  return j.legacy ? label(j.dataset) : datasets.find((d) => d.id === j.dataset)?.name || j.dataset;
}
type RenameTarget = { kind: "datasets" | "experiments"; id: string; value: string };
function name(j: Job, datasets: Dataset[]) {
  if (j.title) return j.title;
  return datasetName(j, datasets) + (j.legacy ? "" : " · " + j.id.slice(0, 6));
}
function App() {
  const [page, go] = useState(0),
    [catalog, setCatalog] = useState<Agent[]>([]),
    [prompt, setPrompt] = useState("");
  const [datasets, setDatasets] = useState<Dataset[]>([]),
    [list, setList] = useState<Job[]>([]);
  const [epoch, bump] = useState(0);
  const [motion, setMotion] = useState(false);
  const initialLink = useRef<URLSearchParams | null>(new URLSearchParams(location.search));
  const [current, setCurrent] = useState(""),
    [job, show] = useState<Result>(),
    [idx, choose] = useState(0);
  const [preview, setPreview] = useState(""),
    [dialog, modal] = useState(""),
    [cfg, set] = useState<Config>(defaultCfg);
  const [editing, setEditing] = useState<RenameTarget>();
  const [busy, wait] = useState(false),
    [error, fail] = useState(""),
    [ready, started] = useState(false);
  const dataset = datasets.find((x) => x.id === cfg.dataset),
    sample = datasets.find((x) => x.id === preview);
  const count = cfg.case == null ? (cfg.limit ?? dataset?.cases.length ?? 0) : 1;
  const cloud = catalog.some((a) => a.cloud && cfg.agents.includes(a.id));
  function navigate(i: number) {
    go(i);
    window.scrollTo(0, 0);
  }
  function view(id: string) {
    setMotion(false);
    choose(0);
    setPreview("");
    if (current !== id) show(undefined);
    setCurrent(id);
    navigate(0);
  }
  function viewData(id: string) {
    setMotion(false);
    choose(0);
    show(undefined);
    setCurrent("");
    setPreview(id);
    navigate(0);
  }
  function newRun(id = "demo", one: number | null = null, base?: Config) {
    set({
      ...defaultCfg,
      dataset: id,
      case: one,
      ...base,
      agents: (base?.agents ?? defaultCfg.agents).filter((id) => id !== "coding"),
      compact: base ? !!base.compact : true,
      online: false,
    });
    modal("run");
    fail("");
  }
  function patch(obj: Partial<Config>) {
    set((c) => ({ ...c, ...obj }));
  }
  async function refresh() {
    const [agents, data, history] = await Promise.all([
      api<{ agents: Agent[]; prompt: string }>("agents"),
      api<Dataset[]>("datasets"),
      api<Job[]>("experiments"),
    ]);
    setCatalog(agents.agents.filter((agent) => agent.id !== "coding"));
    setPrompt(agents.prompt);
    setDatasets(data);
    setList(history);
    return history;
  }
  useEffect(() => {
    refresh()
      .then((h) => {
        started(true);
        const selected = new URLSearchParams(location.search).get("run");
        const job =
          h.find((j) => j.id === selected) ??
          h.find((j) => !j.legacy && running(j.state)) ??
          h.find((j) => !j.legacy) ??
          h.find((j) => j.id === "old-pilot03") ??
          h[0];
        if (job) setCurrent(job.id);
        else setPreview("demo");
      })
      .catch((e) => fail(e.message));
  }, []);
  useEffect(() => {
    if (!current) return;
    let alive = true,
      timer = 0;
    const poll = async () => {
      try {
        const j = await api<Result>("experiments/" + current);
        if (!alive) return;
        const link = initialLink.current;
        if (link?.get("run") === current) {
          const number = Number(link.get("case"));
          if (Number.isInteger(number) && number >= 1 && number <= j.cases.length) choose(number - 1);
          setMotion(link.get("motion") === "1");
        }
        initialLink.current = null;
        show(j);
        setList((old) =>
          old.map((x) => (x.id === current ? { ...x, state: j.state, active: j.active } : x)),
        );
        if (running(j.state)) timer = window.setTimeout(poll, 1200);
      } catch (e) {
        if (alive) fail(String(e));
      }
    };
    poll();
    return () => {
      alive = false;
      clearTimeout(timer);
    };
  }, [current, epoch]);
  useEffect(() => {
    if (page !== 1) return;
    const update = () =>
      api<Job[]>("experiments")
        .then(setList)
        .catch((e) => fail(e.message));
    update();
    const t = setInterval(update, 3500);
    return () => clearInterval(t);
  }, [page]);
  useEffect(() => {
    function esc(e: KeyboardEvent) {
      if (e.key === "Escape" && !busy) modal("");
    }
    window.addEventListener("keydown", esc);
    return () => window.removeEventListener("keydown", esc);
  }, [busy]);
  async function send(call: () => Promise<void>) {
    wait(true);
    fail("");
    try {
      await call();
    } catch (e) {
      fail(e instanceof Error ? e.message : String(e));
    } finally {
      wait(false);
    }
  }
  function editTitle(target: RenameTarget) {
    fail("");
    setEditing(target);
    modal("rename");
  }
  async function saveName() {
    if (!editing) return;
    const { id, kind, value } = editing;
    const title = value.trim();
    if (!title) throw Error("Введите название");
    await api(kind + "/" + encodeURIComponent(id) + "/rename", { title });
    if (kind === "datasets") {
      setDatasets((old) => old.map((d) => (d.id === id ? { ...d, name: title } : d)));
    } else {
      setList((old) => old.map((j) => (j.id === id ? { ...j, title } : j)));
      show((old) => (old?.id === id ? { ...old, title } : old));
    }
    modal("");
  }
  function editRun(j: Job) {
    editTitle({ kind: "experiments", id: j.id, value: j.title || datasetName(j, datasets) });
  }
  async function start() {
    const result = await api<{ id: string }>("experiments", cfg);
    modal("");
    await refresh();
    view(result.id);
  }
  async function change(action: string) {
    await api("experiments/" + current + "/" + action, {});
    bump((v) => v + 1);
  }
  async function upload(f: FormData) {
    const task = await api<{ id: string }>("tasks", f);
    modal("");
    await refresh();
    viewData(task.id);
  }
  function repeat() {
    if (!job) return;
    newRun(
      job.legacy ? (job.dataset.startsWith("pilot") ? "pilot4" : "demo") : job.dataset,
      null,
      job.config,
    );
  }
  const warning = error && (
    <div className="notice warn">
      {error}
      <button type="button" className="flat" onClick={() => fail("")}>
        <X />
      </button>
    </div>
  );
  const plus = (
    <button className="primary" onClick={() => newRun(preview || "demo", preview ? idx : null)}>
      <Plus />
      Новый запуск
    </button>
  );
  return (
    <>
      <header>
        <div className="shell top">
          <button className="brand" onClick={() => navigate(0)}>
            <svg width="37" height="38" viewBox="0 0 40 40">
              <path fill="#6146ea" d="M20 1 38 11 20 21 2 11Z" />
              <path fill="#3e2cc0" d="M2 14 18.5 23.2V39L2 29Z" />
              <path fill="#8776ff" d="M38 14 21.5 23.2V39L38 29Z" />
              <path fill="white" d="m20 7 7 4-7 4-7-4z" />
            </svg>
            <span>
              AIRI <b>Arena</b>
            </span>
          </button>
          <nav>
            {pages.map((p, i) => {
              const Icon = icons[i];
              return (
                <button key={p} className={page === i ? "active" : ""} onClick={() => navigate(i)}>
                  <Icon />
                  {p}
                </button>
              );
            })}
          </nav>
          <div className="row top-end">
            <span className="server">
              <i className={ready ? "alive" : ""} />
              Локальный сервер
            </span>
            <button className="flat" title="Справка" onClick={() => modal("help")}>
              <CircleHelp size={20} />
            </button>
          </div>
        </div>
      </header>
      <main className="shell">
        {!dialog && warning}
        <div className="title">
          <h1>{page === 0 ? (preview ? "Просмотр задания" : "Сравнение сборок") : pages[page]}</h1>
          <div className="row">
            {page === 0 && list.length > 0 && (
              <div className="select runselect">
                <History />
                <select
                  aria-label="Эксперимент"
                  title={job ? name(job, datasets) : undefined}
                  value={current}
                  onChange={(e) => view(e.target.value)}
                >
                  {preview && <option value="">Выбрать запуск</option>}
                  {list.map((j) => (
                    <option key={j.id} value={j.id}>
                      {name(j, datasets)}
                    </option>
                  ))}
                </select>
                <ChevronDown />
              </div>
            )}
            {page === 0 && job && (
              <button
                className="square"
                title="Переименовать запуск"
                aria-label="Переименовать запуск"
                onClick={() => editRun(job)}
              >
                <Pencil />
              </button>
            )}
            {page === 2 && (
              <button onClick={() => modal("upload")}>
                <Upload />
                Загрузить STL
              </button>
            )}
            {plus}
          </div>
        </div>
        {page === 0 &&
          (job || sample ? (
            <Arena
              key={(current || preview) + ":" + idx}
              catalog={catalog}
              idx={idx}
              selectCase={choose}
              motionRequested={motion}
              setMotion={setMotion}
              job={job}
              dataset={preview}
              samples={sample?.cases}
              count={job?.cases.length || sample?.cases.length || 1}
              change={(action) => send(() => change(action))}
              rerun={repeat}
            />
          ) : (
            <div className="empty">{!error && <LoaderCircle className="spin" />}</div>
          ))}
        {page === 1 && (
          <div className="listing">
            {list.length === 0 && <p>Запусков пока нет. Создайте первый эксперимент.</p>}
            {list.map((j) => (
              <div className="historyRow" key={j.id}>
                <button className="entry" onClick={() => view(j.id)}>
                  <History />
                  <strong>
                    {name(j, datasets)}
                    {j.title && (
                      <small>
                        {datasetName(j, datasets)} · {j.id.slice(0, 6)}
                      </small>
                    )}
                  </strong>
                  <span>
                    {j.agents.map((id) => catalog.find((a) => a.id === id)?.name || id).join(" / ")}
                  </span>
                  <small>{new Date(j.created * 1000).toLocaleString("ru-RU")}</small>
                  <span className={"badge " + (j.state === "done" ? "good" : "")}>
                    {states[j.state]}
                  </span>
                  <ArrowRight />
                </button>
                <button
                  className="flat editTitle"
                  title="Переименовать запуск"
                  aria-label={"Переименовать запуск " + name(j, datasets)}
                  onClick={() => editRun(j)}
                >
                  <Pencil />
                </button>
              </div>
            ))}
          </div>
        )}
        {page === 2 && (
          <div className="catalog">
            {datasets.map((d) => (
              <section key={d.id}>
                <div className="row datasetTitle">
                  <Database />
                  <button
                    className="flat editTitle"
                    title="Переименовать датасет"
                    aria-label={"Переименовать датасет " + d.name}
                    onClick={() => editTitle({ kind: "datasets", id: d.id, value: d.name })}
                  >
                    <Pencil /> Переименовать
                  </button>
                </div>
                <h2>{d.name}</h2>
                <p>
                  Всего заданий {d.cases.length} · {d.cases.filter((c) => c.extras).length} с лишними
                  деталями
                </p>
                {!d.ready && <p>Импортируйте архив по data/README.md</p>}
                <div className="row">
                  <button disabled={!d.ready} onClick={() => viewData(d.id)}>
                    Открыть в 3D
                  </button>
                  <button disabled={!d.ready} className="flat" onClick={() => newRun(d.id)}>
                    Запуск
                    <ArrowRight />
                  </button>
                </div>
              </section>
            ))}
          </div>
        )}
        {page === 3 && (
          <>
            <p>
              Облачные модели доступны через Codex, Cloudflare, Groq и OpenCode. При открытии страницы
              запросы к моделям не отправляются.
            </p>
            <div className="catalog">
              {catalog.map((a) => (
                <section key={a.id}>
                  <AgentIcon id={a.id} />
                  <h2>{a.name}</h2>
                  <code>{a.model || "assembly.stl_assembly"}</code>
                  <p>
                    {a.mode === "direct"
                      ? "Assembly Agent"
                      : "Геометрический алгоритм"}{" "}
                    · {source(a)}
                  </p>
                  <div className="row">
                    <small>{statuses[a.status]}</small>
                    <button
                      className="flat"
                      disabled={unavailable(a)}
                      onClick={() => {
                        newRun();
                        patch({ agents: [a.id] });
                      }}
                    >
                      Выбрать
                      <ArrowRight />
                    </button>
                  </div>
                </section>
              ))}
            </div>
          </>
        )}
      </main>{" "}
      {dialog && (
        <div
          className="backdrop"
          onMouseDown={(e) => {
            if (e.target === e.currentTarget && !busy) modal("");
          }}
        >
          <section role="dialog" aria-modal="true" className="modal">
            <div className="row heading">
              <h2>
                {dialog === "rename"
                  ? editing?.kind === "datasets"
                    ? "Переименовать датасет"
                    : "Переименовать запуск"
                  : dialog === "run"
                    ? "Новый запуск"
                    : dialog === "upload"
                      ? "Загрузить задание"
                      : "Как работает арена"}
              </h2>
              <button className="flat" disabled={busy} onClick={() => modal("")} aria-label="Закрыть">
                <X />
              </button>
            </div>
            {warning}
            {dialog === "rename" && editing ? (
              <form
                onSubmit={(e) => {
                  e.preventDefault();
                  send(saveName);
                }}
              >
                <label>
                  Новое название
                  <input
                    autoFocus
                    onFocus={(e) => e.target.select()}
                    required
                    maxLength={80}
                    value={editing.value}
                    onChange={(e) => setEditing({ ...editing, value: e.target.value })}
                  />
                </label>
                <small>
                  {editing.kind === "datasets"
                    ? "Название обновится в каталоге и выборе датасета. Состав и результаты сохранятся."
                    : "Название изменится только у этого запуска."}
                </small>
                <footer>
                  <button type="button" className="flat" onClick={() => modal("")} disabled={busy}>
                    Отмена
                  </button>
                  <button className="primary" disabled={busy || !editing.value.trim()}>
                    Сохранить
                  </button>
                </footer>
              </form>
            ) : dialog === "run" ? (
              <form
                onSubmit={(e) => {
                  e.preventDefault();
                  send(start);
                }}
              >
                <label>
                  Название запуска
                  <input
                    value={cfg.title ?? ""}
                    maxLength={80}
                    onChange={(e) => patch({ title: e.target.value })}
                    placeholder="Например, Luna и Python на простых сборках"
                  />
                </label>
                <div className="formrow">
                  <label>
                    Датасет
                    <select
                      value={cfg.dataset}
                      onChange={(e) => patch({ dataset: e.target.value, case: null, limit: null })}
                    >
                      {datasets.map((d) => (
                        <option key={d.id} value={d.id} disabled={!d.ready}>
                          {d.name} · {d.cases.length}
                        </option>
                      ))}
                    </select>
                  </label>
                  <label>
                    Сборка
                    <select
                      value={cfg.case ?? ""}
                      onChange={(e) =>
                        patch({ case: e.target.value === "" ? null : +e.target.value, limit: null })
                      }
                    >
                      <option value="">По порядку с первой</option>
                      {dataset?.cases.map((c, i) => (
                        <option key={i} value={i}>
                          {taskName(c.name)}
                          {c.extras ? " + лишние" : ""}
                        </option>
                      ))}
                    </select>
                  </label>
                </div>
                {cfg.case == null && dataset && (
                  <label className="caseLimit">
                    Количество сборок
                    <input
                      aria-label="Количество сборок"
                      type="number"
                      min={1}
                      max={dataset.cases.length}
                      step={1}
                      placeholder={"Все " + dataset.cases.length}
                      value={cfg.limit ?? ""}
                      onChange={(e) =>
                        patch({ limit: e.target.value === "" ? null : Number(e.target.value) })
                      }
                    />
                    <small>
                      Выбрано {count} из {dataset.cases.length}
                    </small>
                  </label>
                )}
                <label className="newDatasetName">
                  Название нового датасета
                  <input
                    aria-label="Название нового датасета"
                    maxLength={80}
                    value={cfg.dataset_title ?? ""}
                    placeholder="Необязательно, например «Первые 50»"
                    onChange={(e) => patch({ dataset_title: e.target.value })}
                  />
                  <small>
                    {cfg.dataset_title?.trim()
                      ? "При запуске сохранится отдельный набор из выбранных сборок (" +
                        count +
                        "). Исходный датасет останется без изменений."
                      : "Оставьте пустым, чтобы использовать выбранный датасет без создания нового."}
                  </small>
                </label>
                <button type="button" className="flat violet" onClick={() => modal("upload")}>
                  <FileUp />
                  Загрузить свои STL
                </button>
                <b>Решатели · до 6 за запуск</b>
                <small>
                  Assembly Agent выбирает геометрические варианты соединения. Планировщик рассчитывает
                  траекторию установки.
                </small>
                {cfg.agents.length > 0 && (
                  <div className="runSequence">
                    <small>Порядок для каждой сборки</small>
                    <div>
                      {cfg.agents.map((key, i) => {
                        const title = catalog.find((a) => a.id === key)?.name ?? key;
                        return (
                          <span key={key}>
                            {i + 1}. {title}
                            {i > 0 && (
                              <button
                                type="button"
                                aria-label={"Передвинуть раньше " + title}
                                title="Передвинуть раньше"
                                onClick={() => {
                                  const agents = [...cfg.agents];
                                  [agents[i - 1], agents[i]] = [agents[i], agents[i - 1]];
                                  patch({ agents });
                                }}
                              >
                                <ArrowLeft size={14} />
                              </button>
                            )}
                          </span>
                        );
                      })}
                    </div>
                  </div>
                )}
                <div className="options">
                  {catalog.map((a) => {
                    const checked = cfg.agents.includes(a.id);
                    return (
                      <label key={a.id} className={checked ? "picked" : ""}>
                        <AgentIcon id={a.id} />
                        <span>
                          <b>{a.name}</b>
                          <small>
                            {source(a)}
                            {unavailable(a) ? " · " + statuses[a.status] : ""}
                          </small>
                        </span>
                        <input
                          type="checkbox"
                          checked={checked}
                          disabled={!checked && unavailable(a)}
                          onChange={() =>
                            patch({
                              agents: checked
                                ? cfg.agents.filter((k) => k !== a.id)
                                : [...cfg.agents, a.id],
                              online: false,
                            })
                          }
                        />
                      </label>
                    );
                  })}
                </div>
                {catalog.some((a) => a.mode === "direct" && cfg.agents.includes(a.id)) && (
                  <label className="notice economy">
                    <input
                      type="checkbox"
                      checked={!!cfg.compact}
                      onChange={(e) => {
                        const compact = e.target.checked;
                        patch({
                          compact,
                          prompt: compact
                            ? cfg.prompt === prompt
                              ? ""
                              : cfg.prompt
                            : cfg.prompt || prompt,
                          rounds: cfg.rounds === (compact ? 6 : 3) ? (compact ? 3 : 6) : cfg.rounds,
                        });
                      }}
                    />
                    <span>
                      <strong>Экономный режим</strong> · Assembly Agent
                      <small>
                        Кандидаты граней сразу, краткая история и несколько соединений за ответ. Для
                        сравнения моделей используйте один режим.
                      </small>
                    </span>
                  </label>
                )}
                {cfg.agents.includes("qwen") && (
                  <div className="notice refineSettings">
                    <label className="economy">
                      <input
                        type="checkbox"
                        checked={!!cfg.refine_qwen}
                        onChange={(e) => patch({ refine_qwen: e.target.checked })}
                      />
                      <span>
                        <strong>Исправлять геометрию</strong> · Qwen
                        <small>
                          При несовпадении Qwen получит подсказки и сможет исправить детали до лимита
                          раундов или времени. Сохраняется лучший отправленный вариант.
                        </small>
                      </span>
                    </label>
                    {cfg.refine_qwen && !cloud && (
                      <button
                        type="button"
                        className="refineBudget"
                        onClick={() => patch({ rounds: 32, seconds: 600 })}
                      >
                        Дать 32 раунда и 600 с
                      </button>
                    )}
                  </div>
                )}
                <div className="formrow nums">
                  {(
                    [
                      ["seconds", "Секунд на задачу", 1800],
                      ["rounds", "Раундов", 32],
                      ["repeats", "Повторов", 10],
                    ] as const
                  ).map(([field, text, max]) => (
                    <label key={field}>
                      {text}
                      <input
                        type="number"
                        required
                        min={1}
                        max={max}
                        value={cfg[field] || ""}
                        onChange={(e) => patch({ [field]: +e.target.value })}
                      />
                    </label>
                  ))}
                </div>
                <details>
                  <summary>Метрика, допуск и промпт</summary>
                  <div className="formrow nums">
                    <label>
                      Совпадение
                      <select value={cfg.metric} onChange={(e) => patch({ metric: e.target.value })}>
                        <option value="triangles">Треугольники</option>
                        <option value="surface">Поверхности</option>
                      </select>
                    </label>
                    <label>
                      Допуск · 0 = авто
                      <input
                        type="number"
                        min={0}
                        required
                        step="any"
                        value={cfg.tolerance}
                        onChange={(e) => patch({ tolerance: +e.target.value })}
                      />
                    </label>
                    <label>
                      Граней на стр.
                      <input
                        type="number"
                        required
                        min={1}
                        max={32}
                        value={cfg.choices}
                        onChange={(e) => patch({ choices: +e.target.value })}
                      />
                    </label>
                  </div>
                  <label>
                    Дополнительная инструкция для агентов
                    <textarea
                      rows={5}
                      value={cfg.prompt}
                      maxLength={8000}
                      onChange={(e) => patch({ prompt: e.target.value })}
                    />
                  </label>
                  <small>Базовый протокол добавляется автоматически.</small>
                </details>
                {cfg.agents.includes("codex-luna") && (
                  <div className="notice">
                    GPT-6 Luna · Low · стандартная скорость. Расходуется лимит Codex в ChatGPT. До{" "}
                    {Math.max(0, count * cfg.repeats * cfg.rounds)} вызовов Codex за запуск, по одному
                    на раунд. При лимите Codex приостановится.
                  </div>
                )}
                {cloud && (
                  <label className="notice warn">
                    <input
                      type="checkbox"
                      required
                      checked={cfg.online}
                      onChange={(e) => patch({ online: e.target.checked })}
                    />
                    Разрешаю передачу описаний геометрии, инструкции и истории действий внешнему
                    провайдеру. Действуют лимиты и тариф выбранного аккаунта.
                  </label>
                )}
                <footer>
                  <span>{cfg.agents.length * cfg.repeats * count} · всего попыток</span>
                  <button
                    className="primary"
                    disabled={
                      !cfg.agents.length ||
                      catalog.some((a) => cfg.agents.includes(a.id) && unavailable(a)) ||
                      cfg.agents.length > 6 ||
                      !dataset?.ready ||
                      count < 1 ||
                      count > dataset.cases.length ||
                      !Number.isInteger(count) ||
                      busy ||
                      (cloud && !cfg.online)
                    }
                  >
                    {busy ? <LoaderCircle className="spin" /> : <ArrowRight />}Запустить
                  </button>
                </footer>
              </form>
            ) : dialog === "upload" ? (
              <form
                onSubmit={(e) => {
                  e.preventDefault();
                  const f = new FormData(e.currentTarget);
                  send(() => upload(f));
                }}
              >
                <label>
                  Название датасета
                  <input name="title" placeholder="Например, фланцевое соединение" maxLength={80} />
                </label>
                <label>
                  Эталонная сборка
                  <input type="file" name="reference" accept=".stl" required />
                </label>
                <label>
                  Компоненты · от 2 до 64 файлов
                  <input type="file" multiple name="parts" accept=".stl" required />
                </label>
                <label className="row">
                  <input type="checkbox" name="extras" value="true" />В наборе могут быть лишние детали
                </label>
                <small>
                  До 128 МБ суммарно. Используйте один масштаб для всех файлов. Для загруженных наборов
                  точность поиска лишних без разметки не оценивается.
                </small>
                <footer>
                  <span>Файлы сохраняются локально</span>
                  <button disabled={busy} className="primary">
                    {busy ? <LoaderCircle className="spin" /> : <Upload />}Проверить и открыть
                  </button>
                </footer>
              </form>
            ) : (
              <div className="help">
                <h3>1. Выберите задание</h3>
                <p>
                  Откройте сохранённый эксперимент, выберите датасет или загрузите эталон и компоненты
                  STL.
                </p>
                <h3>2. Запустите сравнение</h3>
                <p>
                  Решатели получат одни и те же детали. Открытие отчёта не запускает модель повторно.
                  Результаты и журналы хранятся в runs/arena.
                </p>
                <h3>3. Проверьте расстановку</h3>
                <p>
                  Выберите деталь мышью. Кнопка слоёв накладывает эталон, звено синхронизирует камеры.
                  Совпадение геометрии не гарантирует отсутствие коллизий. Движение проверяется
                  дискретно.
                </p>
                <a href="/docs" target="_blank" rel="noreferrer">
                  Документация API <ArrowRight />
                </a>
              </div>
            )}
          </section>
        </div>
      )}
    </>
  );
}
createRoot(document.getElementById("root")!).render(<App />);
