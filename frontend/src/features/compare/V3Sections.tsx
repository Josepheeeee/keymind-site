import type { Item, Narrative } from "../catalog/types";
import {
  formatCoreSpec,
  formatPriceRange,
  priceBasisLabel,
} from "../catalog/formatters";
import { SpecKnowledgePopover } from "../catalog/SpecKnowledgePopover";
import {
  coreSpecGroups,
  formatSourceTime,
  isKnownSpec,
  shouldShowSpec,
} from "./v3Specs";

function ReviewList({
  notes,
  title,
  limit,
}: {
  notes: Narrative[];
  title: string;
  limit: number;
}) {
  if (!notes.length) return <small>暂无{title}记录</small>;
  const reviews = notes.map((note, index) => (
    <details className="v3-review" key={index}>
      <summary>{note.text}</summary>
      <blockquote>
        {note.quote || "暂无原话摘录"}
        <cite>
          {note.sourceBvid ? "B 站 " + note.sourceBvid : "视频号未知"} ·{" "}
          {formatSourceTime(note.sourceTs)}
        </cite>
      </blockquote>
    </details>
  ));
  return (
    <>
      {reviews.slice(0, limit)}
      {reviews.length > limit && (
        <details className="v3-more-reviews">
          <summary>
            其余 {reviews.length - limit} 条{title}
          </summary>
          {reviews.slice(limit)}
        </details>
      )}
    </>
  );
}

const facets = [
  ["soundImpression", "听感印象", 1],
  ["pros", "优点", 2],
  ["cons", "缺点", 2],
] as const;

function Reviews({ items }: { items: Item[] }) {
  return (
    <section className="v3-reviews">
      <h3>真实评测口碑</h3>
      <small>点开评语查看视频原话和出处</small>
      {facets.map(([facet, title, limit]) => (
        <section key={facet} data-facet={facet}>
          <h4>{title}</h4>
          <div className="v3-columns">
            {items.map((item) => (
              <div key={item.versionId} data-version={item.versionId}>
                <ReviewList
                  notes={item.narratives?.[facet] ?? []}
                  title={title}
                  limit={limit}
                />
              </div>
            ))}
          </div>
        </section>
      ))}
    </section>
  );
}

function SpecValue({ item, field }: { item: Item; field: string }) {
  const spec = item.coreSpecs?.[field];
  if (!isKnownSpec(spec)) return <span className="v3-unknown">未知</span>;
  return (
    <span>
      {field === "price_fen"
        ? formatPriceRange(item) + " · " + priceBasisLabel(item)
        : formatCoreSpec(field, spec)}
    </span>
  );
}

function CoreSpecs({ items, diffOnly }: { items: Item[]; diffOnly: boolean }) {
  const [left, right] = items;
  const sections = Object.entries(coreSpecGroups).map(([group, specs]) => {
    const rows = Object.entries(specs).filter(([key]) => {
      // price_fen 仅包含区间下限，上限或依据有不同也要展示。
      if (
        key === "price_fen" &&
        right &&
        (left.priceMaxFen !== right.priceMaxFen ||
          left.priceBasis !== right.priceBasis)
      )
        return true;
      return shouldShowSpec(
        left.coreSpecs?.[key],
        right?.coreSpecs?.[key],
        diffOnly,
      );
    });
    if (!rows.length) return null;
    return (
      <section key={group}>
        <h4>{group}</h4>
        {rows.map(([key, title]) => (
          <div className="row" data-spec={key} key={key}>
            <div className="v3-term">
              <SpecKnowledgePopover term={title} className="link">
                {title}
              </SpecKnowledgePopover>
            </div>
            {items.map((item) => (
              <SpecValue key={item.versionId} field={key} item={item} />
            ))}
          </div>
        ))}
      </section>
    );
  });
  return (
    <section className="v3-specs">
      <h3>核心参数</h3>
      <small>
        {diffOnly
          ? "保留未知项，点击参数名查看科普"
          : "共 24 项，点击参数名查看科普"}
      </small>
      {sections.some(Boolean) ? sections : <p>两款的核心参数均相同。</p>}
    </section>
  );
}

function MoreSpecs({ item }: { item: Item }) {
  const specs = item.longTailSpecs ?? [];
  return (
    <details className="v3-tail" data-version={item.versionId}>
      <summary>更多特色细节（{specs.length} 项）</summary>
      {specs.length ? (
        <dl>
          {specs.map((spec, index) => (
            <div key={index}>
              <dt>{spec.key}</dt>
              <dd>{spec.value}</dd>
            </div>
          ))}
        </dl>
      ) : (
        <small>该版本暂无更多记录</small>
      )}
    </details>
  );
}

export function V3Sections({
  items,
  diffOnly,
}: {
  items: Item[];
  diffOnly: boolean;
}) {
  return (
    <>
      <Reviews items={items} />
      <CoreSpecs items={items} diffOnly={diffOnly} />
      <div className="v3-columns">
        {items.map((item) => (
          <MoreSpecs key={item.versionId} item={item} />
        ))}
      </div>
    </>
  );
}
