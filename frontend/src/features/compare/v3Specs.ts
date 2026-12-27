import type { CoreSpec } from "../catalog/types";

// 固定行顺序，即使某个版本缺字段也保留名称和未知值。
export const coreSpecGroups = {
  基础规格: {
    price_fen: "价格",
    layout_pct: "配列",
    has_numpad: "数字小键盘",
    color_family: "配色",
    has_knob: "旋钮",
    has_screen: "屏幕",
    weight_g: "重量",
    front_height_mm: "前高",
    typing_angle_deg: "打字角度",
  },
  结构与材质: {
    case_material: "外壳材质",
    mount_structure: "结构",
    plate_material: "定位板材质",
    keycap_material: "键帽材质",
    keycap_profile: "键帽高度",
    hotswap: "热插拔",
  },
  轴体与手感: {
    switch_type: "轴体类型",
    switch_name: "轴体名称",
    quiet_flag: "静音",
    actuation_force_gf: "触发压力",
    total_travel_mm: "总行程",
  },
  连接与续航: {
    connectivity: "连接方式",
    battery_mah: "电池容量",
    polling_rate_hz: "回报率",
    low_latency_mode: "低延迟模式",
  },
};

export function isKnownSpec(spec?: CoreSpec): spec is CoreSpec {
  return (
    !!spec &&
    !spec.unknown &&
    spec.value != null &&
    spec.value !== "" &&
    spec.value !== "未知"
  );
}

export function shouldShowSpec(
  left: CoreSpec | undefined,
  right: CoreSpec | undefined,
  diffOnly: boolean,
) {
  return (
    !diffOnly ||
    !isKnownSpec(left) ||
    !isKnownSpec(right) ||
    left.value !== right.value ||
    left.unit !== right.unit
  );
}

// 台账用起止秒数记录原话，例如 23.15-35.15。
export function formatSourceTime(sourceTs?: string | null) {
  if (!sourceTs) return "时间未知";
  return sourceTs
    .split("-")
    .map((part) => {
      if (!/^\d+(?:\.\d+)?$/.test(part)) return part;
      const seconds = Math.floor(Number(part));
      return [Math.floor(seconds / 60), seconds % 60]
        .map((value) => String(value).padStart(2, "0"))
        .join(":");
    })
    .join("–");
}
