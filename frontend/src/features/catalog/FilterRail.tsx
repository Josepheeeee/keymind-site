import { useEffect, useState } from "react";
import { useTask, useView } from "../../app/store";
import { ActiveFilterChips } from "./ActiveFilterChips";
import { fields, v3Options } from "./formatters";
import type { Criteria } from "./types";
const swatchColors: Record<string, string> = {
  白色: "#f1f3f5",
  黑色: "#1a1d24",
  灰色: "#6e7687",
  蓝色: "#3b82f6",
  绿色: "#4d7c6f",
  紫色: "#8b5cf6",
  粉色: "#ec4899",
  红色: "#ef4444",
  橙色: "#ff5a1f",
  金色: "#eab308",
  棕色: "#925c36",
};

function KeyboardOptions() {
  const { criteria, manual } = useTask();
  const connection =
    criteria.wireless === "must" ? "wireless" : criteria.wireless;
  return (
    <>
      {(
        [
          "switchType",
          "caseMaterial",
          "mountStructure",
          "connectivity",
        ] as const
      ).map((field) => {
        return (
          <div key={field}>
            <h4>{fields[field]}</h4>
            <select
              aria-label={fields[field]}
              value={
                criteria[field] ??
                (field === "connectivity" ? connection : null) ??
                ""
              }
              onChange={({ currentTarget }) =>
                manual({ [field]: currentTarget.value || null })
              }
            >
              <option value="">不限</option>
              {Object.entries(v3Options[field]).map(([value, text]) => (
                <option key={value} value={value}>
                  {text}
                </option>
              ))}
            </select>
          </div>
        );
      })}
      {/* TEMP_TEST_ONLY */}
      <label className="toggle-row">
        <input
          type="checkbox"
          checked={criteria.hasAudio === true}
          onChange={({ currentTarget }) =>
            manual({ hasAudio: currentTarget.checked || null })
          }
        />
        {fields.hasAudio}{" "}
        <small className="v3-test-tag" aria-hidden="true">
          测试
        </small>
      </label>
      {(["hasKnob", "hasScreen"] as const).map((field) => (
        <label className="toggle-row" key={field}>
          <input
            type="checkbox"
            checked={criteria[field] === true}
            onChange={({ currentTarget }) =>
              manual({ [field]: currentTarget.checked || null })
            }
          />
          {field === "hasKnob" ? "带旋钮" : "带小屏"}
        </label>
      ))}
    </>
  );
}

export function FilterRail() {
  const {
    criteria,
    features,
    task: { category, compare },
    manual,
    defaults,
  } = useTask();
  const { display, view } = useView();
  const v3 = features.catalogMode === "v3";
  const layouts = ["", "60%", "65%", "75%", "TKL", "98%", "100%"];
  if (v3 && criteria.layout && !layouts.includes(criteria.layout))
    layouts.push(criteria.layout);
  const [quantityDraft, setQuantityDraft] = useState<string>();
  const [expanded, setExpanded] = useState(false);
  useEffect(() => {
    if (compare) setExpanded(false);
  }, [compare]);
  return (
    <aside
      className="settings"
      onKeyDown={(e) => {
        if (e.key === "Escape") setExpanded(false);
      }}
    >
      <button
        className="expand"
        aria-label="调整条件"
        title="调整条件"
        aria-expanded={expanded}
        onClick={() => setExpanded(!expanded)}
      >
        <svg viewBox="0 0 24 24" aria-hidden>
          <path d="M3 7h5m5 0h8M3 17h9m5 0h4" />
          <circle cx="10.5" cy="7" r="2.5" />
          <circle cx="14.5" cy="17" r="2.5" />
        </svg>
      </button>
      {expanded && (
        <div className="rail panel">
          <div className="bar">
            <button onClick={() => setExpanded(false)}>收起 ×</button>
            <button
              className="link"
              onClick={() => {
                defaults();
                setExpanded(false);
              }}
            >
              ↺ 恢复默认
            </button>
          </div>
          {!v3 && <ActiveFilterChips />}
          <h4>参考预算 / 元</h4>

          <div className="prices">
            {(["minFen", "maxFen"] as const).map((field) => (
              <input
                key={field}
                type="number"
                aria-label={fields[field]}
                min="0"
                step="0.01"
                placeholder={fields[field]}
                value={criteria[field] == null ? "" : criteria[field] / 100}
                onChange={(event) => {
                  const amount = event.target.valueAsNumber;
                  if (
                    event.target.validity.badInput ||
                    amount < 0 ||
                    event.target.validity.stepMismatch
                  ) {
                    display({ invalid: true });
                    return;
                  }
                  manual({
                    [field]: Number.isNaN(amount)
                      ? null
                      : Math.round(amount * 100),
                  });
                }}
              />
            ))}
          </div>
          {category === "keyboard" && (
            <>
              {v3 ? (
                <KeyboardOptions />
              ) : (
                <>
                  <h4>连接方式</h4>
                  <select
                    aria-label="连接方式"
                    value={criteria.wireless || ""}
                    onChange={(event) =>
                      manual({
                        wireless:
                          (event.target.value as Criteria["wireless"]) || null,
                      })
                    }
                  >
                    <option value="">不限连接</option>
                    <option value="must">必须无线</option>
                    <option value="wired_only">仅有线</option>
                  </select>
                </>
              )}
              <h4>配列</h4>
              <select
                aria-label="配列"
                value={criteria.layout || ""}
                onChange={(event) =>
                  manual({ layout: event.target.value || null })
                }
              >
                {layouts.map((field) => (
                  <option key={field} value={field}>
                    {field || "全部配列"}
                  </option>
                ))}
              </select>
              <label className="toggle-row">
                <input
                  type="checkbox"
                  checked={!!criteria.numpad}
                  onChange={(event) =>
                    manual({ numpad: event.target.checked || null })
                  }
                />
                独立数字区
              </label>
            </>
          )}
          {category === "switch" && (
            <label>
              所需颗数
              <input
                type="number"
                min="1"
                max="10000"
                required
                aria-invalid={view.invalid && quantityDraft !== undefined}
                value={
                  view.invalid && quantityDraft !== undefined
                    ? quantityDraft
                    : (criteria.requiredQty ?? 1)
                }
                onChange={({ currentTarget: input }) => {
                  if (!input.validity.valid) {
                    setQuantityDraft(input.value);
                    display({ invalid: true });
                    return;
                  }
                  setQuantityDraft(undefined);
                  manual({ requiredQty: input.valueAsNumber });
                }}
              />
            </label>
          )}
          {category === "keycap" ? (
            <select
              aria-label="材质"
              value={criteria.material || ""}
              onChange={(event) =>
                manual({ material: event.target.value || null })
              }
            >
              <option value="">不限材质</option>
              <option>PBT</option>
              <option>ABS</option>
            </select>
          ) : (
            <label className="toggle-row">
              <input
                type="checkbox"
                checked={!!criteria.quiet}
                onChange={(event) =>
                  manual({ quiet: event.target.checked || null })
                }
              />
              必须静音轴
            </label>
          )}
          {category !== "switch" && (
            <details open>
              <summary>色系</summary>
              <div className="swatch-grid">
                {[
                  "白色",
                  "黑色",
                  "灰色",
                  "蓝色",
                  "绿色",
                  "紫色",
                  "粉色",
                  "红色",
                  "橙色",
                  "金色",
                  "棕色",
                ].map((field) => (
                  <label className="swatch-chip" key={field}>
                    <input
                      type="checkbox"
                      checked={criteria.colors?.includes(field) || false}
                      onChange={(event) =>
                        manual({
                          colors: event.target.checked
                            ? [...(criteria.colors || []), field]
                            : criteria.colors?.filter(
                                (color) => color !== field,
                              ),
                        })
                      }
                    />
                    <span
                      className="swatch-dot"
                      style={{ background: swatchColors[field] }}
                      aria-hidden
                    />
                    <span>{field}</span>
                  </label>
                ))}
              </div>
            </details>
          )}
          <p className="note">
            {v3
              ? "真实商品台账 V3"
              : features.simulatedCatalog === false
                ? "正式快照"
                : features.simulatedCatalog
                  ? "内部联调 · 模拟商品、报价与声级"
                  : "目录状态待核对"}{" "}
            · {features.catalogRevision}。参考小计不含运费，不代表到手价。
          </p>
        </div>
      )}
    </aside>
  );
}
