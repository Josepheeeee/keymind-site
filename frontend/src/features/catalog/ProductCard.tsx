import type { Item } from "./types";
import { CartButton } from "../compare/ShoppingCart";
import { ProductArt } from "./ProductArt";
import { money, groups, label } from "./formatters";
import { useTask, useView } from "../../app/store";
import { SoundPlayer } from "../compare/SoundPlayer";
export function PickButton({ item }: { item: Item }) {
  const {
    task: { picks },
    pick,
  } = useTask();
  const {
    view: { side },
  } = useView();

  return (
    <button
      aria-pressed={picks.includes(item.versionId)}
      disabled={
        (side === undefined &&
          picks.length === 2 &&
          !picks.includes(item.versionId)) ||
        (side !== undefined && picks.includes(item.versionId))
      }
      onClick={() => pick(item)}
    >
      {picks.includes(item.versionId)
        ? "✓ 已加入"
        : side != null
          ? "换成这款"
          : "＋ 对比"}
    </button>
  );
}

export function Price({ item }: { item: Item }) {
  return (
    <div>
      <small>
        参考小计{item.category === "switch" ? " · " + item.units + " 包" : ""}
      </small>
      <strong className="block price-value">{money(item.subtotalFen)}</strong>
    </div>
  );
}
export function ProductCard({
  item,
  position,
}: {
  item: Item;
  position: number;
}) {
  const { display } = useView();
  const specs = Object.keys(groups[item.category])
    .slice(0, 3)
    .map((field) => {
      if (field === "wireless")
        return item.wireless == null
          ? "连接未知"
          : item.wireless
            ? "无线"
            : "仅有线";
      if (field === "packSize") return item.packSize + " 颗/包";
      if (field === "units") return item.units + " 包";
      if (field === "quiet" && item.quiet != null)
        return item.quiet ? "静音轴" : "非静音轴";
      return label(item[field]);
    });
  return (
    <article className="product-card" data-id={item.versionId}>
      <button
        className="picture"
        aria-label={"查看 " + item.versionId}
        onClick={() => display({ detail: item })}
      >
        <ProductArt item={item} />
        <span className="plate-index">
          {String(position).padStart(2, "0")}　/　{item.versionId}
        </span>
      </button>
      <CartButton item={item} />
      <div className="bar card-title">
        <h3>{item.name}</h3>
        <strong>{money(item.subtotalFen)}</strong>
      </div>
      <div className="bar card-detail">
        <small>{specs.join("　/　")}</small>
        <PickButton item={item} />
      </div>
      {item.category !== "keycap" && <SoundPlayer item={item} scope="card" />}
    </article>
  );
}
