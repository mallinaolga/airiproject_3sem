import { useEffect, useMemo, useState } from "react";
import {
  ArrowLeft,
  ArrowRight,
  Box,
  Braces,
  Check,
  ChevronDown,
  CircleAlert,
  CircleCheck,
  Cloud,
  Cpu,
  Download,
  Eye,
  EyeOff,
  Focus,
  X,
  FileChartColumn,
  Layers,
  Link2,
  Link2Off,
  LoaderCircle,
  Pause,
  Play,
  RotateCw,
  SlidersHorizontal,
  Scissors,
  Route,
  FlipHorizontal2,
} from "lucide-react";
import { api, keyFor, paths, pct, running, scoreStatus, states, taskName, time } from "./api";
import type { Agent, Result, Scene, Score, Task } from "./api";
import MotionViewer from "./MotionViewer";
import { color, useSTL, Viewer } from "./Viewer";
import type { Cut, Sync, View } from "./Viewer";

export function AgentIcon({ id }: { id: string }) {
  const Icon = id === "python" ? Braces : id === "qwen" ? Cpu : Cloud;
  return (
    <span className={"agent-icon " + id}>
      <Icon size={20} />
    </span>
  );
}
const refineStops: Record<string, string> = {
  matched: "Геометрия совпала",
  round_limit: "Лимит раундов",
  timeout: "Лимит времени",
  input_limit: "Лимит контекста",
  check_timeout: "Истекло время проверки",
};
const providerNotes: Record<string, string> = {
  groq_http_429: "Groq ограничил частоту запросов или расход токенов. Дождитесь обновления лимита.",
  cloudflare_http_429: "Cloudflare временно ограничил запросы. Проверьте квоту Workers AI.",
  opencode_free_limit_429: "Лимит бесплатной модели OpenCode исчерпан. Дождитесь обновления квоты.",
  groq_unavailable: "Не удалось связаться с Groq. Проверьте подключение и доступность сервиса.",
  cloudflare_unavailable:
    "Соединение с Cloudflare не удалось. Проверьте подключение и доступность сервиса.",
  cloudflare_response_format: "Cloudflare вернул ответ в неожиданном формате.",
  groq_response_format: "Groq вернул ответ в неожиданном формате.",
  codex_limit: "Исчерпан лимит Codex. Продолжите после его обновления.",
  codex_model_unavailable:
    "GPT-6 Luna недоступна на этом аккаунте. Другие модели автоматически не запускаются.",
  codex_missing: "Не найден исполняемый файл Codex.",
  codex_login: "Войдите в Codex через ChatGPT.",
  codex_response_format: "Codex не вернул завершённый ответ.",
  codex_unexpected_tool: "Codex попытался вызвать инструмент за пределами команд сборки.",
  codex_unavailable: "Не удалось выполнить запрос Codex. Проверьте подключение и вход в приложение.",
};
function Quality({ row }: { row?: Score }) {
  if (!row || row.geometry == null)
    return <span className="badge">{row ? scoreStatus[row.status] || row.status : "Нет оценки"}</span>;
  return (
    <span className={"badge " + (row.geometry ? "good" : "bad")}>
      {row.geometry ? <CircleCheck /> : <CircleAlert />}
      {row.geometry ? "Совпадение" : "Есть отличия"}
    </span>
  );
}

type Props = {
  job?: Result;
  catalog: Agent[];
  dataset?: string;
  samples?: Task[];
  count: number;
  change: (action: string) => void;
  selectCase: (idx: number) => void;
  motionRequested: boolean;
  setMotion: (enabled: boolean) => void;
  idx: number;
  rerun: () => void;
};
export default function Arena({
  job,
  catalog,
  dataset,
  samples,
  count,
  change,
  selectCase,
  motionRequested,
  setMotion,
  idx,
  rerun,
}: Props) {
  const [repeat, setRepeat] = useState(1),
    [mode, setMode] = useState<View>(job ? "result" : "input");
  const [scene, setScene] = useState<Scene>(),
    [error, setError] = useState("");
  const [sides, setSides] = useState(job?.agents.slice(0, 2) || ["preview"]);
  const [overlay, setOverlay] = useState(false),
    [spares, setSpares] = useState(false),
    [linked, setLinked] = useState(true);
  const [hidden, setHidden] = useState<string[]>([]),
    [selected, select] = useState("");
  const [isolated, isolate] = useState("");
  const motion =
    motionRequested && !!job?.agents.some((id) => job.solutions[id]?.[keyFor(idx, repeat)]?.geometry);
  const [wire, setWire] = useState(false);
  const [cut, setCut] = useState<Cut | null>(null);
  const [tab, setTab] = useState("Метрики");
  const url = (job ? "run/" + job.id : "dataset/" + dataset) + "/" + idx;
  const download = (a: string, file: string) =>
    "/api/results/" + job?.id + "/" + idx + "/" + repeat + "/" + a + "/" + file;
  const current = keyFor(idx, repeat);
  const scored = job?.agents.filter((a) => job.solutions[a][current]).join();
  useEffect(() => {
    let ok = true;
    setError("");
    api<Scene>("scene/" + url + "?repeat=" + repeat)
      .then((r) => {
        if (ok) setScene(r);
      })
      .catch((e) => {
        if (ok) setError(e.message);
      });
    return () => {
      ok = false;
    };
  }, [url, repeat, scored]);
  const sync = useMemo<Sync>(
    () => ({ enabled: true, listeners: new Map() }),
    [url, mode, spares, isolated, motion, repeat],
  );
  sync.enabled = linked;
  const meshes = useSTL(url, scene);
  if (error) return <div className="empty">{error}</div>;
  if (!scene)
    return (
      <div className="empty">
        <LoaderCircle className="spin" />
      </div>
    );
  const hasSpare = scene.extras && sides.some((id) => scene.answers[id]?.extras.length);
  const name = (id: string) => catalog.find((a) => a.id === id)?.name || id;
  const get = (id: string) => job?.solutions[id]?.[current];
  const chosen = sides.map(get);
  const visible = Object.keys(scene.parts);
  const box = isolated && meshes.meshes?.[isolated]?.boundingBox;
  const dimensions =
    box &&
    (["x", "y", "z"] as const)
      .map((k) => (box.max[k] - box.min[k]).toLocaleString("ru-RU", { maximumSignificantDigits: 5 }))
      .join(" × ");
  const focusPart = (id: string) => {
    isolate(id);
    if (id) setTab("Компоненты");
  };
  const metrics: [string, (r: Score) => string, string?][] = [
    [
      "Восстановлено треугольников",
      (r) => pct(r.triangle_recall),
      "Доля треугольников эталона, которым найдено соответствие. Только для метрики triangles.",
    ],
    [
      "Точность треугольников",
      (r) => pct(r.triangle_precision),
      "Доля треугольников в ответе, совпадающих с эталоном.",
    ],
    ["Установлено деталей", (r) => (r.used == null ? "—" : r.used + " из " + r.inputs)],
    ...(scene.extras
      ? [
          [
            "Лишние найдены точно",
            (r: Score) => (r.extras_exact == null ? "Нет разметки" : r.extras_exact ? "Да" : "Нет"),
          ] as [string, (r: Score) => string],
        ]
      : []),
    [
      "Траектория",
      (r) => (r.plan ? paths[r.plan] || r.plan : "—"),
      "Проверка перемещения в отдельных точках. Отсутствие коллизий между точками не доказано.",
    ],
    [
      "Ошибка вершин RMS",
      (r) => (r.vertex_rms_relative == null ? "—" : r.vertex_rms_relative.toExponential(2)),
      "Относительно диагонали эталона.",
    ],
    ["Время решения", (r) => time(r.solver_seconds)],
    [
      "Токены входа и выхода",
      (r) =>
        r.usage?.input == null || r.usage.output == null
          ? "—"
          : (r.usage.input + r.usage.output).toLocaleString("ru-RU"),
    ],
    ...(chosen.some((r) => r?.usage?.cached != null)
      ? [
          [
            "Вход без кеша",
            (r: Score) =>
              r.usage?.cached == null ? "—" : (r.usage.input - r.usage.cached).toLocaleString("ru-RU"),
          ] as [string, (r: Score) => string],
          [
            "Вход из кеша",
            (r: Score) => r.usage?.cached?.toLocaleString("ru-RU") ?? "—",
            "Уже учтён во входных токенах. Метрики CLI включают служебный контекст.",
          ] as [string, (r: Score) => string, string],
          [
            "Ответ модели",
            (r: Score) => r.usage?.output?.toLocaleString("ru-RU") ?? "—",
            "Количество выходных токенов.",
          ] as [string, (r: Score) => string, string],
        ]
      : []),
    ["Раунды агента", (r) => String(r.agent_rounds ?? "—")],
    [
      "Действия / ошибки команд",
      (r) => (r.actions == null ? "—" : r.actions + " / " + (r.action_errors ?? 0)),
      "Сюда входят ошибки формата и выполнения команд. Геометрия проверяется отдельно.",
    ],
    ...(chosen.some((r) => r?.geometry_checks != null)
      ? [
          [
            "Проверки / несовпадения",
            (r: Score) =>
              r.geometry_checks == null
                ? "—"
                : r.geometry_checks + " / " + (r.geometry_rejections ?? 0),
            "Сколько ответов Qwen проверила Арена и сколько раз геометрия не совпала.",
          ] as [string, (r: Score) => string, string],
          ["Выбранный раунд", (r: Score) => String(r.best_turn ?? "—")] as [
            string,
            (r: Score) => string,
          ],
          [
            "Причина остановки",
            (r: Score) =>
              r.refine_stop
                ? (refineStops[r.refine_stop] ?? r.refine_stop)
                : (scoreStatus[r.status] ?? "—"),
          ] as [string, (r: Score) => string],
        ]
      : []),
  ];
  function toggle(id: string) {
    setHidden((h) => (h.includes(id) ? h.filter((x) => x !== id) : [...h, id]));
  }
  return (
    <>
      {job && (
        <section className={"progress " + job.state}>
          <div className="row">
            {running(job.state) ? (
              <LoaderCircle className="spin" size={16} />
            ) : job.state === "done" ? (
              <Check size={16} />
            ) : (
              <CircleAlert size={16} />
            )}
            <b>{states[job.state]}</b>
            <span>
              {job.done} / {job.total} попыток
            </span>
            {job.active && (
              <span>
                {job.trial && "Сборка " + Number(job.trial.slice(5, 9)) + " · "}
                {name(job.active)} · {job.turn?.replace("turn_", "раунд ") || "запуск"}
                {!!job.repair_parts?.length && " · проверить " + job.repair_parts.join(", ")}
              </span>
            )}
          </div>
          {running(job.state) ? (
            <>
              <progress value={job.done} max={job.total} />
              <button disabled={job.state === "stopping"} onClick={() => change("cancel")}>
                <Pause />
                Остановить
              </button>
            </>
          ) : (
            <>
              {job.resume_blocked && (
                <span>Версия кода изменилась. Выберите «Повторить» для нового запуска.</span>
              )}
              {!job.legacy && !job.resume_blocked && job.state !== "done" && (
                <button onClick={() => change("resume")}>
                  <Play />
                  Продолжить
                </button>
              )}
              <button className="flat" onClick={rerun}>
                <RotateCw />
                Повторить
              </button>
              {job.report && (
                <>
                  <a
                    href={"/api/experiments/" + job.id + "/files/report.html"}
                    target="_blank"
                    rel="noreferrer"
                  >
                    <FileChartColumn />
                    Отчёт
                  </a>
                  <a href={"/api/experiments/" + job.id + "/files/trials.csv"}>
                    <Download />
                    CSV
                  </a>
                </>
              )}
            </>
          )}
        </section>
      )}
      {job &&
        Object.entries(job.issues).map(([id, e]) => (
          <div key={id} className="notice warn">
            {name(id)} ·{" "}
            {providerNotes[e.reason] ??
              (/_(401|403)$/.test(e.reason)
                ? "Провайдер отклонил доступ. Проверьте ключ и разрешения аккаунта."
                : e.reason)}
            {e.retry_at ? " · Повтор после " + new Date(e.retry_at * 1000).toLocaleString("ru-RU") : ""}
          </div>
        ))}
      <div className="casebar">
        <div className="row navcase">
          <button
            className="square"
            title="Предыдущая сборка"
            disabled={!idx}
            onClick={() => selectCase(idx - 1)}
          >
            <ArrowLeft />
          </button>
          {job || samples ? (
            <div className="select case-select">
              <select aria-label="Сборка" value={idx} onChange={(e) => selectCase(+e.target.value)}>
                {(job?.cases || samples || []).map((c, i) => (
                  <option key={i} value={i}>
                    {taskName(c.name)}
                  </option>
                ))}
              </select>
              <ChevronDown />
            </div>
          ) : (
            <b>{taskName(scene.name)}</b>
          )}
          <button
            className="square"
            title="Следующая сборка"
            disabled={idx >= count - 1}
            onClick={() => selectCase(idx + 1)}
          >
            <ArrowRight />
          </button>
          <span className="mono counter">
            {idx + 1} / {count}
          </span>
          <span className="info">
            {scene.count} дет. {scene.extras ? " · с лишними" : ""}
          </span>
          {job && job.repeats > 1 && (
            <select value={repeat} onChange={(e) => setRepeat(+e.target.value)}>
              {Array.from({ length: job.repeats }, (_, i) => (
                <option key={i} value={i + 1}>
                  Повтор {i + 1}
                </option>
              ))}
            </select>
          )}
        </div>
        <div className="row tools">
          <div className="seg">
            {(["result", "reference", "input"] as View[])
              .filter((m) => job || m !== "result")
              .map((m) => (
                <button
                  key={m}
                  className={!isolated && !motion && m === mode ? "on" : ""}
                  onClick={() => {
                    isolate("");
                    setMotion(false);
                    setMode(m);
                  }}
                >
                  {{ result: "Сборка", input: "На входе", reference: "Эталон" }[m]}
                </button>
              ))}
          </div>
          {job && !isolated && (
            <button
              className={"wireToggle " + (motion ? "lit" : "")}
              title="Показать траектории сборки"
              aria-pressed={motion}
              disabled={!motion && !chosen.some((r) => r?.geometry)}
              onClick={() => {
                setMotion(!motion);
                setMode("result");
                setOverlay(false);
                setCut(null);
                setHidden([]);
                select("");
                setSpares(false);
              }}
            >
              <Route /> Траектории
            </button>
          )}
          <button
            title="Каркас STL (Wireframe)"
            aria-pressed={wire}
            className={"wireToggle " + (wire ? "lit" : "")}
            onClick={() => setWire(!wire)}
          >
            <Box /> Каркас
          </button>
          <button
            title="Срез модели"
            aria-pressed={!!cut}
            className={"wireToggle " + (cut ? "lit" : "")}
            onClick={() => setCut(cut ? null : { axis: "z", depth: 50, reverse: false })}
          >
            <Scissors /> Срез
          </button>
          {!isolated && !motion && mode === "result" && (
            <button
              className={"square " + (overlay ? "lit" : "")}
              title="Наложить эталон"
              aria-pressed={overlay}
              onClick={() => setOverlay(!overlay)}
            >
              <Layers />
            </button>
          )}
          {!isolated && sides.length === 2 && (
            <button
              className={"square " + (linked ? "lit" : "")}
              aria-pressed={linked}
              title="Синхронизация камер"
              onClick={() => {
                if (!linked && sync.last) sync.listeners.forEach((f) => f(sync.last!));
                setLinked(!linked);
              }}
            >
              {linked ? <Link2 /> : <Link2Off />}
            </button>
          )}
        </div>
      </div>
      {cut && (
        <div className="cutBar">
          <b>Плоскость среза</b>
          <div className="seg">
            {(["x", "y", "z"] as const).map((axis) => (
              <button
                key={axis}
                aria-pressed={cut.axis === axis}
                className={cut.axis === axis ? "on" : ""}
                onClick={() => setCut({ ...cut, axis })}
              >
                {axis.toUpperCase()}
              </button>
            ))}
          </div>
          <input
            aria-label="Глубина среза"
            type="range"
            min={0}
            max={100}
            value={cut.depth}
            onChange={(e) => setCut({ ...cut, depth: +e.target.value })}
          />
          <span className="mono">{cut.depth}%</span>
          <button
            title="Поменять сторону среза"
            aria-pressed={cut.reverse}
            className={"square " + (cut.reverse ? "lit" : "")}
            onClick={() => setCut({ ...cut, reverse: !cut.reverse })}
          >
            <FlipHorizontal2 />
          </button>
        </div>
      )}
      {isolated ? (
        <div className="stage solo">
          <section className="board">
            <div className="boardHead isolatedHead">
              <Focus size={18} />
              <strong>Компонент</strong>
              <select
                aria-label="Отдельный компонент"
                value={isolated}
                onChange={(e) => focusPart(e.target.value)}
              >
                {visible.map((p) => (
                  <option key={p} value={p}>
                    {p} · {scene.parts[p]}
                  </option>
                ))}
              </select>
              <small title="Габариты X × Y × Z в единицах исходного STL">{dimensions}</small>
              <span className="spacer" />
              <button onClick={() => isolate("")} title="Вернуться к общему виду">
                <X /> Общий вид
              </button>
            </div>
            <Viewer
              geometry={meshes}
              mode="input"
              isolated={isolated}
              cut={cut}
              wire={wire}
              toggleWire={() => setWire(!wire)}
              sync={sync}
              index={0}
              overlay={false}
              spares={false}
              selected=""
              hidden={[]}
              pick={() => {}}
            />
          </section>
        </div>
      ) : (
        <div className={"stage " + (sides.length === 1 ? "solo" : "")}>
          {sides.map((id, i) => (
            <section className="board" key={id}>
              <div className="boardHead">
                {job ? (
                  <>
                    <AgentIcon id={id} />
                    {job.agents.length > 2 ? (
                      <select
                        title="Решатель"
                        value={id}
                        onChange={(e) => setSides(sides.map((x, j) => (i === j ? e.target.value : x)))}
                      >
                        {job.agents.map((a) => (
                          <option key={a} value={a} disabled={a !== id && sides.includes(a)}>
                            {name(a)}
                          </option>
                        ))}
                      </select>
                    ) : (
                      <strong>{name(id)}</strong>
                    )}
                    <span className="spacer" />
                    {scene.drafts?.[id] ? (
                      <span className="badge draftBadge">Черновик</span>
                    ) : (
                      <Quality row={get(id)} />
                    )}
                    {scene.answers[id] && (
                      <a title="Скачать сборку STL" className="dl" href={download(id, "assembly.stl")}>
                        <Download />
                      </a>
                    )}
                  </>
                ) : (
                  <>
                    <Box size={19} />
                    <strong>Предпросмотр STL</strong>
                  </>
                )}
              </div>
              <MotionViewer
                endpoint={
                  motion && job && get(id)?.geometry && scene.answers[id]
                    ? "trajectory/" + job.id + "/" + idx + "/" + repeat + "/" + id
                    : undefined
                }
                geometry={meshes}
                mode={mode}
                sync={sync}
                answer={
                  scene.answers[id] ??
                  (Object.keys(scene.drafts?.[id]?.poses ?? {}).length ? scene.drafts?.[id] : undefined)
                }
                wire={wire}
                toggleWire={() => setWire(!wire)}
                isolated=""
                cut={cut}
                index={i}
                overlay={overlay}
                spares={spares}
                selected={selected}
                hidden={hidden}
                pick={(key) => {
                  select(key === selected ? "" : key);
                  if (key) setTab("Компоненты");
                }}
              />
              {scene.drafts?.[id] && (
                <div className="draftInfo">
                  <b>
                    Без оценки · размещено {Object.keys(scene.drafts[id].poses).length} из {scene.count}
                  </b>
                  <span>
                    {scene.drafts[id].reason === "missing_finish"
                      ? "Закончились раунды. Агент не отправил finish."
                      : scene.drafts[id].reason === "invalid_partition"
                        ? "Команда finish отклонена. Список лишних деталей противоречит расстановке."
                        : "Команда finish отклонена. Проверьте состав и порядок сборки."}
                  </span>
                </div>
              )}
              {job && (
                <div className="boardFoot">
                  <div>
                    <small>{job.config?.metric === "surface" ? "Ошибка RMS" : "Покрытие"}</small>
                    <b>
                      {job.config?.metric === "surface"
                        ? pct(get(id)?.vertex_rms_relative)
                        : pct(get(id)?.triangle_recall)}
                    </b>
                  </div>
                  <div>
                    <small>Установлено</small>
                    <b>
                      {get(id)?.used ?? "—"} <em>/ {scene.count}</em>
                    </b>
                  </div>
                  <div>
                    <small>Время</small>
                    <b>{time(get(id)?.solver_seconds)}</b>
                  </div>
                </div>
              )}
            </section>
          ))}
          {sides.length === 2 && <span className="versus">VS</span>}
        </div>
      )}
      {motion && !isolated && (
        <p className="motionHint">
          Стрелка показывает путь оранжевой детали к итоговой позиции. Кнопка воспроизведения запускает
          установку. Для схемы показан ориентировочный путь. Проверка по точкам может пропустить
          столкновение между ними.
        </p>
      )}
      <div className="under">
        {!isolated && (
          <select
            className="partSelector"
            aria-label="Посмотреть отдельно"
            value=""
            onChange={(e) => focusPart(e.target.value)}
          >
            <option value="" disabled>
              Посмотреть отдельно…
            </option>
            {visible.map((p) => (
              <option key={p} value={p}>
                {p} · {scene.parts[p]}
              </option>
            ))}
          </select>
        )}
        <span>Вращение — мышью · Сдвиг — правой кнопкой · Масштаб — колесом</span>
        {!isolated && !motion && mode === "result" && hasSpare && (
          <label>
            <input type="checkbox" checked={spares} onChange={() => setSpares(!spares)} /> Показать
            лишние рядом
          </label>
        )}
        {!isolated && mode === "result" && overlay && <span>Эталон наложен полупрозрачно</span>}
      </div>
      <section className="detail">
        <div className="tabs">
          {(job ? ["Метрики", "Компоненты", "Параметры"] : ["Компоненты"]).map((t) => (
            <button key={t} className={tab === t || !job ? "active" : ""} onClick={() => setTab(t)}>
              {t === "Метрики" ? (
                <FileChartColumn />
              ) : t === "Компоненты" ? (
                <Box />
              ) : (
                <SlidersHorizontal />
              )}
              {t}
            </button>
          ))}
          <i className="spacer" />
          {(tab === "Компоненты" || !job) && (
            <button
              className="flat"
              onClick={() => {
                isolate("");
                setHidden([]);
                select("");
              }}
            >
              Показать все
            </button>
          )}
        </div>
        {job && tab === "Метрики" && (
          <div className="sheet">
            <table>
              <thead>
                <tr>
                  <th>Показатель</th>
                  {sides.map((a) => (
                    <th key={a}>{name(a)}</th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {metrics.map(([label, format, info]) => (
                  <tr key={label}>
                    <td>
                      {label}
                      {info && (
                        <span className="hint" title={info}>
                          ?
                        </span>
                      )}
                    </td>
                    {chosen.map((row, i) => (
                      <td key={i}>{row ? format(row) : "—"}</td>
                    ))}
                  </tr>
                ))}
              </tbody>
            </table>
            <p>
              Движение проверяется в отдельных точках. Отсутствие столкновений между ними не доказано.
              Покрытие измеряется по треугольникам эталона.
            </p>
          </div>
        )}
        {(!job || tab === "Компоненты") && (
          <div className="parts">
            {visible.map((p) => (
              <div key={p} className={"piece " + ((isolated || selected) === p ? "chosen" : "")}>
                <button
                  className="flat"
                  title="Видимость детали"
                  onClick={() => {
                    isolate("");
                    toggle(p);
                  }}
                >
                  {hidden.includes(p) ? <EyeOff /> : <Eye />}
                </button>
                <button className="flat mainpart" onClick={() => select(selected === p ? "" : p)}>
                  <i style={{ background: color(p) }} />
                  {p}
                  <span>{scene.parts[p]}</span>
                </button>
                {job &&
                  sides.map((a) => (
                    <small key={a}>
                      {name(a)} ·{" "}
                      {scene.answers[a]?.extras.includes(p)
                        ? "Лишняя"
                        : scene.drafts?.[a]?.poses[p]
                          ? "Черновик"
                          : scene.answers[a]?.poses[p]
                            ? "Установлена"
                            : "—"}
                    </small>
                  ))}
                <button
                  className={"flat seePart " + (isolated === p ? "lit" : "")}
                  title={"Отдельно " + p}
                  onClick={(e) => {
                    focusPart(isolated === p ? "" : p);
                    e.currentTarget
                      .closest("main")
                      ?.querySelector(".casebar")
                      ?.scrollIntoView({ block: "start" });
                  }}
                >
                  <Focus /> {isolated === p ? "Общий вид" : "Отдельно"}
                </button>
                <a title="Скачать исходный STL" href={"/api/mesh/" + url + "/" + p}>
                  <Download />
                </a>
                {selected === p && job && (
                  <div className="matrices">
                    {sides.map((a) => (
                      <div key={a}>
                        <b>{name(a)}</b>
                        <pre>
                          {(scene.answers[a] ?? scene.drafts?.[a])?.poses[p]?.matrix
                            .map((row) => row.map((n) => n.toFixed(5).padStart(12)).join(" "))
                            .join("\n") || "Нет матрицы"}
                        </pre>
                      </div>
                    ))}
                  </div>
                )}
              </div>
            ))}
            <a href={"/api/mesh/" + url + "/reference"}>
              <Download />
              Скачать эталон
            </a>
          </div>
        )}
        {job && tab === "Параметры" && (
          <div className="meta">
            <b>{job.legacy ? "Сохранённый эксперимент · " + job.dataset : "Параметры запуска"}</b>
            {job.config ? (
              <>
                <p>
                  Сборок {job.cases.length} · {job.agents.map(name).join(" → ")} · лимит{" "}
                  {job.config.seconds} с · {job.config.rounds} раундов · {job.config.repeats} повт. ·{" "}
                  {job.config.metric} · допуск {job.config.tolerance || "автоматически"}
                </p>
                {job.agents.some((id) => catalog.some((a) => a.id === id && a.mode === "direct")) && (
                  <p>Режим Assembly Agent · {job.config.compact ? "экономный" : "полный"}</p>
                )}
                {job.agents.includes("qwen") && (
                  <p>
                    Самопроверка геометрии Qwen · {job.config.refine_qwen ? "включена" : "выключена"}
                  </p>
                )}
                <pre>{job.config.prompt || "Без дополнительной инструкции"}</pre>
              </>
            ) : (
              <p>Исторический запуск. Параметры доступны в сводке.</p>
            )}
            {job.report && (
              <a
                target="_blank"
                rel="noreferrer"
                href={"/api/experiments/" + job.id + "/files/summary.json"}
              >
                Открыть сводку JSON
              </a>
            )}
            {sides.map(
              (a) =>
                scene.answers[a] && (
                  <a key={a} href={download(a, "answer.json")}>
                    <Download />
                    {name(a)} · ответ JSON
                  </a>
                ),
            )}
          </div>
        )}
      </section>
    </>
  );
}
