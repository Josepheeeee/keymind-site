import { parseSSEStream, runHttpRequest } from "@ag-ui/client";
import type { Meta } from "./api";
export function stream(
  body: Meta & { turnId: string },
  signal: AbortSignal,
  current: () => boolean,
  step: (text: string) => void,
  receive: (name: string, value: any) => void,
  warn: (message: string) => void,
  stop: () => void,
) {
  let cursor = 0,
    retried = false,
    finished = false;
  function reconnect() {
    if (!current()) return;
    if (!retried) {
      retried = true;
      read();
      return;
    }
    warn("导购服务暂未完成，请重试。");
    stop();
  }
  function read() {
    const request = runHttpRequest("/api/v1/ag-ui/run", {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        Accept: "text/event-stream",
      },
      body: JSON.stringify({ ...body, cursor }),
      signal,
    });
    parseSSEStream(request).subscribe({
      next(event) {
        if (!current()) return;
        cursor++;
        if (event.type === "RUN_ERROR") {
          finished = true;
          warn(event.message);
        }
        if (event.type === "RUN_FINISHED") finished = true;
        if (event.type === "STEP_STARTED")
          step(
            event.stepName === "QueryAgent"
              ? "正在核查全库与官方标价…"
              : "正在检索已审核知识库…",
          );
        if (event.type === "CUSTOM") {
          const metadata = event as Partial<Meta>;
          if (
            (metadata.criteriaRevision != null &&
              metadata.criteriaRevision !== body.criteriaRevision) ||
            (metadata.viewActionRevision != null &&
              metadata.viewActionRevision !== body.viewActionRevision)
          )
            return;
          receive(event.name, event.value);
        }
      },
      error: reconnect,
      complete: () => (finished ? stop() : reconnect()),
    });
  }
  read();
}
