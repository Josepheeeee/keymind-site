import { useEffect, useRef } from "react";
import { useAgent, useTask, useView, useVoice } from "../../app/store";
import { AgentDrawer } from "../agent/AgentDrawer";
import { VoiceHud } from "../voice/VoiceHud";
import { ErrorBoundary } from "../../components/ErrorBoundary";
import "./composer.css";

function ComposerIcon({
  icon,
}: {
  icon: "wave" | "mic" | "send" | "keyboard";
}) {
  return (
    <svg
      width="24"
      height="24"
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="1.8"
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
    >
      {icon === "wave" ? (
        <path d="M3 10v4m4.5-9v14M12 2v20m4.5-15v10M21 9v6" />
      ) : icon === "mic" ? (
        <>
          <rect x="8.5" y="2" width="7" height="13" rx="3.5" />
          <path d="M5 11a7 7 0 0 0 14 0M12 18v4" />
        </>
      ) : icon === "keyboard" ? (
        <>
          <rect x="1" y="5" width="22" height="14" rx="3" />
          <path d="M5 9h.1M8.5 9h.1M12 9h.1M15.5 9h.1M19 9h.1M5 12h.1M8.5 12h.1M12 12h.1M15.5 12h.1M19 12h.1M8 15.5h8" />
        </>
      ) : (
        <path d="M12 20V4m-7 7 7-7 7 7" />
      )}
    </svg>
  );
}

export function CompareDock() {
  const { task, features } = useTask();
  const { view, display, warn } = useView();
  const { voiceActive, start, toText, dismissListenCard } = useVoice();
  const { agent, send } = useAgent();
  const input = useRef<HTMLInputElement>(null);
  const dock = useRef<HTMLElement>(null);
  const hasText = !!view.input.trim();
  const lastQuestion = view.agent
    ? task.history
        .findLast((entry) => entry.text.startsWith("你 · "))
        ?.text.slice(4)
    : undefined;
  const voiceInfo = !features.voice
    ? "语音暂不可用，请打字"
    : [
        features.voiceMode === "cloud" ? "百炼云端" : "本地识别",
        features.voiceModel,
      ]
        .filter(Boolean)
        .join(" · ");

  // 移动浏览器的软键盘可能只缩小 visualViewport。避免固定输入栏被键盘遮挡。
  useEffect(() => {
    const viewport = window.visualViewport;
    if (!viewport) return;
    const fit = () => {
      if (viewport.scale !== 1) return;
      const bottom = Math.max(
        0,
        window.innerHeight - viewport.height - viewport.offsetTop,
      );
      dock.current?.style.setProperty("--dock-keyboard", bottom + "px");
      dock.current?.style.setProperty(
        "--dock-viewport",
        viewport.height + "px",
      );
    };
    fit();
    viewport.addEventListener("resize", fit);
    viewport.addEventListener("scroll", fit);
    return () => {
      viewport.removeEventListener("resize", fit);
      viewport.removeEventListener("scroll", fit);
    };
  }, []);

  useEffect(() => {
    if (!view.agent || view.dialog || view.feedback || view.detail) return;
    const escape = (event: KeyboardEvent) => {
      if (
        event.key !== "Escape" ||
        event.isComposing ||
        document.querySelector("dialog[open]")
      )
        return;
      display({ agent: false });
      input.current?.focus({ preventScroll: true });
    };
    window.addEventListener("keydown", escape);
    return () => window.removeEventListener("keydown", escape);
  }, [view.agent, view.dialog, view.feedback, view.detail, display]);

  return (
    <footer ref={dock} className="command-dock" aria-label="导购输入">
      <AgentDrawer />
      <ErrorBoundary
        resetKey={voiceActive}
        onError={() => {
          if (voiceActive) toText();
          else dismissListenCard();
          warn("语音界面暂不可用，已切换到文字输入。");
          requestAnimationFrame(() =>
            input.current?.focus({ preventScroll: true }),
          );
        }}
        fallback={() => null}
      >
        <VoiceHud />
      </ErrorBoundary>
      {!voiceActive && (
        <form
          className="float-input-bar"
          onSubmit={(event) => {
            event.preventDefault();
            if (!hasText) return;
            input.current?.blur();
            send();
          }}
        >
          <button
            type="button"
            className={
              "dock-icon dock-conversation" + (agent.step ? " is-busy" : "")
            }
            aria-expanded={view.agent}
            title="智能导购对话"
            aria-label="智能导购对话"
            onClick={() => display({ agent: !view.agent })}
          >
            <ComposerIcon icon="wave" />
            <span className="sr-only">智能导购对话</span>
          </button>
          <input
            ref={input}
            id="guide-input"
            type="text"
            autoComplete="off"
            enterKeyHint="send"
            aria-label="输入预算、用途或参数问题"
            value={view.input}
            placeholder={lastQuestion || "输入预算、用途或参数问题…"}
            onChange={(event) => display({ input: event.target.value })}
          />
          {hasText ? (
            <button
              type="submit"
              className="dock-icon dock-primary"
              title="发送"
              aria-label="发送"
            >
              <ComposerIcon icon="send" />
              <span className="sr-only">发送 ↵</span>
            </button>
          ) : (
            <>
              <button
                type="button"
                className="dock-icon dock-keyboard"
                aria-label="使用键盘输入"
                title="使用键盘输入"
                onClick={() => input.current?.focus({ preventScroll: true })}
              >
                <ComposerIcon icon="keyboard" />
              </button>
              <button
                type="button"
                className="dock-icon dock-primary"
                disabled={!features.voice}
                title={voiceInfo}
                aria-label="语音筛选"
                aria-description={voiceInfo}
                onClick={() => void start()}
              >
                <ComposerIcon icon="mic" />
              </button>
            </>
          )}
        </form>
      )}
    </footer>
  );
}
