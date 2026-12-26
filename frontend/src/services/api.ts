export const id = () => crypto.randomUUID();
export type Meta = {
  requestId: string;
  criteriaRevision: number;
  viewActionRevision: number;
};
export function api(meta: () => Meta) {
  return async function post(path: string, body: object, signal?: AbortSignal) {
    const envelope = meta();
    const response = await fetch("/api/v1/" + path, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ ...envelope, ...body }),
      signal,
      keepalive: path.endsWith("/cancel"),
    });
    if (!response.ok) throw Error("请求未完成");
    const data = await response.json();
    if (
      Object.entries(envelope).some(
        ([field, value]) => data[field] !== undefined && data[field] !== value,
      )
    )
      throw Error("请求版本不一致");
    return data;
  };
}
export async function postStream<T>(
  path: string,
  body: object,
  envelope: Meta,
  signal: AbortSignal,
  receive: (snapshot: T) => void,
) {
  const response = await fetch("/api/v1/" + path, {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      Accept: "text/event-stream",
    },
    body: JSON.stringify({ ...body, ...envelope }),
    signal,
  });
  if (!response.ok || !response.body) throw Error("请求未完成");
  const reader = response.body.pipeThrough(new TextDecoderStream()).getReader();
  let buffer = "";
  try {
    while (!signal.aborted) {
      const { done, value } = await reader.read();
      if (done) throw Error("预览流提前结束");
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
        if (event === "done") return;
        if (event !== "snapshot") continue;
        const data = JSON.parse(
          lines
            .filter((line) => line.startsWith("data:"))
            .map((line) => line.slice(5))
            .join("\n"),
        );
        if (
          Object.entries(envelope).some(
            ([field, value]) => data[field] !== value,
          )
        )
          throw Error("请求版本不一致");
        receive(data);
      }
    }
  } finally {
    await reader.cancel();
  }
}
export async function features() {
  const response = await fetch("/api/v1/features");
  if (!response.ok) throw Error("功能读取失败");
  return response.json();
}
