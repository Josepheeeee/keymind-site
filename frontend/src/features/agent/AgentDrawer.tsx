import { useEffect, useRef } from "react";
import { useAgent, useTask, useView, useVoice } from "../../app/store";
import { MessageBubble } from "./MessageBubble";
import { ProposeCard } from "./ProposeCard";

const quickPrompts = [
  "500 元以内无线静音 75% 键盘",
  "适合写代码的安静机械键盘",
  "对比当前两款的手感与声级",
];

export function AgentDrawer() {
  const {
    agent: { step, proposal },
    send,
    cancel,
  } = useAgent();
  const { task, features, list } = useTask();
  const { view, display } = useView();
  const { listening, start } = useVoice();
  const messages = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (messages.current)
      messages.current.scrollTop = messages.current.scrollHeight;
  }, [task.history, proposal, view.agent, step]);

  if (!view.agent || listening) return null;

  const close = () => display({ agent: false });

  return (
    <section className="float-dialog" role="region" aria-label="智能导购浮窗">
      <div className="float-dialog-head">
        <div className="flex items-center gap-2.5 min-w-0">
          <span
            className={"dialog-orb" + (step ? " is-busy" : "")}
            aria-hidden
          />
          <h3>KeyMind 智能导购</h3>
          {list && (
            <span className="float-db-tag font-mono">
              库内实时命中 {list.total} 款
            </span>
          )}
        </div>
        <div className="flex items-center gap-2">
          {features.voice && (
            <button
              type="button"
              className="float-head-btn"
              onClick={() => void start()}
              title="切换语音筛选"
            >
              ☁ 语音
            </button>
          )}
          <button
            type="button"
            className="float-head-btn"
            onClick={close}
            aria-label="收起对话浮窗"
          >
            收起 ⌄
          </button>
        </div>
      </div>

      <div ref={messages} className="float-messages" aria-live="polite">
        {!features.agent ? (
          <p className="float-empty">模型未配置，手动筛选和对比仍可用。</p>
        ) : (
          !task.history.length && (
            <div className="float-welcome">
              <p>
                直接说出预算、配列、静音或用途，我会同步筛选当前完整商品库并给出对比建议。
              </p>
              <div className="float-quick-chips">
                {quickPrompts.map((prompt) => (
                  <button
                    key={prompt}
                    type="button"
                    className="quick-chip"
                    onClick={() => send(prompt)}
                  >
                    {prompt}
                  </button>
                ))}
              </div>
            </div>
          )
        )}
        {task.history.map((message, index) => (
          <MessageBubble key={index} message={message} />
        ))}
        <ProposeCard />
      </div>

      {step && (
        <div role="status" className="float-status">
          <span className="status-wave" aria-hidden>
            <i />
            <i />
            <i />
          </span>
          <span>{step}</span>
          <button
            type="button"
            className="float-head-btn ml-auto"
            onClick={cancel}
          >
            停止
          </button>
        </div>
      )}

      <form
        className="float-input-bar"
        onSubmit={(event) => {
          event.preventDefault();
          send();
        }}
      >
        <input
          className="flex-1"
          value={view.input}
          placeholder="输入预算、用途或参数问题，实时联动商品库筛选…"
          onChange={(event) => display({ input: event.target.value })}
        />
        <button className="accent" type="submit">
          发送 ↵
        </button>
      </form>
    </section>
  );
}
