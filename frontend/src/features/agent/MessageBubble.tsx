import { useState, useEffect } from "react";
import { useTask, useAgent } from "../../app/store";
import type { Message } from "../catalog/types";
import { money, activeFields, describe } from "../catalog/formatters";
import { CompareMatrix } from "../compare/CompareMatrix";
import { ProposeCard } from "./ProposeCard";
function Reference({
  sourceId,
  passageId,
}: {
  sourceId: string;
  passageId: string;
}) {
  const [summary, setSummary] = useState<string>();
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
        .then(async (res) => (res.ok ? (await res.json()).summary : ""))
        .then((text) => {
          if (!signal.aborted) setSummary(text);
        })
        .catch(() => {
          if (!signal.aborted) setSummary("");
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
  if (!summary)
    return (
      <small>
        {summary === undefined ? "核对出处中…" : "依据已撤销或暂不可用"}
      </small>
    );
  return (
    <blockquote>
      {summary}
      <br />
      <small className="font-mono">
        {sourceId} / {passageId}
      </small>
    </blockquote>
  );
}
export function MessageBubble({ message }: { message: Message }) {
  const { writePicks } = useTask();
  const { review } = useAgent();
  const { text, result, refs, clarify } = message;
  return (
    <div className="message">
      {text.split("```").map((part, index) =>
        index % 2 ? (
          <pre key={index}>{part}</pre>
        ) : (
          <p key={index} className={text.startsWith("你 ·") ? "question" : ""}>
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
          <small>
            {result.items.some((item) => item.simulated) && "联调样本 · "}
            {activeFields(result.criteria ?? {})
              .map(([key, value]) => describe(key, value))
              .join(" · ")}
          </small>
          {result.tradeoff && <p>{result.tradeoff}</p>}
          <CompareMatrix
            result={result}
            variant="compact"
            change={
              result.alternative ? (index) => review(result, index) : undefined
            }
          />
          {result.alternative && (
            <p>
              备选 {result.alternative.versionId} · {result.alternative.name} ·{" "}
              {money(result.alternative.subtotalFen)}
            </p>
          )}
          {result.items.length > 0 && (
            <div className="actions">
              <button
                disabled={result.items.some((item) => !item.category)}
                onClick={() =>
                  writePicks(result.items.map((item) => item.versionId))
                }
              >
                写入手选
              </button>
              <button onClick={() => review(result)}>核对当前价</button>
            </div>
          )}
        </>
      )}
    </div>
  );
}
