import KeyboardArt from "./KeyboardArt";
import { playbackFor, subscribeAudio } from "../compare/playback";
import { memo, useSyncExternalStore, type CSSProperties } from "react";
import type { Item } from "./types";
import { groups, label } from "./formatters";
export const ProductArt = memo(function ProductArt({ item }: { item: Item }) {
  const motion = useSyncExternalStore(subscribeAudio, () =>
    playbackFor(item.versionId),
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
