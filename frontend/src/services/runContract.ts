type Extensions = { memoryLedger?: unknown; previewHandover?: unknown };
type StrictFields = Record<string, unknown> | undefined;

// 仅在同源服务明确拒绝扩展时降级。禁止先试提一轮再去掉字段重发。
async function discover(): Promise<StrictFields> {
  try {
    const response = await fetch("/openapi.json", {
      headers: { "X-Request-Id": crypto.randomUUID() },
      signal: AbortSignal.timeout(1500),
    });
    if (!response.ok) return;
    const turn = (await response.json())?.components?.schemas?.Turn;
    if (turn?.additionalProperties === false && turn.properties?.turnId)
      return turn.properties;
  } catch {
    // 部分部署不公开 OpenAPI 文档，沿用新契约。
  }
}

let fields: Promise<StrictFields> | undefined;
export async function supportedRunFields<T extends Extensions>(body: T) {
  const supported = await (fields ??= discover());
  if (!supported) return body;
  const payload = { ...body };
  if (!Object.hasOwn(supported, "memoryLedger")) delete payload.memoryLedger;
  if (!Object.hasOwn(supported, "previewHandover"))
    delete payload.previewHandover;
  return payload;
}
