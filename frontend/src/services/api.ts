import type {
  Category,
  FeatureFlags,
  KnowledgeCard,
} from "../features/catalog/types";

export const id = () => crypto.randomUUID();
export type Meta = {
  requestId: string;
  criteriaRevision: number;
  viewActionRevision: number;
};

export class ApiError extends Error {
  status?: number;
  code?: string;

  constructor(message: string, status?: number, code?: string) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.code = code;
  }
}

async function httpError(response: Response) {
  const text = await response.text();
  let payload: unknown;
  try {
    payload = JSON.parse(text);
  } catch {
    payload = text;
  }
  const detail =
    payload && typeof payload === "object"
      ? (payload as Record<string, unknown>)
      : {};
  const message = [detail.detail, detail.message, detail.error, payload].find(
    (value): value is string => typeof value === "string" && !!value.trim(),
  );
  return new ApiError(
    message ?? (response.statusText || `请求未完成 (HTTP ${response.status})`),
    response.status,
    typeof detail.code === "string" ? detail.code : undefined,
  );
}

function checkEnvelope(data: unknown, envelope: Meta, strict: boolean) {
  if (!data || typeof data !== "object") throw new ApiError("响应格式错误");
  for (const [key, expected] of Object.entries(envelope)) {
    const value = (data as Record<string, unknown>)[key];
    if ((strict || value !== undefined) && value !== expected)
      throw new ApiError("请求版本不一致");
  }
}

export function api(meta: () => Meta) {
  return async function post<T = any>(
    path: string,
    body: object,
    signal?: AbortSignal,
    timeoutMs = 30_000,
  ): Promise<T> {
    const envelope = meta();
    const timeout = new AbortController();
    const combined = signal
      ? AbortSignal.any([signal, timeout.signal])
      : timeout.signal;
    const timer = setTimeout(
      () => timeout.abort(new ApiError("请求超时", undefined, "TIMEOUT")),
      timeoutMs,
    );
    try {
      const response = await fetch("/api/v1/" + path, {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          "X-Request-Id": envelope.requestId,
        },
        body: JSON.stringify({ ...body, ...envelope }),
        signal: combined,
        keepalive: path.endsWith("/cancel"),
      });
      if (!response.ok) throw await httpError(response);
      const data: unknown = await response.json();
      checkEnvelope(data, envelope, false);
      return data as T;
    } finally {
      clearTimeout(timer);
    }
  };
}

export async function postStream<T>(
  path: string,
  body: object,
  envelope: Meta,
  signal: AbortSignal,
  receive: (snapshot: T) => void,
) {
  for await (const { event, data } of eventFrames(
    path,
    { ...body, ...envelope },
    signal,
  )) {
    if (event === "done") return;
    if (event !== "snapshot") continue;
    let snapshot: unknown;
    try {
      snapshot = JSON.parse(data);
    } catch {
      throw new ApiError("预览流数据格式错误");
    }
    checkEnvelope(snapshot, envelope, true);
    receive(snapshot as T);
  }
}

// 预览和 AG-UI 共用字节解码和取消路径。保留 SSE id，供导购断线续读时去重。
export async function* eventFrames(
  path: string,
  body: Meta,
  signal: AbortSignal,
) {
  const response = await fetch("/api/v1/" + path, {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      "X-Request-Id": body.requestId,
      Accept: "text/event-stream",
    },
    body: JSON.stringify(body),
    signal,
  });
  if (!response.ok) throw await httpError(response);
  const label = path === "ag-ui/run" ? "导购流" : "预览流";
  if (!response.body) throw new ApiError(label + "为空");
  const reader = response.body.pipeThrough(new TextDecoderStream()).getReader();
  const cancel = () => reader.cancel().catch(() => {});
  signal.addEventListener("abort", cancel, { once: true });
  let buffer = "";
  try {
    while (!signal.aborted) {
      const { done, value } = await reader.read();
      if (signal.aborted) return;
      if (done) throw new ApiError(label + "提前结束");
      buffer += value;
      const frames = buffer.split(/\r?\n\r?\n/);
      buffer = frames.pop()!;
      for (const frame of frames) {
        if (signal.aborted) return;
        const lines = frame.split(/\r?\n/);
        const event = lines
          .find((line) => line.startsWith("event:"))
          ?.slice(6)
          .trim();
        const id = lines
          .find((line) => line.startsWith("id:"))
          ?.slice(3)
          .trim();
        const payload = lines.filter((line) => line.startsWith("data:"));
        if (!event && !payload.length) continue;
        yield {
          id: id && /^\d+$/.test(id) ? Number(id) : undefined,
          event,
          data: payload.map((line) => line.slice(5)).join("\n"),
        };
      }
    }
  } finally {
    // 已经关闭的流可能拒绝取消，保留原始的完成结果或解析错误。
    signal.removeEventListener("abort", cancel);
    await cancel();
    reader.releaseLock();
  }
}

export async function features(signal?: AbortSignal): Promise<FeatureFlags> {
  const response = await fetch("/api/v1/features", {
    headers: { "X-Request-Id": id() },
    signal,
  });
  if (!response.ok) throw await httpError(response);
  return response.json();
}

const lookups = new Map<string, { card: KnowledgeCard; expires: number }>();

export async function lookupKnowledge(
  term: string,
  category: Category,
  signal?: AbortSignal,
): Promise<KnowledgeCard> {
  signal?.throwIfAborted();
  const query = term.trim();
  if (!query || Array.from(query).length > 80)
    throw new ApiError("请使用 1 至 80 字的规格名称。");
  const key = new URLSearchParams({ term: query, category }).toString();
  const cached = lookups.get(key);
  if (cached && cached.expires > Date.now()) return cached.card;

  const response = await fetch("/api/v1/knowledge/lookup?" + key, {
    headers: { "X-Request-Id": id() },
    signal,
  });
  if (!response.ok) throw await httpError(response);
  const card: KnowledgeCard = await response.json();
  signal?.throwIfAborted();
  if (
    typeof card?.query !== "string" ||
    !["ok", "empty"].includes(card.status) ||
    !Array.isArray(card.items) ||
    card.items.some(
      (item) =>
        typeof item?.title !== "string" ||
        typeof item.summary !== "string" ||
        typeof item.sourceId !== "string" ||
        typeof item.passageId !== "string",
    )
  )
    throw new ApiError("规格知识格式错误");
  const now = Date.now();
  for (const [id, cached] of lookups) {
    if (cached.expires <= now) lookups.delete(id);
  }
  lookups.set(key, { card, expires: now + 10_000 });
  return card;
}

export type Evidence = { summary: string; claimIds: string[]; body?: string };
type ReferenceRequest = {
  controller: AbortController;
  promise: Promise<Evidence | null>;
  consumers: number;
};
const references = new Map<string, { evidence: Evidence; expires: number }>();
const pending = new Map<string, ReferenceRequest>();

async function loadReference(
  key: string,
  fetcher: typeof fetch,
  signal: AbortSignal,
) {
  const response = await fetcher("/api/v1/knowledge/reference?" + key, {
    headers: { "X-Request-Id": id() },
    signal,
  });
  if (!response.ok) return null;
  const evidence: Evidence = await response.json();
  signal.throwIfAborted();
  if (
    typeof evidence?.summary !== "string" ||
    ("body" in evidence && typeof evidence.body !== "string") ||
    !Array.isArray(evidence.claimIds)
  )
    throw new ApiError("知识出处格式错误");
  const now = Date.now();
  for (const [id, cached] of references) {
    if (cached.expires <= now) references.delete(id);
  }
  references.set(key, { evidence, expires: now + 10_000 });
  return evidence;
}

export async function getKnowledgeReference(
  sourceId: string,
  passageId: string,
  {
    signal,
    force,
    fetcher = fetch,
  }: {
    signal?: AbortSignal;
    force?: boolean;
    fetcher?: typeof fetch;
  } = {},
): Promise<Evidence | null> {
  signal?.throwIfAborted();
  const key = new URLSearchParams({ sourceId, passageId }).toString();
  const cached = references.get(key);
  if (!force && cached && cached.expires > Date.now()) return cached.evidence;
  // 强制回查后，即使断网也不再复用可能已撤销的旧摘要。
  references.delete(key);
  let request = pending.get(key);
  if (!request) {
    const controller = new AbortController();
    const promise = loadReference(key, fetcher, controller.signal).finally(
      () => {
        if (!controller.signal.aborted) pending.delete(key);
      },
    );
    request = { controller, promise, consumers: 0 };
    pending.set(key, request);
  }

  // 同一出处可能在多条消息中展示，只有最后一个使用者退出才取消共享请求。
  const shared = request;
  shared.consumers++;
  if (!signal) return shared.promise;
  return new Promise((resolve, reject) => {
    function abort() {
      if (--shared.consumers === 0 && pending.get(key) === shared) {
        pending.delete(key);
        shared.controller.abort();
      }
      reject(signal?.reason);
    }
    signal.addEventListener("abort", abort, { once: true });
    shared.promise
      .then(resolve, reject)
      .finally(() => signal.removeEventListener("abort", abort));
  });
}
