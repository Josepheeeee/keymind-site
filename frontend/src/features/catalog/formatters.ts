import type { CoreSpec, Criteria, Item, SpecChip } from "./types";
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
  switchType: "轴体类型",
  caseMaterial: "外壳材质",
  mountStructure: "结构",
  connectivity: "连接细分",
  hasKnob: "旋钮",
  hasScreen: "小屏",
  hasAudio: "仅看有实录", // TEMP_TEST_ONLY
};
type ChoiceField =
  "switchType" | "caseMaterial" | "mountStructure" | "connectivity";
export const v3Options = {
  switchType: {
    linear: "线性轴",
    tactile: "段落轴",
    clicky: "有声段落轴",
    magnetic: "磁轴",
    low_profile: "矮轴",
  },
  caseMaterial: {
    aluminum: "铝合金",
    plastic: "塑料",
    pc: "PC",
    acrylic: "亚克力",
    wood: "木质",
  },
  mountStructure: {
    gasket: "Gasket",
    top: "Top 结构",
    tray: "船壳",
    leaf_spring: "板簧",
  },
  connectivity: {
    wired_only: "仅有线",
    dual_mode: "双模",
    tri_mode: "三模",
    wireless: "无线（含蓝牙）",
  },
} satisfies { [K in ChoiceField]: Record<NonNullable<Criteria[K]>, string> };
export const caseChips: Record<string, string> = {
  aluminum: "铝壳",
  plastic: "塑料壳",
  pc: "PC壳",
  acrylic: "亚克力壳",
  wood: "木壳",
};
export const values: Record<string, string> = {
  must: "必须无线",
  ...v3Options.switchType,
  ...v3Options.caseMaterial,
  ...v3Options.mountStructure,
  ...v3Options.connectivity,
  true: "有",
  false: "无",
  price: "便宜",
  price_desc: "高价",
  quiet: "安静",
  "quiet,price": "安静与便宜",
  "price,quiet": "便宜与安静",
};

export function priceBasisLabel(item: Item): string {
  if ((item.subtotalFen ?? item.priceMinFen ?? item.priceFen) == null)
    return "待核价";
  if (item.priceBasis === "video_estimate") return "视频参考";
  if (
    item.priceBasis === "official_verified" ||
    item.source === "website" ||
    item.source === "flagship"
  )
    return "官方核价";
  return "待核价";
}

export function formatPriceRange(item: Item): string {
  const low = item.subtotalFen ?? item.priceMinFen ?? item.priceFen;
  const high = item.priceMaxFen;
  if (low == null || item.priceBasis === "unknown") return "待核价";
  const prefix = item.priceBasis === "video_estimate" ? "约 " : "";
  const suffix =
    high === null ? " 起" : high != null && high > low ? "–" + money(high) : "";
  return prefix + money(low) + suffix;
}

const specFields: Record<string, ChoiceField> = {
  case_material: "caseMaterial",
  mount_structure: "mountStructure",
  connectivity: "connectivity",
  switch_type: "switchType",
};

const positiveSpecs: Record<string, { label: string; filter?: Criteria }> = {
  has_knob: { label: fields.hasKnob, filter: { hasKnob: true } },
  has_screen: { label: fields.hasScreen, filter: { hasScreen: true } },
  quiet_flag: { label: fields.quiet, filter: { quiet: true } },
  has_numpad: { label: fields.numpad, filter: { numpad: true } },
  hotswap: { label: "热插拔" },
};

export function formatCoreSpec(key: string, spec: CoreSpec): string {
  const { value, unknown, unit } = spec;
  if (unknown || value == null || value === "") return "未知";
  if (typeof value === "boolean") return label(value);
  if (typeof value === "number") {
    if (key === "price_fen") return money(value);
    if (key === "layout_pct") return value > 100 ? value + " 键" : value + "%";
    return String(value) + (unit ? (unit === "°" ? "" : " ") + unit : "");
  }
  if (specFields[key]) return values[value] ?? value;
  if (key === "plate_material") {
    if (value === "aluminum") return "铝";
    if (value === "brass") return "黄铜";
    return value.toUpperCase();
  }
  if (key === "keycap_material") return value.toUpperCase();
  if (key === "keycap_profile")
    return value === "cherry" ? "Cherry 原厂" : value.toUpperCase();
  return value;
}

// 只从台账中有证据的字段生成标签，3D 模型的推断值不能作为商品事实。
export function specChips(item: Item): SpecChip[] {
  const chips: SpecChip[] = [];
  for (const key of [
    "layout_pct",
    "case_material",
    "mount_structure",
    "connectivity",
    "switch_type",
    "has_knob",
    "has_screen",
    "quiet_flag",
    "battery_mah",
    "has_numpad",
    "hotswap",
    "keycap_material",
    "keycap_profile",
    "polling_rate_hz",
    "plate_material",
    "actuation_force_gf",
    "total_travel_mm",
    "front_height_mm",
    "weight_g",
    "typing_angle_deg",
  ]) {
    if (chips.length === 5) break;
    const spec = item.coreSpecs?.[key];
    if (!spec || spec.unknown || spec.value == null) continue;
    const { value } = spec;
    if (typeof value === "boolean") {
      if (value && positiveSpecs[key])
        chips.push({ key, ...positiveSpecs[key] });
      continue;
    }
    let text = formatCoreSpec(key, spec);
    if (text === "未知") continue;
    let filter: Criteria | undefined;
    const field = specFields[key];
    if (field) {
      if (typeof value !== "string" || !Object.hasOwn(v3Options[field], value))
        continue;
      filter = { [field]: value };
      if (field === "caseMaterial") text = caseChips[value];
      if (value === "wireless") text = "无线";
    } else if (key === "layout_pct" && typeof value === "number") {
      // 101 / 104 / 108 键按接口约定归为全尺寸，标签与筛选范围保持一致。
      if (value > 100) text = "100%";
      filter = { layout: text };
    } else if (key === "keycap_material") text += " 键帽";
    else if (key === "plate_material") text += " 定位板";
    else if (key === "front_height_mm") text = "前高 " + text;
    else if (key === "total_travel_mm") text = "行程 " + text;
    chips.push(filter ? { key, label: text, filter } : { key, label: text });
  }
  return chips;
}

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
  if (key === "hasAudio") return fields.hasAudio;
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
      (key !== "hasAudio" || value === true) &&
      value != null &&
      String(value) &&
      !(key === "requiredQty" && value === 1),
  );
}
export function clearField(field: string): Criteria {
  if (field === "requiredQty") return { requiredQty: 1 };
  if (field === "colors" || field === "equalPriorityGroups")
    return { [field]: [] };
  return { [field]: null };
}
