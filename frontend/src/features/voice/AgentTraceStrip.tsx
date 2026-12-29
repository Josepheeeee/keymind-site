import { useSyncExternalStore } from "react";
import { traceStore } from "../../app/traceStore";

const statusText = {
  running: "进行中",
  finished: "已完成",
  error: "未完成",
  degraded: "已降级",
  rejected: "已拒绝",
};
const duration = (ms?: number) => (ms === undefined ? "" : " · " + ms + " ms");

export function AgentTraceStrip() {
  const { subscribe, getSnapshot } = traceStore;
  const trace = useSyncExternalStore(subscribe, getSnapshot, getSnapshot);
  if (!trace) return null;
  const evidence = new Set([
    ...trace.evidenceIds,
    ...trace.steps.flatMap((step) => step.evidenceIds),
  ]);
  const status = statusText[trace.status] + duration(trace.durationMs);
  const counts =
    "已核对 " +
    evidence.size +
    " 条证据 · " +
    trace.versionIds.length +
    " 个版本";
  return (
    <details key={trace.runId} className="agent-trace">
      <summary aria-label="导购执行轨迹" title={status + " · " + counts}>
        轨迹<span> · {statusText[trace.status]}</span>
      </summary>
      <div className="trace-panel" tabIndex={0}>
        <strong>{status}</strong>
        <p>{counts}</p>
        <ol>
          {trace.steps.map((step) => (
            <li key={step.stepId}>
              <b>{step.name}</b>
              <span>
                {statusText[step.status]}
                {duration(step.durationMs)}
              </span>
              {step.detail && <p>{step.detail}</p>}
              {!!step.evidenceIds.length && (
                <p>证据 · {step.evidenceIds.join("、")}</p>
              )}
            </li>
          ))}
        </ol>
      </div>
    </details>
  );
}
