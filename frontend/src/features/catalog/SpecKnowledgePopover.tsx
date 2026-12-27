import {
  useEffect,
  useId,
  useLayoutEffect,
  useRef,
  useState,
  type ReactNode,
} from "react";
import { useTask } from "../../app/store";
import { lookupKnowledge } from "../../services/api";
import type { Category, Criteria, KnowledgeCard } from "./types";
import "./cards-v3.css";

function Knowledge({ term, category }: { term: string; category: Category }) {
  const [card, setCard] = useState<KnowledgeCard | null>();
  useEffect(() => {
    const request = new AbortController();
    lookupKnowledge(term, category, request.signal)
      .then((result) => {
        if (!request.signal.aborted) setCard(result);
      })
      .catch(() => {
        if (!request.signal.aborted) setCard(null);
      });
    return () => request.abort();
  }, [term, category]);

  if (card === undefined) return <p>正在查找解释…</p>;
  if (!card) return <p>暂时无法读取科普，请稍后重试。</p>;
  if (!card.items.length) return <p>站内知识库暂未收录这项解释。</p>;
  return card.items.map((entry) => (
    <div key={entry.sourceId + "/" + entry.passageId}>
      {entry.title !== term && <b>{entry.title}</b>}
      <p>{entry.summary}</p>
      <small>
        来源　{entry.sourceId} · {entry.passageId}
      </small>
    </div>
  ));
}

type Props = {
  term: string;
  filter?: Criteria;
  children: ReactNode;
  className?: string;
};

export function SpecKnowledgePopover({
  term,
  filter,
  children,
  className,
}: Props) {
  const id = useId();
  const { task, manual } = useTask();
  const trigger = useRef<HTMLButtonElement>(null);
  const panel = useRef<HTMLDivElement>(null);
  const [open, setOpen] = useState(false);

  // 原生 popover 进入顶层，保留所属 dialog 的焦点与点击外部关闭行为。
  useLayoutEffect(() => {
    const box = panel.current;
    const anchor = trigger.current;
    if (!open || !box || !anchor) return;
    const place = () => {
      const rect = anchor.getBoundingClientRect();
      if (rect.bottom < 0 || rect.top > window.innerHeight) {
        box.hidePopover();
        return;
      }
      const gap = 10;
      const left = rect.left + (rect.width - box.offsetWidth) / 2;
      const rightmost =
        document.documentElement.clientWidth - box.offsetWidth - gap;
      const below = window.innerHeight - rect.bottom;
      const above = rect.top;
      const height = Math.max(below, above) - gap * 2;
      box.style.maxHeight = height + "px";
      box.style.left = Math.max(gap, Math.min(left, rightmost)) + "px";
      box.style.top =
        (below >= above ? rect.bottom + gap : above - box.offsetHeight - gap) +
        "px";
    };
    const escape = (event: KeyboardEvent) => {
      if (
        event.key !== "Escape" ||
        event.isComposing ||
        !box.matches(":popover-open")
      )
        return;
      event.preventDefault();
      event.stopPropagation();
      box.hidePopover();
      anchor.focus({ preventScroll: true });
    };
    place();
    box.focus({ preventScroll: true });
    const observer = new ResizeObserver(place);
    observer.observe(box);
    window.addEventListener("keydown", escape, true);
    window.addEventListener("scroll", place, true);
    window.addEventListener("resize", place);
    return () => {
      observer.disconnect();
      window.removeEventListener("keydown", escape, true);
      window.removeEventListener("scroll", place, true);
      window.removeEventListener("resize", place);
    };
  }, [open]);

  return (
    <>
      <button
        ref={trigger}
        type="button"
        className={className}
        aria-haspopup="dialog"
        aria-expanded={open}
        aria-controls={id}
        popoverTarget={id}
        onClick={(event) => event.stopPropagation()}
      >
        {children}
      </button>
      <div
        ref={panel}
        id={id}
        role="dialog"
        popover="auto"
        tabIndex={-1}
        aria-label={term + " 科普"}
        className="spec-popover"
        onToggle={(event) => setOpen(event.newState === "open")}
        onClick={(event) => event.stopPropagation()}
      >
        {open && (
          <>
            <div className="bar">
              <strong>{term}</strong>
              <button
                type="button"
                aria-label="关闭科普"
                onClick={() => panel.current?.hidePopover()}
              >
                ×
              </button>
            </div>
            <div aria-live="polite">
              <Knowledge key={term} term={term} category={task.category} />
            </div>
            {filter && (
              <button
                type="button"
                className="accent"
                onClick={() => {
                  panel.current?.hidePopover();
                  manual(filter);
                }}
              >
                按此条件筛选
              </button>
            )}
          </>
        )}
      </div>
    </>
  );
}
