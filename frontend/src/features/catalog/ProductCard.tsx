import type { Item } from "./types";
import { ProductArt, Summary } from "./ProductArt";
import { money } from "./formatters";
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
export function ProductCard({ item }: { item: Item }) {
  const { display } = useView();
  function trackSpotlight(event: React.MouseEvent<HTMLElement>) {
    const rect = event.currentTarget.getBoundingClientRect();
    event.currentTarget.style.setProperty(
      "--mx",
      `${Math.round(event.clientX - rect.left)}px`,
    );
    event.currentTarget.style.setProperty(
      "--my",
      `${Math.round(event.clientY - rect.top)}px`,
    );
  }
  return (
    <article
      className="product-card flex flex-col"
      onMouseMove={trackSpotlight}
    >
      <button
        className="picture"
        aria-label={"查看 " + item.versionId}
        onClick={() => display({ detail: item })}
      >
        <span className="font-mono">{item.versionId}</span>
        <span className="stage-hint font-mono" aria-hidden>
          详情 ↗
        </span>
        <ProductArt item={item} />
      </button>
      <h3 className="mt-3">{item.name}</h3>
      <Summary item={item} />
      <SoundPlayer item={item} />
      <div className="bar card-footer">
        <Price item={item} />
        <PickButton item={item} />
      </div>
    </article>
  );
}
