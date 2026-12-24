import { memo } from "react";
import type { Item } from "./types";
import { groups, label } from "./formatters";
export const ProductArt = memo(function ProductArt({ item }: { item: Item }) {
  if (item.photo?.startsWith("/api/v1/media/"))
    return (
      <img
        className="art object-contain"
        src={item.photo}
        alt={item.name + " 同版实物图"}
      />
    );
  if (item.simulated === false) return <span>实物图暂不可用</span>;
  const wide = item.numpad,
    count = wide ? 19 : 15;
  const keys = [
    "ESC 1 2 3 4 5 6 7 8 9 0 - + ← DEL",
    "TAB Q W E R T Y U I O P [ ] ↵ ↑",
    "CAP A S D F G H J K L : ' ENTER ↑ ↓",
    "⇧ Z X C V B N M , . / ⇧ ← ↓ →",
    "CTRL ⌘ ALT — — — — — — ALT FN ⌘ ← ↓ →",
  ];
  if (["75%", "TKL", "98%", "100%"].includes(String(item.layout)))
    keys.unshift("ESC F1 F2 F3 F4 F5 F6 F7 F8 F9 F10 F11 F12 ◇ DEL");
  const bottom = keys.length - 1;
  return (
    <svg
      aria-label={item.name + " 示意图"}
      role="img"
      className="art"
      viewBox="0 0 400 166"
    >
      <g
        transform="translate(200 83) rotate(-5) skewX(6) translate(-200 -83)"
        fill={item.color}
      >
        {item.category === "keyboard" ? (
          <g
            transform={
              wide
                ? "translate(9 14) scale(.99)"
                : "translate(30 8) scale(1.12 1.06)"
            }
          >
            <rect
              y="7"
              width={count * 20 + 2}
              height={keys.length * 20 + 13}
              rx="9"
              style={{ filter: "brightness(.61)" }}
            />
            <rect
              width={count * 20 + 2}
              height={keys.length * 20 + 13}
              rx="9"
            />
            {keys.map((line, row) =>
              [...line.split(" "), ...(wide ? ["7", "8", "9", "+"] : [])].map(
                (key, column) => {
                  if (row === bottom && column > 3 && column < 9) return null;
                  const width = row === bottom && column === 3 ? 118 : 18;
                  return (
                    <g
                      key={row * 20 + column}
                      transform={`translate(${3 + column * 20} ${6 + 20 * row})`}
                    >
                      <rect
                        y="3"
                        width={width}
                        height="18"
                        rx="3"
                        fill="#293137"
                        opacity=".48"
                      />
                      <rect
                        width={width}
                        height="18"
                        rx="3"
                        fill={
                          (column === 0 && row === 0) || key === "ENTER"
                            ? "#29343a"
                            : column === 0 || row === bottom || column > 11
                              ? item.color
                              : "#fffdf7"
                        }
                      />
                      <path
                        d={`M2 2h${width - 4}`}
                        stroke="white"
                        opacity=".5"
                      />
                      <text
                        x={width / 2}
                        y="10"
                        textAnchor="middle"
                        fontSize="4.4"
                        fill={
                          key === "ESC" || key === "ENTER" ? "white" : "#26313a"
                        }
                      >
                        {column < 15
                          ? key
                          : ["0.↵↵", "123↵", "456+", "789+", "N/*-", "····"][
                              bottom - row
                            ][column - 15]}
                      </text>
                    </g>
                  );
                },
              ),
            )}
          </g>
        ) : (
          [0, 1, 2].map((row) => (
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
          ))
        )}
      </g>
    </svg>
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
