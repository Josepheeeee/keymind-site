import type { Criteria } from "./types";
export const money = (fen: number | null) =>
  fen == null
    ? "待核价"
    : "¥" + (fen / 100).toLocaleString("zh-CN", { maximumFractionDigits: 2 });
export const groups = {
  keyboard: {
    layout: "配列",
    switchName: "轴体",
    wireless: "无线",
    numpad: "独立数字区",
    quiet: "静音轴",
    colorFamily: "色系",
  },
  keycap: {
    material: "材质",
    colorFamily: "色系",
    name: "套装",
    coverage: "键位覆盖",
  },
  switch: {
    packSize: "每包颗数",
    units: "需要包数",
    quiet: "静音轴",
    switchName: "轴体",
  },
};
export const label = (value: unknown) =>
  value == null
    ? "未知"
    : typeof value === "boolean"
      ? value
        ? "有"
        : "无"
      : String(value);
export const fields: Record<string, string> = {
  minFen: "最低",
  maxFen: "最高",
  wireless: "连接",
  quiet: "静音轴",
  numpad: "数字区",
  material: "材质",
  layout: "配列",
  requiredQty: "颗数",
  preference: "优先",
  colors: "色系",
  equalPriorityGroups: "并列",
};
export const values: Record<string, string> = {
  must: "必须无线",
  wired_only: "仅有线",
  true: "有",
  false: "无",
  price: "便宜",
  price_desc: "高价",
  quiet: "安静",
  "quiet,price": "安静与便宜",
  "price,quiet": "便宜与安静",
};

export function valid(criteria: Criteria) {
  const { minFen = 0, maxFen = 100000000, requiredQty = 1 } = criteria;
  return (
    (minFen ?? 0) <= (maxFen ?? 100000000) &&
    [minFen, maxFen].every(
      (value) =>
        value == null ||
        (Number.isInteger(value) && value >= 0 && value <= 100000000),
    ) &&
    Number.isInteger(requiredQty) &&
    requiredQty >= 1 &&
    requiredQty <= 10000
  );
}
export function describe(key: string, value: unknown) {
  return (
    fields[key] +
    " " +
    (key.endsWith("Fen")
      ? money(Number(value))
      : values[String(value)] || String(value))
  );
}
export function activeFields(criteria: Criteria) {
  return Object.entries(criteria).filter(
    ([key, value]) =>
      value != null && String(value) && !(key === "requiredQty" && value === 1),
  );
}
export function clearField(field: string): Criteria {
  if (field === "requiredQty") return { requiredQty: 1 };
  if (field === "colors" || field === "equalPriorityGroups")
    return { [field]: [] };
  return { [field]: null };
}
