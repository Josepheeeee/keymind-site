import { CartButton } from "./ShoppingCart";
import { useState } from "react";
import { useTask, useAgent } from "../../app/store";
import type { Item, Result } from "../catalog/types";
import { ProductArt, Summary } from "../catalog/ProductArt";
import { Price } from "../catalog/ProductCard";
import { groups, money, label } from "../catalog/formatters";
import { SoundPlayer } from "./SoundPlayer";
import { DetailGallery } from "./DetailGallery";
import { V3Sections } from "./V3Sections";
import "./details-v3.css";

type Props = {
  variant: "full" | "compact" | "single";
  result: Pick<Result, "items"> & Partial<Pick<Result, "difference">>;
  change?: (index: number) => void;
};
function valueOf(item: Item, field: string) {
  if (field === "priceFen")
    return (
      money(item.priceFen) +
      (item.source === "website"
        ? " 官网"
        : item.source === "flagship"
          ? " 旗舰店"
          : "")
    );
  return label(item[field]);
}
export function CompareMatrix({ variant, result, change }: Props) {
  const [only, setOnly] = useState(false);
  const { choose } = useTask();
  const { ask } = useAgent();
  const [left, right] = result.items;
  if (!left) return <p>没有符合全部条件的商品，请放宽条件。</p>;
  const v3 = !!left.coreSpecs;
  const scope =
    variant === "single"
      ? "dialog"
      : variant === "compact"
        ? "reply"
        : "compare";
  const gap = result.difference;
  const comparable =
    right &&
    left.condition &&
    left.condition === right.condition &&
    left.dba != null &&
    right.dba != null &&
    gap?.dba != null;
  const sections = {
    规格: groups[left.category ?? right?.category] ?? {},
    报价: { priceFen: "官方参考价", verifiedAt: "核价日期" },
    声音: { configuration: "装机配置", dba: "声级 dBA", condition: "测量条件" },
  };
  function hide(field: string) {
    if (
      !only ||
      !right ||
      left[field] == null ||
      left[field] === "" ||
      left[field] === "未知" ||
      left[field] !== right[field]
    )
      return false;
    if (field === "priceFen")
      return !!left.source && left.source === right.source;
    return !["dba", "condition"].includes(field) || !!comparable;
  }
  return (
    <section
      className={[
        "matrix",
        variant,
        v3 && "matrix-v3",
        v3 && !right && variant === "compact" && "single",
      ]
        .filter(Boolean)
        .join(" ")}
    >
      {right && (
        <div className="bar matrix-heading">
          {variant === "full" ? <h1>手选对比</h1> : <b>版本对比</b>}
          <div className="difference font-mono">
            <span>
              {v3 ? "参考起价相差 " : "参考小计相差 "}
              {gap?.priceFen == null ? "未知" : money(gap.priceFen)}
            </span>
            {!v3 && (
              <span>
                {comparable
                  ? "同条件声级相差 " + gap.dba + " dBA"
                  : "声级不可比"}
              </span>
            )}
          </div>
          <label>
            <input
              type="checkbox"
              checked={only}
              onChange={() => setOnly(!only)}
            />
            只看差异
          </label>
        </div>
      )}
      <div className="pair">
        {result.items.map((item, index) => (
          <div
            key={item.versionId}
            className="pair-item"
            data-version={item.versionId}
          >
            {item.category && <CartButton item={item} />}
            {v3 && variant === "single" ? (
              <DetailGallery item={item} />
            ) : (
              item.category && <ProductArt item={item} scope={scope} />
            )}
            <div className="pair-caption">
              <div>
                <small className="font-mono" title={item.versionId}>
                  {item.versionId}
                </small>
                <h3>{item.name}</h3>
              </div>
              <Price item={item} />
            </div>
            {!v3 && <Summary item={item} />}
            {item.category === "switch" &&
              (item.curve?.startsWith("/api/v1/media/") ? (
                <figure>
                  <img
                    className="w-full object-contain"
                    src={item.curve}
                    alt={item.versionId + " 压力曲线"}
                  />
                  <figcaption>同版压力曲线</figcaption>
                </figure>
              ) : (
                <small>压力曲线未知</small>
              ))}
            <SoundPlayer item={item} scope={scope} />
            {item.reason && <p className="warning">{item.reason}</p>}
            <div className="actions mt-2">
              {item.category && (
                <button className="accent" onClick={() => choose(item)}>
                  选定这款
                </button>
              )}
              {change && (
                <button onClick={() => change(index)}>
                  换{index ? "右" : "左"}款
                </button>
              )}
            </div>
          </div>
        ))}
      </div>
      {v3 ? (
        <V3Sections items={result.items} diffOnly={only && !!right} />
      ) : (
        Object.entries(sections).map(([name, fields]) => {
          const rows = Object.entries(fields as Record<string, string>).filter(
            ([field]) => !hide(field),
          );
          return (
            rows.length > 0 && (
              <section key={name}>
                <h4>{name}</h4>
                {rows.map(([field, title]) => (
                  <div className="row" key={field}>
                    <button className="link" onClick={() => ask(title)}>
                      {title}
                    </button>
                    {result.items.map((item) => (
                      <span key={item.versionId}>{valueOf(item, field)}</span>
                    ))}
                  </div>
                ))}
              </section>
            )
          );
        })
      )}
    </section>
  );
}
