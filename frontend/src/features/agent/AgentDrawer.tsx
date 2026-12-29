import { useState, useRef, useEffect, useSyncExternalStore } from "react";
import { transientStore } from "../../app/transientStore";
import { useAgent, useTask, useView, useVoice } from "../../app/store";
import { MessageBubble } from "./MessageBubble";
import { ProposeCard } from "./ProposeCard";
import { AgentTraceStrip } from "../voice/AgentTraceStrip";

function StreamingReply() {
  const { reply } = transientStore;
  const text = useSyncExternalStore(
    reply.subscribe,
    reply.getSnapshot,
    reply.getSnapshot,
  );
  return text ? <MessageBubble message={{ text }} /> : null;
}

function Replies() {
  const {
    agent: { step, proposal },
    cancel,
  } = useAgent();
  const { task } = useTask();
  const { display } = useView();
  const [history, setHistory] = useState(false);
  const messages = useRef<HTMLDivElement>(null);
  const start = task.history.findLastIndex((entry) =>
    entry.text.startsWith("你 · "),
  );
  const turn = task.history.slice(start + 1);
  // 换款后旧组合的讲解与依据留在历史，避免误当成对新组合的说明。
  const latest = turn.findLastIndex((entry) => !!entry.result);
  const revised =
    latest > 0 && turn.slice(0, latest).some((entry) => entry.result);
  const offset = history ? 0 : start + 1 + (revised ? latest : 0);
  const shown = task.history.slice(offset);
  const close = () => display({ agent: false });
  useEffect(() => {
    if (messages.current)
      messages.current.scrollTop = history ? messages.current.scrollHeight : 0;
  }, [history, start]);
  return (
    <section
      id="guide-replies"
      className="float-dialog"
      role="region"
      aria-label="智能导购浮窗"
    >
      <div className="float-dialog-head">
        <svg
          width="24"
          height="24"
          viewBox="0 0 24 24"
          fill="none"
          stroke="currentColor"
          strokeWidth="1.9"
          strokeLinecap="round"
          aria-hidden
        >
          <path d="M3 10v4m4.5-9v14M12 2v20m4.5-15v10M21 9v6" />
        </svg>
        <h3>KeyMind 导购</h3>
        {!history && latest >= 0 && turn[latest].result?.items.length === 2 && (
          <small>临时对比</small>
        )}
        <div className="reply-tools">
          {!history && <AgentTraceStrip />}
          {(start > 0 || revised) && (
            <button
              type="button"
              className="history-toggle"
              aria-pressed={history}
              onClick={() => setHistory(!history)}
            >
              {history ? "本轮" : "历史"}
            </button>
          )}
          <button
            type="button"
            className="dock-icon"
            onClick={close}
            aria-label="收起对话浮窗"
            title="收起"
          >
            <svg
              width="18"
              height="18"
              viewBox="0 0 18 18"
              stroke="currentColor"
              strokeWidth="1.5"
              aria-hidden
            >
              <path d="M2 9h14" />
            </svg>
            <span className="sr-only">收起 ⌄</span>
          </button>
          <button
            type="button"
            className="dock-icon"
            onClick={() => {
              cancel();
              close();
            }}
            aria-label="停止并关闭回复"
            title="停止并关闭"
          >
            <svg
              width="18"
              height="18"
              viewBox="0 0 18 18"
              stroke="currentColor"
              strokeWidth="1.5"
              aria-hidden
            >
              <path d="M3 3l12 12M15 3 3 15" />
            </svg>
          </button>
        </div>
      </div>
      <div ref={messages} className="float-messages" aria-live="polite">
        {!shown.length && !step && !proposal && (
          <p className="guide-empty">
            输入预算、用途，或直接问「第一款和第五款有什么区别？」
          </p>
        )}
        {shown.map((entry, i) => (
          <MessageBubble key={offset + i} message={entry} />
        ))}
        <StreamingReply />
        <ProposeCard />
      </div>
      {step && (
        <div role="status" className="float-status">
          <span>{step}</span>
          <button type="button" onClick={cancel}>
            停止
          </button>
        </div>
      )}
    </section>
  );
}

export function AgentDrawer() {
  const { view } = useView();
  const { voiceActive } = useVoice();
  return view.agent && !voiceActive ? <Replies /> : null;
}
