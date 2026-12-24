import { useAgent, useTask, useView, useVoice } from "../../app/store";

function CloudVoiceIcon() {
  return (
    <svg
      width="19"
      height="19"
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="1.9"
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden
    >
      <path d="M17.5 19H7a4.5 4.5 0 0 1-.4-8.98A5.5 5.5 0 0 1 17.3 8.2 3.8 3.8 0 0 1 17.5 19Z" />
      <path d="M9.5 14v-2" />
      <path d="M12 15.2v-4.4" />
      <path d="M14.5 14v-2" />
    </svg>
  );
}

export function CompareDock() {
  const { task, pair, features, changePicks, update } = useTask();
  const { view, display } = useView();
  const { listening, start, endVoice } = useVoice();
  const {
    agent: { step },
  } = useAgent();
  const { picks, compare } = task;

  function toggleVoice() {
    if (listening) {
      endVoice();
    } else {
      void start();
    }
  }

  function toggleDialog() {
    display({ agent: !view.agent });
  }

  return (
    <footer className="command-dock" aria-label="底部控制浮岛">
      <div className="dock-left">
        <button
          type="button"
          className={"cloud-voice-btn" + (listening ? " is-active" : "")}
          disabled={!features.voice && !listening}
          aria-label="语音筛选"
          aria-pressed={listening}
          title={features.voice ? "语音实时筛选" : "语音暂不可用"}
          onClick={toggleVoice}
        >
          <span className="cloud-ring" aria-hidden />
          <CloudVoiceIcon />
        </button>

        <button
          type="button"
          className={"dialog-pill" + (view.agent ? " is-open" : "")}
          aria-expanded={view.agent}
          onClick={toggleDialog}
        >
          <span
            className={"dialog-orb" + (step ? " is-busy" : "")}
            aria-hidden
          />
          <span>
            {step ? step : view.agent ? "收起对话浮窗" : "智能导购对话"}
          </span>
          <span className="dialog-caret" aria-hidden>
            {view.agent ? "⌄" : "⌃"}
          </span>
        </button>
      </div>

      <div className="dock-divider" aria-hidden />

      <div className="dock-compare">
        <b className="dock-count">对比 {picks.length}/2</b>
        {picks.map((versionId, index) => (
          <button
            key={versionId}
            className="dock-item"
            onClick={() =>
              changePicks(picks.filter((entry) => entry !== versionId))
            }
          >
            <span className="font-mono">{versionId}</span>{" "}
            <em className="dock-item-name">{pair?.items[index]?.name}</em> ×
          </button>
        ))}
        {picks.length < 2 && (
          <span className="dock-slot-empty">
            {picks.length === 0 ? "选 2 款对比" : "再选 1 款"}
          </span>
        )}
        {picks.length === 2 && (
          <button
            className="dock-swap"
            onClick={() => changePicks([...picks].reverse(), compare)}
          >
            ⇄ 换位
          </button>
        )}
        {task.chosen && (
          <small className="font-mono dock-chosen">✓ {task.chosen}</small>
        )}
        <button
          disabled={picks.length !== 2 || listening}
          className="accent dock-go"
          onClick={() => {
            display({ side: undefined });
            update({ compare: !compare });
            scrollTo(0, 0);
          }}
        >
          {compare ? "返回总览" : "进入对比 →"}
        </button>
      </div>
    </footer>
  );
}
