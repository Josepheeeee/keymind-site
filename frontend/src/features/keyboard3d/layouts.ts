import type {
  Appearance3D,
  KeyboardBoardSpec,
  KeyZone,
  LayoutKind,
} from "./types";

// keyboard-designer 的 JSON 与 Blender 模具配套。保留 KC_* 和原始槽宽，取色、贴花及拾取共用。
import ansi60 from "../../../public/models/keyboard3d/layouts/ansi-60.json" with { type: "json" };
import ansi65 from "../../../public/models/keyboard3d/layouts/ansi-65.json" with { type: "json" };
import ansi75 from "../../../public/models/keyboard3d/layouts/ansi-75.json" with { type: "json" };
import tkl from "../../../public/models/keyboard3d/layouts/ansi-tkl.json" with { type: "json" };
import compact from "../../../public/models/keyboard3d/layouts/ansi-1800.json" with { type: "json" };
import full from "../../../public/models/keyboard3d/layouts/ansi-104.json" with { type: "json" };

const layouts = {
  "60": ansi60,
  "65": ansi65,
  "75": ansi75,
  "80": tkl,
  "98": compact,
  "100": full,
};
const gap = 0.08;
const bezel = 9.5 / 19.05;

export function resolveLayoutKind(layoutPct: number): LayoutKind {
  if (layoutPct <= 62) return "60";
  if (layoutPct <= 70) return "65";
  if (layoutPct <= 78) return "75";
  if (layoutPct <= 90) return "80";
  if (layoutPct <= 99) return "98";
  return "100";
}

function zone(id: string, esc: boolean): KeyZone {
  if (esc || id === "KC_ENT" || id === "KC_SPC") return "accent";
  if (
    /^KC_([A-Z0-9]|P[0-9]|GRV|MINS|EQL|LBRC|RBRC|BSLS|SCLN|QUOT|COMM|DOT|SLSH|LEFT|RGHT|UP|DOWN)$/.test(
      id,
    )
  )
    return "alpha";
  return "mod";
}

export function buildBoardSpec(appearance: Appearance3D): KeyboardBoardSpec {
  const kind = resolveLayoutKind(appearance.layout_pct);
  const layout = layouts[kind];
  const slots = layout.rows.flatMap((r) => r.keys);
  const width = Math.max(...slots.map((k) => k.x + k.w));
  const depth = Math.max(...slots.map((k) => k.y + k.h));
  const short = kind === "60" || kind === "65";
  const board: KeyboardBoardSpec = {
    layoutKind: kind,
    caseModel: "ansi-" + layout.totalKeys,
    matrixWidth: width,
    matrixDepth: depth,
    keys: [],
    caseBounds: {
      width: width + 2 * bezel,
      depth: depth + 21 / 19.05,
      bezel,
      tiltDeg: 6.5,
    },
  };
  const knob = appearance.has_knob;
  if (knob)
    board.knob = {
      x: (width - 1) / 2,
      y: (1 - depth) / 2,
      radius: 0.44,
      height: 0.5,
    };
  if (appearance.has_screen) {
    // 75% 在右方向键上方有完整空位。其它配列从右上角依次分配独立槽位。
    const below = short && (knob || kind === "60");
    const span = kind === "60" ? 1.5 : kind === "100" ? 2 : 1;
    board.screen = {
      x: width / 2 - span / 2 - Number(knob && !short && kind !== "75"),
      y: (kind === "75" ? 4.25 : Number(below)) + (1 - depth) / 2,
      width: span - 0.12,
      height: 0.88,
      label: appearance.layout_pct + "% · KM",
    };
  }
  for (const { keys, rowIndex } of layout.rows) {
    for (const { keyId: id, x, y, w, h, label, rowLevel } of keys) {
      const unitWidth = kind === "60" && knob && id === "KC_BSPC" ? 1 : w;
      const cx = x + (unitWidth - width) / 2,
        cy = y + (h - depth) / 2;
      const { knob: dial, screen } = board;
      if (
        dial &&
        Math.abs(cx - dial.x) < unitWidth / 2 + dial.radius &&
        Math.abs(cy - dial.y) < h / 2 + dial.radius
      )
        continue;
      if (
        screen &&
        Math.abs(cx - screen.x) < (unitWidth + screen.width) / 2 &&
        Math.abs(cy - screen.y) < (h + screen.height) / 2
      )
        continue;
      const esc = id === "KC_ESC" || (short && id === "KC_GRV");
      board.keys.push({
        id,
        label: esc ? "Esc" : label,
        zone: zone(id, esc),
        row: rowIndex + Number(short),
        rowLevel,
        x: cx,
        y: cy,
        unitWidth,
        unitHeight: h,
        width: unitWidth - gap,
        height: h - gap,
      });
    }
  }
  return board;
}

// 固定节奏模拟两手交替、连按及短暂停顿，暂停后可直接从播放进度恢复。
const strokes: [number, string][] = [
  [0, "K"],
  [87, "E"],
  [166, "Y"],
  [312, "M"],
  [418, "I"],
  [493, "N"],
  [602, "D"],
  [720, "Space"],
  [1020, "Shift"],
  [1068, "A"],
  [1175, "S"],
  [1264, "D"],
  [1350, "F"],
  [1520, "J"],
  [1598, "K"],
  [1701, "L"],
  [1860, "Enter"],
];

function pressDepth(ms: number) {
  if (ms < 45) return Math.sin((Math.PI * ms) / 90) ** 2;
  if (ms < 70) return 1;
  if (ms < 165) return Math.cos((Math.PI * (ms - 70)) / 190) ** 2;
  return 0.08 * Math.sin((Math.PI * (ms - 165)) / 55) ** 2;
}

export function typingKeyOffsets(
  board: KeyboardBoardSpec,
  elapsedMs: number,
): Map<string, number> {
  const offsets = new Map<string, number>();
  for (const key of board.keys) offsets.set(key.id, 0);
  if (!Number.isFinite(elapsedMs)) return offsets;
  const t = Math.max(0, elapsedMs) % 2300;
  for (const [start, label] of strokes) {
    const ms = t - start;
    if (ms < 0 || ms >= 220) continue;
    const key = board.keys.find((k) => k.label === label);
    if (key) offsets.set(key.id, pressDepth(ms));
  }
  return offsets;
}
