// TEMP_TEST_ONLY: 上线前随录音回听抽屉移除。
export type VoiceTrace = {
  traceId: string;
  createdAt: string;
  durationMs: number;
  status: "completed" | "cancelled" | "error" | "recording";
  provider: string;
  model: string;
  transcript: string;
  criteriaSummary: string;
  hasAudio: boolean;
};

const endpoint = "/api/v1/dev/voice-traces";
const traceIdPattern = /^[a-f0-9]{32}$/i;

function traceUrl(traceId: string) {
  if (!traceIdPattern.test(traceId)) throw Error("录音编号无效");
  return endpoint + "/" + traceId;
}

export function audioUrl(traceId: string) {
  return traceUrl(traceId) + "/audio";
}

export async function listTraces(signal?: AbortSignal): Promise<VoiceTrace[]> {
  const result = await fetch(endpoint, { cache: "no-store", signal });
  if (!result.ok) throw Error("读取录音失败");
  const { items } = await result.json();
  if (
    !Array.isArray(items) ||
    items.some(
      (item) =>
        !traceIdPattern.test(item?.traceId) ||
        !Number.isFinite(Date.parse(item.createdAt)),
    )
  )
    throw Error("录音列表无效");
  return items;
}

export async function deleteTraces(traceId: string | null) {
  const url = traceId === null ? endpoint : traceUrl(traceId);
  const result = await fetch(url, { method: "DELETE" });
  if (result.status === 409) return "有录音正在进行，请结束录音后再试。";
  if (!result.ok) throw Error("删除录音失败");
}
