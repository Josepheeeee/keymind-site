import type { Item } from "./types";
import { CartButton } from "../compare/ShoppingCart";
import { ProductArt } from "./ProductArt";
import {
  money,
  groups,
  label,
  formatPriceRange,
  priceBasisLabel,
  specChips,
} from "./formatters";
import { SpecKnowledgePopover } from "./SpecKnowledgePopover";
import { useTask, useView } from "../../app/store";
import { PlayButton, SoundPlayer } from "../compare/SoundPlayer";
import "./cards-v3.css";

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
  if (item.simulated === false) {
    const basis = priceBasisLabel(item);
    return (
      <div className="v3-price">
        <strong>{formatPriceRange(item)}</strong>
        {basis !== "待核价" && <small>{basis}</small>}
      </div>
    );
  }
  return (
    <div>
      <small>
        参考小计{item.category === "switch" ? " · " + item.units + " 包" : ""}
      </small>
      <strong className="block price-value">{money(item.subtotalFen)}</strong>
    </div>
  );
}

function VersionCard({ item, position }: { item: Item; position: number }) {
  const { display } = useView();
  const open = () => display({ detail: item });
  // 服务端 name 已合并品牌、型号与版本，保留其去重结果。
  const variant = item.variantLabel;
  const title =
    variant && item.name.endsWith(" · " + variant)
      ? item.name.slice(0, -variant.length - 3)
      : item.name;
  const chips = specChips(item);
  const warning = item.unknownWarnings?.[0];

  return (
    <article className="product-card v3-card" data-id={item.versionId}>
      <div className="v3-cover">
        <button
          type="button"
          className="picture"
          aria-label={"查看 " + item.versionId}
          onClick={open}
        >
          <ProductArt item={item} scope="card" />
          <span className="plate-index">
            <b>{String(position).padStart(2, "0")}</b>
            <span title={item.versionId}>{item.versionId}</span>
          </span>
        </button>
        <PlayButton item={item} scope="card" />
      </div>
      <CartButton item={item} />
      <div className="v3-card-heading">
        <div>
          <h3 className="v3-card-title">
            <button type="button" onClick={open}>
              {title}
            </button>
          </h3>
          {variant && <p className="v3-card-version">{variant}</p>}
        </div>
        <Price item={item} />
      </div>
      {chips.length > 0 && (
        <div className="v3-card-specs">
          {chips.map(({ key, label, filter }) => (
            <SpecKnowledgePopover
              className="v3-chip"
              key={key}
              term={label}
              filter={filter}
            >
              {label}
            </SpecKnowledgePopover>
          ))}
        </div>
      )}
      {item.matchSummary && <p className="v3-summary">{item.matchSummary}</p>}
      {warning && (
        <p className="v3-warning" title={item.unknownWarnings?.join(" · ")}>
          {warning}
        </p>
      )}
      <div className="v3-card-controls">
        <SoundPlayer item={item} scope="card" />
        <PickButton item={item} />
      </div>
    </article>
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
  if (item.simulated === false)
    return <VersionCard item={item} position={position} />;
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
