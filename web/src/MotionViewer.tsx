import { useEffect, useState } from "react";
import type { ComponentProps } from "react";
import { ArrowLeft, ArrowRight, LoaderCircle, Play } from "lucide-react";
import { api, paths } from "./api";
import { Viewer } from "./Viewer";

export type Step = {
  part: string;
  receiver: string | null;
  from: number[];
  to: number[];
  offset: number[];
  offsets?: [number, number, number][];
  status: string;
};
type Plan = {
  order: string[];
  source: "submitted" | "planner" | "diagram" | "none";
  status: string;
  steps: Step[];
};
const reasons: Record<string, string> = {
  final_collision: "Детали пересекаются в конечной позиции.",
  open_mesh: "Незамкнутая сетка. Проверить путь не удалось.",
  not_found: "Не найден путь без пересечений.",
  judge_timeout: "Истекло время проверки пути.",
  single: "Установлена одна деталь.",
  unchecked: "Шаг не проверен",
};

export default function MotionViewer({
  endpoint,
  ...props
}: ComponentProps<typeof Viewer> & { endpoint?: string }) {
  const [state, set] = useState<{
    url: string;
    plan?: Plan;
    error?: string;
    position: number;
    playback: number;
  }>();
  useEffect(() => {
    if (!endpoint) return;
    let live = true;
    api<Plan>(endpoint)
      .then((plan) => {
        if (live) set({ url: endpoint, plan, position: 0, playback: 0 });
      })
      .catch(() => {
        if (live)
          set({
            url: endpoint,
            error: "Не удалось построить шаги по сохранённой геометрии.",
            position: 0,
            playback: 0,
          });
      });
    return () => {
      live = false;
    };
  }, [endpoint]);
  const ready = endpoint && state?.url === endpoint ? state : undefined;
  const plan = ready?.plan;
  const pos = ready?.position ?? 0;
  const step = plan?.steps[pos];
  const move = (position: number) => {
    if (ready && position !== ready.position) set({ ...ready, position, playback: 0 });
  };
  return (
    <>
      {endpoint && (
        <div className="motion">
          {!ready ? (
            <span>
              <LoaderCircle className="spin" size={14} /> Расчёт шагов…
            </span>
          ) : step && plan ? (
            <>
              <div className="row motionRow">
                <button
                  className="square"
                  title="Предыдущий шаг"
                  disabled={!pos}
                  onClick={() => move(pos - 1)}
                >
                  <ArrowLeft />
                </button>
                <select aria-label="Шаг траектории" value={pos} onChange={(e) => move(+e.target.value)}>
                  {plan.steps.map((s, i) => (
                    <option key={s.part} value={i}>
                      Шаг {i + 1} / {plan.steps.length} · {s.part} → {s.receiver ?? "позиция"}
                    </option>
                  ))}
                </select>
                <button
                  className="square"
                  title="Следующий шаг"
                  disabled={pos + 1 >= plan.steps.length}
                  onClick={() => move(pos + 1)}
                >
                  <ArrowRight />
                </button>
                <button
                  className="square"
                  title="Проиграть установку"
                  disabled={!props.geometry.meshes}
                  onClick={() => ready && set({ ...ready, playback: ready.playback + 1 })}
                >
                  <Play />
                </button>
              </div>
              <div className="motionMeta">
                <span>
                  {plan.source === "diagram"
                    ? "Схема установки · вне оценки"
                    : plan.source === "planner"
                      ? "Расчёт Арены · вне оценки"
                      : "Путь решателя"}{" "}
                  · база {plan.order[0]}
                </span>
                <b className={step.status === "sampled_clear" ? "good" : "draftBadge"}>
                  {plan.source === "diagram"
                    ? "Путь не подтверждён"
                    : (reasons[step.status] ?? paths[step.status] ?? step.status)}
                </b>
              </div>
              {step.status === "unchecked" && (
                <small>{reasons[plan.status] ?? paths[plan.status]}</small>
              )}
            </>
          ) : (
            <span>{ready.error ?? (plan && reasons[plan.status]) ?? "Траектория недоступна"}</span>
          )}
        </div>
      )}
      <Viewer {...props} step={step} order={plan?.order} playback={ready?.playback} />
    </>
  );
}
