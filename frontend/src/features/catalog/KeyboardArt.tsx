import { memo, useId, type CSSProperties } from "react";
import type { Item } from "./types";
import "./keyboard.css";

type Cap = { x: number; y: number; key: string; units: number; height: number };

// 按 1u 键距排布。标注 1.5u 等长键，单独为导航区和数字区留出间距。
function keyboard(layout: string) {
  const compact = ["65%", "75%", "98%"].includes(layout);
  const navigation = ["TKL", "100%"].includes(layout);
  const fn = !["60%", "65%"].includes(layout);
  const numberPad = ["98%", "100%"].includes(layout);
  const knob = layout === "75%";
  const keys: Cap[] = [];
  const row = (x: number, y: number, pattern: string) => {
    pattern.split(" ").forEach((item) => {
      const [key, w, h] = item.split(":");
      const units = Number(w ?? 1);
      if (key !== "_") keys.push({ x, y, key, units, height: Number(h ?? 1) });
      x += units;
    });
  };
  if (fn) {
    row(
      0,
      0,
      "Esc _:0.55 F1 F2 F3 F4 _:0.2 F5 F6 F7 F8 _:0.2 F9 F10 F11 F12 _:0.05 Home",
    );
    if (!knob && compact) row(15, 0, "Ins");
  }
  const top = fn ? 1.2 : 0;
  row(0, top, (fn ? "~" : "Esc") + " 1 2 3 4 5 6 7 8 9 0 - = ←:2");
  row(0, top + 1, "Tab:1.5 Q W E R T Y U I O P [ ] \\:1.5");
  row(0, top + 2, "Caps:1.75 A S D F G H J K L ; ' Enter:2.25");
  row(
    0,
    top + 3,
    "Shift:2.25 Z X C V B N M , . / " +
      (compact ? "Shift:1.75 ↑" : "Shift:2.75"),
  );
  row(
    0,
    top + 4,
    "Ctrl:1.25 ⌘:1.25 Alt:1.25 Space:6.25 " +
      (compact ? "Alt Fn Ctrl ← ↓ →" : "Alt:1.25 Fn:1.25 ⌘:1.25 Ctrl:1.25"),
  );
  if (compact)
    ["Del", "PgUp", "PgDn", "End"].forEach((key, i) => row(15, top + i, key));
  if (navigation) {
    row(15.4, 0, "Prt Scr Pause");
    row(15.4, top, "Ins Home PgUp");
    row(15.4, top + 1, "Del End PgDn");
    row(16.4, top + 3, "↑");
    row(15.4, top + 4, "← ↓ →");
  }
  const main = navigation ? 18.4 : compact ? 16 : 15;
  if (numberPad) {
    const x = main + 0.3;
    ["Num / × −", "7 8 9 +:1:2", "4 5 6", "1 2 3 ↵:1:2", "0:2 ."].forEach(
      (s, i) => row(x, top + i, s),
    );
  }
  return { keys, knob, width: main + (numberPad ? 4.3 : 0), height: top + 5 };
}

// demo-typing.wav 的显著键击峰值（毫秒）。键位只是动作示意，实录用独立的节奏。
const demoBeats = [
  210, 300, 660, 760, 840, 910, 1190, 1550, 1840, 1940, 2500, 2580, 2850, 2930,
  3010, 3270, 3340, 3740, 3830, 3910, 4020, 4230, 4580, 4880,
];
const strokes = new Map(
  "K E Y M I N D Space P A U S T Z O C L R H W J F B Enter"
    .split(" ")
    .map((key, i) => [
      key,
      {
        "--km-strike": i * 132 + ((i * 19) % 41) + "ms",
        "--km-beat": demoBeats[i] - 52 + "ms",
      } as CSSProperties,
    ]),
);
const studios = [
  ["#f5eddc", "#c5b9a7", "#b4a897", "#c5ad86", "#f5f2e5", "#dddac7", "#81865c"],
  ["#ccd1d9", "#92a1b3", "#62758d", "#b8c0c7", "#364963", "#23324b", "#bec8d5"],
  ["#f6e6d8", "#e0c3a4", "#c0987b", "#bf906c", "#ffefda", "#f2d3b1", "#9a6549"],
  ["#d7d5b7", "#adac85", "#745a40", "#46654f", "#375143", "#274133", "#e5dfcc"],
];

const KeyboardArt = memo(function KeyboardArt({ item }: { item: Item }) {
  const id = useId().replace(/[^a-zA-Z0-9]/g, "");
  const paint = (name: string) => `url(#${id}-${name})`;
  const n = Number(item.versionId.replace(/\D/g, "")) || 1;
  const variant = (n - 1) % 4;
  const color = /^#[\da-f]{6}$/i.test(item.color) ? item.color : "#c1c7b8";
  const [wall, mid, floor, body, key, modifier, accent] =
    n <= 4
      ? studios[variant]
      : ["#f0ede3", color, "#b5ab9a", color, "#f8f5ec", color, "#3e5248"];
  const dark = n === 2 || n === 4;
  const { keys, knob, width, height } = keyboard(String(item.layout ?? "75%"));
  const w = width * 30 + 22,
    h = height * 30 + 22;
  const scale = Math.min(551 / w, 226 / h);
  const rotation = [-4, 3, -2, 1][variant];
  const tilt = [0.92, 0.84, 0.96, 0.9][variant];
  const gradient = (name: string, colors: string[], horizontal = false) => (
    <linearGradient
      id={id + "-" + name}
      x1="0"
      x2={horizontal ? "1" : "0"}
      y1="0"
      y2={horizontal ? "0" : "1"}
    >
      {colors.map((c, i) => (
        <stop key={i} offset={i / (colors.length - 1)} stopColor={c} />
      ))}
    </linearGradient>
  );
  return (
    <svg
      aria-label={item.name + " 键盘模拟示意图"}
      role="img"
      className="km-keyboard"
      viewBox="0 0 640 380"
      preserveAspectRatio="xMidYMid meet"
    >
      <defs>
        {gradient("wall", [wall, mid, floor])}
        {gradient("rim", [body, "#ffffff", body, body, "#fffef5", body], true)}
        <linearGradient id={id + "-light"} x1="0" y1="0" x2=".3" y2="1">
          <stop stopColor="#fff" stopOpacity=".45" />
          <stop offset=".22" stopColor="#fff" stopOpacity=".02" />
          <stop offset=".9" stopColor="#170f03" stopOpacity=".13" />
          <stop offset="1" stopColor="#1b150e" stopOpacity=".36" />
        </linearGradient>
        <linearGradient id={id + "-cap"} x1="0" y1="0" x2=".1" y2="1">
          <stop stopColor="#fff" stopOpacity=".23" />
          <stop offset=".78" stopColor="#fff" stopOpacity="0" />
          <stop offset="1" stopColor="#000" stopOpacity=".06" />
        </linearGradient>
        <linearGradient id={id + "-shade"} x1="0" y1="0" x2="1" y2=".2">
          <stop stopColor="#17130f" stopOpacity=".15" />
          <stop offset=".42" stopColor="#fff" stopOpacity=".07" />
          <stop offset="1" stopColor="#0d1318" stopOpacity=".18" />
        </linearGradient>
        <filter id={id + "-soft"} x="-30%" y="-60%" width="160%" height="220%">
          <feGaussianBlur stdDeviation={7} />
        </filter>
        <filter
          id={id + "-shadow"}
          x="-30%"
          y="-60%"
          width="160%"
          height="220%"
        >
          <feGaussianBlur stdDeviation={13} />
        </filter>
        {gradient(
          "brass",
          ["#725328", "#e4cea1", "#f5ecd1", "#b09b68", "#604627"],
          true,
        )}
      </defs>
      <rect width="640" height="380" fill={paint("wall")} />
      {variant === 1 ? (
        <>
          <path
            d="M0 260 Q340 210 504 0H640V380H0Z"
            fill="#24384d"
            opacity=".31"
          />
          <path d="M0 321 L640 247 V380H0Z" fill="#edf2f2" opacity=".47" />
          <path d="M0 321 L640 247" stroke="#fff" strokeOpacity=".65" />
        </>
      ) : (
        <>
          <path d="M0 0H640V380H0Z" fill={paint("shade")} />
          <g
            transform={`translate(${(n % 5) * 44 - 120} 0) skewX(-55)`}
            fill="#554631"
            opacity=".21"
            filter={paint("soft")}
          >
            <rect x="-140" width="300" height="380" />
            <rect x="212" width="26" height="380" />
            <rect x="400" width="58" height="380" />
            <rect x="680" width="376" height="380" />
          </g>
          {variant === 2 && (
            <path
              d="M0 0H184V293H640V304H162V0H0"
              fill="#51321d"
              opacity=".17"
            />
          )}
        </>
      )}
      <g
        transform={`translate(320 190) rotate(${rotation}) skewX(${variant === 1 ? -8 : -3}) scale(${scale} ${scale * tilt}) translate(${-w / 2} ${-h / 2})`}
      >
        <rect
          x={-7}
          y={25}
          width={w + 8}
          height={h + 9}
          rx="16"
          fill="#100c09"
          opacity=".43"
          filter={paint("shadow")}
        />
        <rect
          y="22"
          width={w}
          height={h}
          rx="13"
          fill="#130f0c"
          opacity=".7"
          filter={paint("soft")}
        />
        <rect y="13" width={w} height={h} rx="12" fill={body} />
        <rect
          y="13"
          width={w}
          height={h}
          rx="12"
          fill="#0e0d09"
          opacity=".45"
        />
        <rect width={w} height={h} rx="12" fill={paint("rim")} />
        <rect
          x="1.2"
          y="1.3"
          width={w - 2.4}
          height={h - 2.6}
          rx="11"
          fill={body}
        />
        <rect width={w} height={h} rx="12" fill={paint("shade")} />
        <rect
          x="9"
          y="9"
          width={w - 18}
          height={h - 18}
          rx="6"
          fill="#191815"
          opacity=".6"
          stroke="#fff"
          strokeOpacity=".45"
        />
        {keys.map(({ x, y, key: legend, units, height }, i) => {
          const wide = units * 30 - 1.7,
            tall = height * 30 - 1.7;
          const motion = strokes.get(legend);
          const vivid =
            legend === "Esc" ||
            legend === "Enter" ||
            legend === "↵" ||
            "←↑↓→".includes(legend);
          const fill = vivid
            ? accent
            : (units > 1 && units < 5) ||
                (legend.length > 2 && legend !== "Space")
              ? modifier
              : key;
          const ink = vivid ? !dark : dark;
          return (
            <g key={i} transform={`translate(${11.9 + x * 30} ${10 + y * 30})`}>
              <rect
                y="4"
                width={wide}
                height={tall}
                rx="3.5"
                fill="#090905"
                opacity=".68"
              />
              <g className={motion ? "km-keycap" : undefined} style={motion}>
                <rect width={wide} height={tall} rx="3.5" fill={fill} />
                <rect
                  width={wide}
                  height={tall}
                  rx="3.5"
                  fill={paint("light")}
                />
                <rect
                  x="1.6"
                  y="-1"
                  width={wide - 3.2}
                  height={tall - 4.4}
                  rx="3.5"
                  fill={fill}
                  stroke="#fff"
                  strokeOpacity=".42"
                  strokeWidth=".7"
                />
                <rect
                  x="1.6"
                  y="-1"
                  width={wide - 3.2}
                  height={tall - 4.4}
                  rx="3.5"
                  fill={paint("cap")}
                />
                {legend !== "Space" && (
                  <text
                    x={wide / 2}
                    y={tall / 2}
                    fill={ink ? "#faf8f2" : "#37352e"}
                    textAnchor="middle"
                    fontFamily="Arial, sans-serif"
                    fontWeight="600"
                    fontSize={legend.length > 1 ? 7 : 9}
                  >
                    {legend}
                  </text>
                )}
              </g>
            </g>
          );
        })}
        {knob && (
          <g transform="translate(476 22)">
            <circle r="15" cy="4" fill="#231a10" />
            <circle r="14.5" cy="1" fill={paint("brass")} />
            <circle
              r="14"
              cy="-3"
              fill={paint("brass")}
              stroke="#fff7e6"
              strokeWidth=".8"
            />
            <path d="M0 -15v6" stroke="#594320" strokeWidth="1.8" />
          </g>
        )}
      </g>
    </svg>
  );
});
export default KeyboardArt;
