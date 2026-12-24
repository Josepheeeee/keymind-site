import { useState, useEffect } from "react";
import { useTask, useAgent } from "../../app/store";
import type { Message, Result } from "../catalog/types";
import { money, activeFields, describe } from "../catalog/formatters";
import { CompareMatrix } from "../compare/CompareMatrix";
import { ProductArt } from "../catalog/ProductArt";
import { SoundPlayer } from "../compare/SoundPlayer";
import { ProposeCard } from "./ProposeCard";

type Evidence = { summary: string; claimIds: string[] };

function Reference({
  sourceId,
  passageId,
}: {
  sourceId: string;
  passageId: string;
}) {
  const [evidence, setEvidence] = useState<Evidence | null>();
  useEffect(() => {
    let controller: AbortController | undefined;
    const refresh = () => {
      controller?.abort();
      controller = new AbortController();
      const { signal } = controller;
      fetch(
        "/api/v1/knowledge/reference?" +
          new URLSearchParams({ sourceId, passageId }),
        { signal },
      )
        .then(async (res) => (res.ok ? await res.json() : null))
        .then((card) => {
          if (!signal.aborted) setEvidence(card);
        })
        .catch(() => {
          if (!signal.aborted) setEvidence(null);
        });
    };
    refresh();
    window.addEventListener("focus", refresh);
    const timer = setInterval(refresh, 30000);
    return () => {
      clearInterval(timer);
      window.removeEventListener("focus", refresh);
      controller?.abort();
    };
  }, [sourceId, passageId]);
  if (!evidence?.summary)
    return (
      <small>
        {evidence === undefined ? "核对出处中…" : "依据已撤销或暂不可用"}
      </small>
    );
  // RAG 事件的已核验摘要就是回答正文，展开后再查看依据编号。
  return (
    <div>
      <p>{evidence.summary}</p>
      <details className="guide-reference">
        <summary>
          <svg
            width="19"
            height="19"
            viewBox="0 0 20 20"
            stroke="currentColor"
            strokeWidth="1.4"
            fill="none"
            strokeLinejoin="round"
            aria-hidden
          >
            <path d="M10 5C6 2 3 3 1.5 3.5V16Q6 15 10 17Q14 15 18.5 16V3.5Q14 2 10 5V17" />
          </svg>
          来源　{sourceId}
          <span aria-hidden>⌄</span>
        </summary>
        <p className="guide-meta">
          段落 {passageId}
          {evidence.claimIds?.length > 0 &&
            " · 依据 " + evidence.claimIds.join("、")}
        </p>
      </details>
    </div>
  );
}

function Compared({ result }: { result: Result }) {
  const { task, writePicks, addToCart } = useTask();
  const { review } = useAgent();
  const [expanded, setExpanded] = useState(false);
  const { items, alternative } = result;
  if (!items.length) return null;
  const replace = alternative
    ? (index: number) => review(result, index)
    : undefined;
  return (
    <>
      {expanded ? (
        <CompareMatrix result={result} variant="compact" change={replace} />
      ) : (
        <div className="pair guide-pair">
          {items.map((item, index) => {
            const inCart = task.cart?.some(
              (entry) => entry.versionId === item.versionId,
            );
            const spec = [item.layout, item.switchName, item.material].filter(
              (value) => typeof value === "string",
            );
            return (
              <div key={item.versionId} className="guide-product">
                <div className="guide-product-head">
                  {item.category && <ProductArt item={item} />}
                  <div className="guide-product-copy">
                    <b>{item.name}</b> <small>{item.versionId}</small>
                    <p>{[...spec, money(item.subtotalFen)].join(" / ")}</p>
                  </div>
                  {item.category && (
                    <button
                      className="guide-cart"
                      type="button"
                      aria-label={
                        item.versionId +
                        (inCart ? " 已加入购物车" : " 加入购物车")
                      }
                      title={inCart ? "已加入购物车" : "加入购物车"}
                      disabled={inCart}
                      onClick={() => addToCart(item)}
                    >
                      {inCart ? "✓" : "＋"}
                    </button>
                  )}
                </div>
                {item.category && <SoundPlayer item={item} />}
                {replace && (
                  <button
                    className="guide-swap"
                    type="button"
                    onClick={() => replace(index)}
                  >
                    换{index ? "右" : "左"}款
                  </button>
                )}
              </div>
            );
          })}
        </div>
      )}
      {alternative && (
        <p className="guide-meta">
          备选 {alternative.versionId} · {alternative.name} ·{" "}
          {money(alternative.subtotalFen)}
        </p>
      )}
      {result.tradeoff && <p className="guide-tradeoff">{result.tradeoff}</p>}
      <div className="guide-options">
        <button
          type="button"
          aria-expanded={expanded}
          onClick={() => setExpanded(!expanded)}
        >
          {expanded
            ? "收起详情"
            : items.length === 2
              ? "查看完整差异 ↗"
              : "查看详情 ↗"}
        </button>
        <button type="button" onClick={() => review(result)}>
          核对当前价
        </button>
        <button
          type="button"
          className="guide-commit"
          disabled={items.some((item) => !item.category)}
          onClick={() => writePicks(items.map((item) => item.versionId))}
        >
          写入手选
        </button>
      </div>
    </>
  );
}

export function MessageBubble({ message }: { message: Message }) {
  const { text, result, refs, clarify } = message;
  const meta =
    result &&
    activeFields(result.criteria ?? {})
      .map(([k, v]) => describe(k, v))
      .join(" · ");
  return (
    <div className="message">
      {text.split("```").map((part, index) =>
        index % 2 ? (
          <pre key={index}>{part}</pre>
        ) : (
          <p
            key={index}
            className={
              text.startsWith("你 ·")
                ? "question"
                : text.startsWith("站内资料 ·")
                  ? "guide-meta"
                  : ""
            }
          >
            {part}
          </p>
        ),
      )}
      {refs?.map((ref) => (
        <Reference
          key={JSON.stringify([ref.sourceId, ref.passageId])}
          sourceId={ref.sourceId}
          passageId={ref.passageId}
        />
      ))}
      {clarify && <ProposeCard clarify={clarify} />}
      {result && (
        <>
          {text && (meta || result.items.some((item) => item.simulated)) && (
            <small className="guide-meta">
              {[
                result.items.some((item) => item.simulated) ? "模拟商品" : "",
                meta,
              ]
                .filter(Boolean)
                .join(" · ")}
            </small>
          )}
          <Compared result={result} />
        </>
      )}
    </div>
  );
}
