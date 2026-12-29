import { channel } from "./transientStore.ts";

type Status = "running" | "finished" | "error";
type StepStatus = Status | "degraded" | "rejected";
export type TraceStep = {
  stepId: string;
  name: string;
  status: StepStatus;
  durationMs?: number;
  detail: string;
  evidenceIds: string[];
};
type Trace = {
  runId: string;
  status: Status;
  durationMs?: number;
  steps: TraceStep[];
  evidenceIds: string[];
  versionIds: string[];
};
type Frame = Record<string, unknown>;
const label = (value: unknown) =>
  typeof value === "string" ? value.slice(0, 160) : "";
const ids = (values: unknown) =>
  Array.isArray(values)
    ? [...new Set(values.map(label).filter(Boolean))].slice(0, 64)
    : [];
const elapsed = (duration: unknown, fallback: number) =>
  Math.round(
    typeof duration === "number" && Number.isFinite(duration) && duration >= 0
      ? duration
      : Math.max(0, fallback),
  );

function stepStatus(value: unknown): StepStatus | undefined {
  switch (value) {
    case "degraded":
    case "rejected":
    case "error":
      return value;
    case "failed":
      return "error";
    case "started":
    case "running":
      return "running";
    case "completed":
    case "success":
    case "done":
    case "finished":
      return "finished";
  }
}

// 仅保留当前运行。步骤没有 ID 的旧协议按名称配对，重复调用同一工具仍分开计时。
export function createTraceStore(now = () => performance.now()) {
  const state = channel<Trace | null>(null);
  const starts = new Map<string, number>();
  let began = 0,
    seq = 0;
  function reset() {
    starts.clear();
    seq = 0;
    state.reset();
  }
  function start(runId: string) {
    starts.clear();
    seq = 0;
    began = now();
    state.set({
      runId,
      status: "running",
      steps: [],
      evidenceIds: [],
      versionIds: [],
    });
  }
  function updateStep(trace: Trace, value: Frame, status: StepStatus) {
    const name = label(value.stepName) || label(value.name);
    const id = label(value.stepId);
    if (!name && !id) return;
    // 标准事件可能只含名称，trace.step 再补充正式编号、证据和服务端耗时。
    const sameName = trace.steps.findLast((item) => item.name === name);
    let previous = id
      ? trace.steps.find((item) => item.stepId === id)
      : undefined;
    if (
      !previous &&
      sameName &&
      ((id &&
        sameName.stepId.startsWith("local:") &&
        (sameName.status === "running" || status !== "running")) ||
        (!id && status !== "running"))
    )
      previous = sameName;
    if (!id && previous && previous.status !== "running") return;
    const stepId = id || previous?.stepId || "local:" + ++seq;
    const time = now();
    if (previous?.stepId !== stepId) {
      starts.set(
        stepId,
        previous ? (starts.get(previous.stepId) ?? time) : time,
      );
      if (previous) starts.delete(previous.stepId);
    }
    const step: TraceStep = {
      stepId,
      name: name || previous?.name || stepId,
      status,
      durationMs:
        status === "running" && value.durationMs === undefined
          ? undefined
          : elapsed(value.durationMs, time - (starts.get(stepId) ?? time)),
      detail: label(value.detail) || previous?.detail || "",
      evidenceIds:
        value.evidenceIds === undefined
          ? (previous?.evidenceIds ?? [])
          : ids(value.evidenceIds),
    };
    const steps = previous
      ? trace.steps.map((item) => (item === previous ? step : item))
      : [...trace.steps, step];
    if (steps.length > 24) starts.delete(steps.shift()!.stepId);
    state.set({ ...trace, steps });
  }
  function consume(event: Frame) {
    const trace = state.getSnapshot();
    if (event.type === "RUN_STARTED")
      return start(label(event.runId) || trace?.runId || "");
    if (!trace || trace.status !== "running") return;
    switch (event.type) {
      case "RUN_FINISHED":
      case "RUN_ERROR": {
        const status: Status =
          event.type === "RUN_ERROR" ? "error" : "finished";
        const time = now();
        const steps = trace.steps.map((step) =>
          step.status !== "running"
            ? step
            : {
                ...step,
                status,
                durationMs: elapsed(
                  undefined,
                  time - (starts.get(step.stepId) ?? time),
                ),
              },
        );
        state.set({
          ...trace,
          steps,
          status,
          durationMs: elapsed(event.durationMs, time - began),
        });
        return;
      }
      case "STEP_STARTED":
      case "STEP_FINISHED":
        return updateStep(
          trace,
          event,
          event.type === "STEP_STARTED" ? "running" : "finished",
        );
      case "CUSTOM": {
        const value = event.value as Frame | undefined;
        if (!value) return;
        if (event.name === "trace.step") {
          const phase = stepStatus(value.status);
          if (phase) updateStep(trace, value, phase);
        } else if (
          event.name === "evidence.refs" &&
          Array.isArray(value.refs)
        ) {
          state.set({
            ...trace,
            evidenceIds: value.refs.length
              ? ids([
                  ...trace.evidenceIds,
                  ...value.refs.map((ref) => ref?.passageId),
                ])
              : [],
          });
        } else if (event.name === "ui.patch" && Array.isArray(value.items)) {
          state.set({
            ...trace,
            versionIds: ids(value.items.map((item) => item?.versionId)),
          });
        }
      }
    }
  }
  return {
    subscribe: state.subscribe,
    getSnapshot: state.getSnapshot,
    reset,
    start,
    consume,
  };
}

export const traceStore = createTraceStore();
