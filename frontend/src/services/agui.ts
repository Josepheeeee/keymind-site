import { parseSSEStream, runHttpRequest } from "@ag-ui/client";
import type { Message, Proposal, Result } from "../features/catalog/types";
import type { Meta } from "./api";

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
  | { name: "text.delta"; value: string }
  | { name: "clarify"; value: "budget" | "endpoint" | "pick" | string };

type RunRequest = Meta & { turnId: string };
type Subscription = { unsubscribe: () => void };
export type RunStream = (
  body: RunRequest & { cursor: number },
  signal: AbortSignal,
) => {
  subscribe(observer: {
    next: (event: unknown) => void;
    error: (error: unknown) => void;
    complete: () => void;
  }): Subscription;
};

const httpStream: RunStream = (body, signal) =>
  parseSSEStream(
    runHttpRequest("/api/v1/ag-ui/run", {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        Accept: "text/event-stream",
      },
      body: JSON.stringify(body),
      signal,
    }),
  );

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
  let cursor = 0;
  function read(retried: boolean) {
    if (signal.aborted || !current()) return;
    // SDK 用独立订阅读取 HTTP，退出时同时终止底层请求与事件订阅。
    const attempt = new AbortController();
    let subscription: Subscription | undefined;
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
      if (isRecord(error) && error.name === "AbortError") return stop();
      const status = isRecord(error) ? error.status : undefined;
      const clientError =
        typeof status === "number" && status >= 400 && status < 500;
      if (!retried && !clientError) return read(true);
      warn("导购服务暂未完成，请重试。");
      stop();
    }

    function next(event: unknown) {
      if (!active()) return;
      // 游标按服务端发送的事件计数，包含过期补丁和无需展示的事件。
      cursor++;
      if (!isRecord(event)) return;
      if (event.type === "RUN_FINISHED" || event.type === "RUN_ERROR") {
        close();
        if (event.type === "RUN_ERROR")
          warn(
            typeof event.message === "string"
              ? event.message
              : "导购服务暂未完成，请重试。",
          );
        stop();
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
    if (attempt.signal.aborted) subscription.unsubscribe();
  }
  read(false);
}
