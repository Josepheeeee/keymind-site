import type { Mode } from "../features/catalog/types";
export const id = () => crypto.randomUUID();
export type Meta = {
  mode: Mode;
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
export async function features() {
  const response = await fetch("/api/v1/features");
  if (!response.ok) throw Error("功能读取失败");
  return response.json();
}
