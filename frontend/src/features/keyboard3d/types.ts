export interface Appearance3D {
  layout_pct: number;
  has_knob: boolean;
  has_screen: boolean;
  case_material: "aluminum" | "plastic" | "pc" | "acrylic" | "wood" | string;
  keycap_profile:
    "cherry" | "oem" | "mda" | "moa" | "xda" | "sa" | "low_profile" | string;
  case_color: string;
  alpha_color: string;
  mod_color: string;
  accent_color: string;
  legend_color: string;
  studio_bg: string;
  key_colors?: Record<string, string>;
  manual_override?: boolean;
}

export type LayoutKind = "60" | "65" | "75" | "80" | "98" | "100";
export type KeyZone = "alpha" | "mod" | "accent";
export type Keyboard3DMode = "studio" | "typing" | "interactive";

// 以外壳中心为原点，x 向右，y 向使用者。所有部件均以中心点定位，1u = 19.05 mm。
export interface KeySpec {
  id: string;
  label: string;
  x: number;
  y: number;
  width: number;
  height: number;
  unitWidth: number;
  unitHeight: number;
  rowLevel: string;
  row: number; // 0 为 F 行，1 为数字行，5 为空格行
  zone: KeyZone;
}

export interface KeyboardBoardSpec {
  layoutKind: LayoutKind;
  caseModel: string;
  matrixWidth: number;
  matrixDepth: number;
  keys: KeySpec[];
  caseBounds: { width: number; depth: number; bezel: number; tiltDeg: number };
  knob?: { x: number; y: number; radius: number; height: number };
  screen?: {
    x: number;
    y: number;
    width: number;
    height: number;
    label: string;
  };
}

function color(value: unknown, fallback: string) {
  return typeof value === "string" && /^#[a-f\d]{6}$/i.test(value)
    ? value
    : fallback;
}

function nonempty(value: unknown, fallback: string) {
  return typeof value === "string" && value.trim() ? value.trim() : fallback;
}

// 与后台 make_appearance 的中性配色保持一致。仅用于显示，不回写台账。
export function normalizeAppearance3D(
  raw?: Partial<Appearance3D> | null,
): Appearance3D {
  const pct = raw?.layout_pct;
  const key_colors: Record<string, string> = {};
  for (const [id, hex] of Object.entries(raw?.key_colors ?? {})) {
    if (/^KC_[A-Z0-9_]+$/.test(id) && color(hex, "")) key_colors[id] = hex;
  }
  return {
    key_colors,
    layout_pct:
      typeof pct === "number" && Number.isFinite(pct)
        ? Math.max(60, Math.min(100, pct))
        : 75,
    has_knob: raw?.has_knob === true,
    has_screen: raw?.has_screen === true,
    case_material: nonempty(raw?.case_material, "plastic"),
    keycap_profile: nonempty(raw?.keycap_profile, "cherry"),
    case_color: color(raw?.case_color, "#938f80"),
    alpha_color: color(raw?.alpha_color, "#f5f0e5"),
    mod_color: color(raw?.mod_color, "#c9c6b9"),
    accent_color: color(raw?.accent_color, "#557762"),
    legend_color: color(raw?.legend_color, "#000000"),
    studio_bg: color(raw?.studio_bg, "#ffffff"),
    manual_override: raw?.manual_override === true,
  };
}
