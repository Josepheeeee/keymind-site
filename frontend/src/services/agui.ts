import { isRelaxationOption } from "../features/catalog/relaxation.ts";
import { eventFrames, type Meta } from "./api.ts";
import { supportedRunFields } from "./runContract.ts";
import { traceStore } from "../app/traceStore.ts";
import { transientStore } from "../app/transientStore.ts";
import type {
  MemoryLedger,
  Message,
  PreviewHandover,
  Proposal,
  RelaxationOption,
  Result,
} from "../features/catalog/types";

type Reference = NonNullable<Message["refs"]>[number];
export type AguiCustomEvent =
  | { name: "ui.patch"; value: Result }
  | {
      name: "ui.propose";
      value:
        | Proposal
        | { action: "select" | "replace"; versionId: string }
        | Record<string, unknown>;
    }
  | { name: "evidence.refs"; value: { refs: Reference[] } }
  | { name: "relaxation.options"; value: RelaxationOption[] }
  | { name: "memory.ledger"; value: unknown }
  | { name: "text.delta"; value: string }
  | { name: "clarify"; value: "budget" | "endpoint" | "pick" | string };

type RunRequest = Meta & {
  turnId: string;
  memoryLedger?: MemoryLedger;
  previewHandover?: PreviewHandover;
};
type Subscription = { unsubscribe: () => void };
export type RunStream = (
  body: RunRequest & { cursor: number },
  signal: AbortSignal,
) => {
  subscribe(observer: {
    next: (event: unknown, id?: number) => void;
    error: (error: unknown) => void;
    complete: () => void;
  }): Subscription | void;
};

// parseSSEStream 会丢弃 SSE id。直接消费共用的帧读取器也避免断线后
// SDK 重复取消出错的 reader，导致未处理的 Promise 拒绝。
const httpStream: RunStream = (body, signal) => ({
  subscribe(observer) {
    async function read() {
      for await (const { id, data } of eventFrames("ag-ui/run", body, signal)) {
        if (data) observer.next(JSON.parse(data), id);
      }
    }
    void read().catch(observer.error);
  },
});

const steps = new Map([
  ["QueryAgent", "正在核查全库与官方标价…"],
  ["RAGAgent", "正在检索已审核知识库…"],
]);

function isRecord(value: unknown): value is Record<string, unknown> {
  return !!value && typeof value === "object" && !Array.isArray(value);
}

function isResult(value: unknown): value is Result {
  return (
    isRecord(value) &&
    isRecord(value.criteria) &&
    Array.isArray(value.items) &&
    value.items.every(
      (item) => isRecord(item) && typeof item.versionId === "string",
    )
  );
}

export function isProposal(value: unknown): value is Proposal {
  return (
    isResult(value) &&
    "confirm" in value &&
    isRecord(value.confirm) &&
    typeof value.confirm.old === "string" &&
    typeof value.confirm.new === "string" &&
    isRecord(value.confirm.difference)
  );
}

function isReference(value: unknown): value is Reference {
  return (
    isRecord(value) &&
    typeof value.sourceId === "string" &&
    typeof value.passageId === "string" &&
    typeof value.summary === "string"
  );
}

function customEvent({
  name,
  value,
}: Record<string, unknown>): AguiCustomEvent | undefined {
  switch (name) {
    case "memory.ledger":
      if (isRecord(value)) return { name, value };
      break;
    case "relaxation.options": {
      const options = isRecord(value)
        ? (value.relaxationOptions ?? value.options)
        : value;
      if (Array.isArray(options) && options.every(isRelaxationOption))
        return { name, value: options };
      break;
    }
    case "ui.patch":
      if (isResult(value)) return { name, value };
      break;
    case "ui.propose":
      if (isRecord(value)) return { name, value };
      break;
    case "evidence.refs":
      if (
        isRecord(value) &&
        Array.isArray(value.refs) &&
        value.refs.every(isReference)
      )
        return { name, value: { refs: value.refs } };
      break;
    case "text.delta":
    case "clarify":
      if (typeof value === "string") return { name, value };
  }
}

export function stream(
  body: RunRequest,
  signal: AbortSignal,
  current: () => boolean,
  step: (text: string) => void,
  receive: (event: AguiCustomEvent) => void,
  warn: (message: string) => void,
  stop: () => void,
  runStream: RunStream = httpStream,
) {
  if (signal.aborted || !current()) return;
  traceStore.start(body.turnId);
  transientStore.cursor.reset();
  let cursor = 0;
  let retries = 0;

  function cancelTrace() {
    if (traceStore.getSnapshot()?.runId === body.turnId) traceStore.reset();
  }
  signal.addEventListener("abort", cancelTrace, { once: true });
  function finish() {
    signal.removeEventListener("abort", cancelTrace);
    stop();
  }
  function retryLater() {
    const delay = 250 * 2 ** retries++ * (0.8 + 0.4 * Math.random());
    const clear = () => clearTimeout(timer);
    const timer = setTimeout(() => {
      signal.removeEventListener("abort", clear);
      read();
    }, delay);
    signal.addEventListener("abort", clear, { once: true });
  }
  function read() {
    if (signal.aborted || !current()) return;
    // 退出时同时终止底层请求与适配器的独立订阅。
    const attempt = new AbortController();
    let subscription: Subscription | void;
    function close() {
      if (attempt.signal.aborted) return;
      signal.removeEventListener("abort", close);
      attempt.abort();
      subscription?.unsubscribe();
    }

    function active() {
      if (attempt.signal.aborted) return false;
      if (signal.aborted || !current()) close();
      return !attempt.signal.aborted;
    }

    function disconnected(error?: unknown) {
      if (!active()) return;
      close();
      if (isRecord(error) && error.name === "AbortError") {
        cancelTrace();
        return finish();
      }
      const status = isRecord(error) ? error.status : undefined;
      const clientError =
        typeof status === "number" && status >= 400 && status < 500;
      // 明确的 5xx 或适配器正常结束可立即续读一次。真实断线按指数退避，
      // 每轮最多重试三次。恢复后仍沿用原 turnId、requestId 和已消费游标。
      if (
        !clientError &&
        retries === 0 &&
        (error === undefined || typeof status === "number")
      ) {
        retries++;
        return read();
      }
      if (!clientError && error !== undefined && retries < 3)
        return retryLater();
      traceStore.consume({ type: "RUN_ERROR" });
      warn("导购服务暂未完成，请重试。");
      finish();
    }

    function next(event: unknown, id?: number) {
      if (!active()) return;
      // 游标按服务端发送的事件计数，包含过期补丁和无需展示的事件。
      if (id !== undefined) {
        if (id <= cursor) return;
        if (id !== cursor + 1) return disconnected(new Error("事件序号不连续"));
      }
      transientStore.cursor.set(++cursor);
      if (!isRecord(event)) return;
      if (event.type !== "CUSTOM") traceStore.consume(event);
      if (event.type === "RUN_FINISHED" || event.type === "RUN_ERROR") {
        close();
        if (
          event.type === "RUN_FINISHED" &&
          isRecord(event.result) &&
          isRecord(event.result.memoryLedger)
        )
          receive({ name: "memory.ledger", value: event.result.memoryLedger });
        if (event.type === "RUN_ERROR")
          warn(
            typeof event.message === "string"
              ? event.message
              : "导购服务暂未完成，请重试。",
          );
        finish();
        return;
      }
      if (event.type === "STEP_STARTED")
        step(steps.get(String(event.stepName)) ?? "正在处理导购请求…");
      if (event.type === "CUSTOM") {
        // 修改界面的事件必须带齐双修订号。撤销重放的空引用可以没有修订号。
        const requiresRevisions =
          event.name === "ui.patch" || event.name === "ui.propose";
        if (
          ((requiresRevisions || event.criteriaRevision !== undefined) &&
            event.criteriaRevision !== body.criteriaRevision) ||
          ((requiresRevisions || event.viewActionRevision !== undefined) &&
            event.viewActionRevision !== body.viewActionRevision)
        )
          return;
        const custom = customEvent(event);
        if (custom || event.name === "trace.step") traceStore.consume(event);
        if (custom) receive(custom);
      }
      if (!current()) close();
    }

    signal.addEventListener("abort", close, { once: true });
    try {
      subscription = runStream({ ...body, cursor }, attempt.signal).subscribe({
        next,
        error: disconnected,
        complete: () => disconnected(),
      });
    } catch (error) {
      disconnected(error);
      return;
    }
    // 注入的流可以在 subscribe 返回之前同步结束。
    if (attempt.signal.aborted) subscription?.unsubscribe();
  }
  // 旧版 FastAPI 拒绝额外字段。首次带扩展时先确定请求形状，重连复用同一份。
  if (runStream === httpStream && (body.memoryLedger || body.previewHandover)) {
    void supportedRunFields(body).then((payload) => {
      body = payload;
      read();
    });
  } else read();
}
