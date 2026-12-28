import type { KeyboardBoardSpec, KeySpec } from "./types";

// 部分原始配列只给出未加 Shift 的字符，按物理键位统一双行刻字。
const shifted: Record<string, string> = {
  KC_GRV: "~\n\x60",
  KC_MINS: "_\n-",
  KC_EQL: "+\n=",
  KC_LBRC: "{\n[",
  KC_RBRC: "}\n]",
  KC_BSLS: "|\n\\",
  KC_SCLN: ":\n;",
  KC_QUOT: "\"\n'",
  KC_COMM: "<\n,",
  KC_DOT: ">\n.",
  KC_SLSH: "?\n/",
};
const names: Record<string, string> = {
  KC_CAPS: "Caps Lock",
  KC_FN: "Fn",
  KC_DEL: "Delete",
};
const arrowAngles: Record<string, number> = {
  KC_LEFT: 0,
  KC_UP: Math.PI / 2,
  KC_RGHT: Math.PI,
  KC_DOWN: -Math.PI / 2,
};
const font = '"Inter", "Helvetica Neue", "Segoe UI", Arial, sans-serif';

function drawLegend(
  ctx: CanvasRenderingContext2D,
  key: KeySpec,
  scale: number,
  compact: boolean,
) {
  const { id, unitWidth: w } = key;
  if (id === "KC_SPC") return;
  const left = -w / 2 + 0.28;
  // Cherry 顶面约 0.66u 宽，中心向后偏 0.06u。用实际字形基线避开肩部圆角。
  function text(
    label: string,
    size: number,
    x: number,
    y: number,
    span: number,
  ) {
    ctx.font = "500 " + scale * size + "px " + font;
    ctx.fillText(label, x * scale, y * scale, span * scale);
  }
  function arrow(
    x: number,
    y: number,
    length: number,
    angle = 0,
    hook = false,
  ) {
    ctx.save();
    ctx.translate(x * scale, y * scale);
    ctx.rotate(angle);
    ctx.scale(scale * length, scale * length);
    ctx.beginPath();
    ctx.moveTo(0, 0);
    ctx.lineTo(0.38, -0.23);
    ctx.lineTo(0.38, -0.066);
    ctx.lineTo(0.89, -0.066);
    if (hook) {
      ctx.lineTo(0.89, -0.31);
      ctx.lineTo(1, -0.31);
    }
    ctx.lineTo(1, 0.066);
    ctx.lineTo(0.38, 0.066);
    ctx.lineTo(0.38, 0.23);
    ctx.closePath();
    ctx.fill();
    ctx.restore();
  }
  let label = names[id] ?? shifted[id] ?? key.label;
  if (/^KC_\d$/.test(id)) {
    const digit = id.at(-1)!;
    label = ")!@#$%^&*("[Number(digit)] + "\n" + digit;
  }
  if (compact && id === "KC_GRV") label = "Esc";
  if (/^KC_[A-Z]$/.test(id)) {
    text(label, 0.324, left, -0.143, 0.46);
  } else if (label.includes("\n")) {
    const [upper, lower] = label.split("\n");
    text(upper, 0.243, left, -0.174, 0.46);
    text(lower, 0.243, left, 0.088, 0.46);
  } else if (id in arrowAngles) {
    // 以箭杆中心对齐四向图标，不依赖宿主系统的箭头字体。
    const a = arrowAngles[id];
    arrow(-0.055 - 0.163 * Math.cos(a), -0.064 - 0.163 * Math.sin(a), 0.326, a);
  } else if (id === "KC_ENT" || id === "KC_BSPC") {
    const enter = id === "KC_ENT";
    arrow(left, -0.06, enter ? 0.4 : 0.31, 0, enter);
    if (w > 1.25) text(label, 0.211, left + 0.465, -0.06, w - 0.98);
  } else if (id === "KC_LSFT" || id === "KC_RSFT") {
    text("⇧", 0.385, left, -0.067, 0.34);
    text("Shift", 0.211, left + 0.39, -0.06, w - 0.94);
  } else if (id === "KC_TAB") {
    arrow(left, -0.27, 0.34);
    text("Tab", 0.2, left, -0.06, 0.6);
    arrow(left + 0.34, 0.15, 0.34, Math.PI);
  } else {
    const short = label.length <= 3;
    text(label, short ? 0.235 : 0.214, left, -0.06, w - 0.48);
  }
}

// 图集只存不透明度，墨色由各键的材质决定，缩小采样不会在浅色字边引入黑边。
export function paintLegends(
  ctx: CanvasRenderingContext2D,
  board: KeyboardBoardSpec,
) {
  const { width, height } = ctx.canvas;
  const scale = width / board.matrixWidth;
  const compact = board.layoutKind === "60" || board.layoutKind === "65";
  ctx.fillStyle = "#fff";
  ctx.textBaseline = "middle";
  ctx.textAlign = "left";
  for (const key of board.keys) {
    ctx.save();
    ctx.translate(
      width / 2 + key.x * scale,
      height / 2 + (key.y * height) / board.matrixDepth,
    );
    drawLegend(ctx, key, scale, compact);
    ctx.restore();
  }
}

// 4096px 图集单张约 20–25 MiB。仅保留最近四种键位，淘汰时不清空仍被场景引用的画布。
const atlasCache = new Map<string, HTMLCanvasElement>();
const maxAtlases = 4;

export function clearLegendAtlasCache() {
  atlasCache.clear();
}

// 只缓存白字像素。旋钮或屏幕可能挤掉同配列的键，配色和键帽材质不影响刻字。
export function getLegendAtlasCanvas(board: KeyboardBoardSpec) {
  const { layoutKind, matrixWidth, matrixDepth, keys } = board;
  const signature = JSON.stringify([
    layoutKind,
    matrixWidth,
    matrixDepth,
    keys.map(({ id, label, x, y, unitWidth }) => [id, label, x, y, unitWidth]),
  ]);
  const cached = atlasCache.get(signature);
  if (cached) {
    atlasCache.delete(signature);
    atlasCache.set(signature, cached);
    return cached;
  }

  const canvas = document.createElement("canvas");
  canvas.width = 4096;
  canvas.height = Math.round((canvas.width * matrixDepth) / matrixWidth);
  const ctx = canvas.getContext("2d");
  if (!ctx) throw new Error("无法绘制键盘字符图集");
  paintLegends(ctx, board);
  if (atlasCache.size >= maxAtlases)
    atlasCache.delete(atlasCache.keys().next().value!);
  atlasCache.set(signature, canvas);
  return canvas;
}
