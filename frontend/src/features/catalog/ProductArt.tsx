import KeyboardArt from "./KeyboardArt";
import {
  playbackFor,
  subscribeAudio,
  type PlaybackScope,
} from "../compare/playback";
import { useDrawerOpen } from "../../components/ConfirmDialog";
import { ErrorBoundary } from "../../components/ErrorBoundary";
import {
  lazy,
  memo,
  Suspense,
  useId,
  useState,
  useSyncExternalStore,
  type CSSProperties,
} from "react";
import { buildBoardSpec } from "../keyboard3d/layouts";
import type { Keyboard3DCanvasProps } from "../keyboard3d/Keyboard3DCanvas";
import { normalizeAppearance3D } from "../keyboard3d/types";
import type { Item } from "./types";
import { groups, label } from "./formatters";
import "./cards-v3.css";

// 渲染/加载异常和异步 WebGL 失败共用同一静图。重试挂载新的 lazy 实例，
// 避免 React 复用上一次加载失败的 Promise。
export function Keyboard3DCanvas(props: Keyboard3DCanvasProps) {
  const [Canvas] = useState(() =>
    lazy(() => import("../keyboard3d/Keyboard3DCanvas")),
  );
  return (
    <ErrorBoundary fallback={() => null} onError={props.onError}>
      <Suspense fallback={null}>
        <Canvas {...props} />
      </Suspense>
    </ErrorBoundary>
  );
}

export function mediaImage(url?: string | null) {
  return url?.startsWith("/api/v1/media/") ? url : undefined;
}

// 与 3D 模型共用键位和分区色。无图时也只画静态 SVG，不申请 WebGL 上下文。
export const KeyboardPlaceholder = memo(function KeyboardPlaceholder({
  item,
}: {
  item: Item;
}) {
  const id = useId();
  const paint = normalizeAppearance3D(
    item.appearance3d ?? { case_color: item.color },
  );
  const {
    caseBounds: { width, depth },
    keys,
    knob,
    screen,
  } = buildBoardSpec(paint);
  const frame = width / 0.84;
  return (
    <svg
      className="v3-keyboard"
      viewBox={`${-frame / 2} ${(-frame * 5) / 16} ${frame} ${(frame * 5) / 8}`}
      aria-label={item.name + " 外观示意"}
      role="img"
    >
      <defs>
        <linearGradient id={id} x2="0.25" y2="1">
          <stop stopColor="#fff" stopOpacity=".48" />
          <stop offset=".42" stopColor="#fff" stopOpacity=".06" />
          <stop offset="1" stopColor="#16150f" stopOpacity=".24" />
        </linearGradient>
      </defs>
      <rect
        x={-width / 2}
        y={-depth / 2}
        width={width}
        height={depth}
        rx=".34"
        fill={paint.case_color}
        stroke="#14140d"
        strokeOpacity=".25"
        strokeWidth=".06"
      />
      <rect
        x={-width / 2}
        y={-depth / 2}
        width={width}
        height={depth}
        rx=".34"
        fill={`url(#${id})`}
      />
      {keys.map(({ id: code, x, y, width: w, height: h, zone, label }) => {
        const color = paint.key_colors?.[code] ?? paint[`${zone}_color`];
        return (
          <g
            key={code}
            transform={`translate(${x - w / 2} ${y - h / 2})`}
            fill={color}
          >
            <rect
              width={w}
              height={h}
              rx=".11"
              stroke="#171612"
              strokeOpacity=".56"
              strokeWidth=".065"
            />
            <rect width={w} height={h} rx=".11" fill={`url(#${id})`} />
            <rect
              x=".08"
              y=".04"
              width={w - 0.16}
              height={h - 0.18}
              rx=".09"
              stroke="#fff"
              strokeOpacity=".32"
              strokeWidth=".03"
            />
            {code !== "KC_SPC" && (
              <text
                x=".17"
                y=".4"
                fill={paint.legend_color}
                fontSize={Math.min(0.31, (w - 0.3) / (0.56 * label.length))}
              >
                {label}
              </text>
            )}
          </g>
        );
      })}
      {knob && (
        <circle
          cx={knob.x}
          cy={knob.y}
          r={knob.radius}
          fill={paint.accent_color}
          stroke="#ffffff99"
          strokeWidth=".07"
        />
      )}
      {screen && (
        <rect
          x={screen.x - screen.width / 2}
          y={screen.y - screen.height / 2}
          width={screen.width}
          height={screen.height}
          rx=".09"
          fill="#263033"
        />
      )}
    </svg>
  );
});

// 封面本身可点进详情，不在按钮内嵌套按钮。下一次播放时重新尝试绘制。
function TypingCanvas({ item, offsetMs }: { item: Item; offsetMs: number }) {
  const [failed, setFailed] = useState(false);
  if (failed) return null;
  return (
    <Keyboard3DCanvas
      appearance={item.appearance3d}
      mode="typing"
      active={true}
      offsetMs={offsetMs}
      label={item.name + " 键位示意"}
      onError={() => setFailed(true)}
    />
  );
}

function VersionArt({ item, offsetMs }: { item: Item; offsetMs?: number }) {
  const drawerOpen = useDrawerOpen();
  const [broken, setBroken] = useState<string[]>([]);
  const image = [item.studioRenderUrl, item.realPhotoUrl, item.photo]
    .map(mediaImage)
    .find((url) => url && !broken.includes(url));
  const caption =
    image === item.studioRenderUrl
      ? "影棚渲染图"
      : item.photoLevel === "color_match"
        ? "同色实拍"
        : "型号参考图";
  const still = image ? (
    <img
      key={image}
      src={image}
      alt={item.name + " " + caption}
      loading="lazy"
      decoding="async"
      onError={() => setBroken((urls) => [...urls, image])}
    />
  ) : (
    <KeyboardPlaceholder item={item} />
  );
  // 打开详情后由详情画布接管，列表、购物车等不重复申请上下文。
  const typing = !drawerOpen && offsetMs !== undefined && !!item.appearance3d;
  return (
    <span className="art km-art v3-art" data-typing={typing}>
      {still}
      {typing && <TypingCanvas item={item} offsetMs={offsetMs} />}
      {!typing && (!image || image !== item.studioRenderUrl) && (
        <span className="v3-art-caption">{image ? caption : "外观示意"}</span>
      )}
    </span>
  );
}

export const ProductArt = memo(function ProductArt({
  item,
  scope,
}: {
  item: Item;
  scope?: PlaybackScope;
}) {
  const motion = useSyncExternalStore(subscribeAudio, () =>
    playbackFor(item.versionId),
  );
  if (item.simulated === false && item.category === "keyboard")
    return (
      <VersionArt
        key={item.versionId}
        item={item}
        offsetMs={motion?.scope === scope ? motion?.offsetMs : undefined}
      />
    );
  const photo = item.photo?.startsWith("/api/v1/media/")
    ? item.photo
    : undefined;
  const keyboard = item.category === "keyboard";
  return (
    <span
      className="art km-art"
      data-typing={!!motion && keyboard}
      data-demo-wave={motion?.demo}
      style={
        motion
          ? ({ "--km-offset": motion.offsetMs + "ms" } as CSSProperties)
          : undefined
      }
    >
      {photo && <img src={photo} alt={item.name + " 同版实物图"} />}
      {keyboard && (motion || (!photo && item.simulated !== false)) ? (
        <KeyboardArt item={item} />
      ) : (
        !photo &&
        (item.simulated === false ? (
          "实物图暂不可用"
        ) : (
          <svg
            aria-label={item.name + " 示意图"}
            role="img"
            viewBox="0 0 400 166"
          >
            <g
              transform="translate(200 83) rotate(-5) skewX(6) translate(-200 -83)"
              fill={item.color}
            >
              {[0, 1, 2].map((row) => (
                <g
                  key={row}
                  transform={`translate(${74 + row * 87} ${44 + (row % 2) * 12})`}
                >
                  <path
                    d="M0 10H73L79 64Q79 73 70 73H4Q-4 73 -4 65Z"
                    style={{ filter: "brightness(.72)" }}
                  />
                  <rect
                    width="73"
                    height="58"
                    rx="10"
                    fill={row === 1 ? "#fffdf8" : item.color}
                  />
                  {item.category === "switch" ? (
                    <>
                      <rect
                        x="16"
                        y="10"
                        width="42"
                        height="39"
                        rx="8"
                        fill="#47545b"
                      />
                      <path
                        d="M37 15v29M23 29h28"
                        stroke="#ffd5ae"
                        strokeWidth="9"
                      />
                    </>
                  ) : (
                    <text x="13" y="25" fill="#283038" fontSize="16">
                      {"K M"[row]}
                    </text>
                  )}
                </g>
              ))}
            </g>
          </svg>
        ))
      )}
    </span>
  );
});
export function Summary({ item }: { item: Item }) {
  return (
    <div className="mini">
      {Object.entries(groups[item.category] || {})
        .slice(0, 3)
        .map(([field, title]) => (
          <span key={field}>
            {title} {label(item[field])}
          </span>
        ))}
    </div>
  );
}
