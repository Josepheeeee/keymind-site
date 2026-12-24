import { useVoice, useTask } from "../../app/store";
import { activeFields, describe } from "../catalog/formatters";

export function VoiceHud() {
  const { listening, voice, undo, toText, finish, endVoice } = useVoice();
  const { features } = useTask();
  if (!listening) return null;

  return (
    <section className="float-dialog voice-popover" aria-label="语音筛选浮窗">
      <div className="float-dialog-head">
        <b className="hud-live-badge">
          <span className="hud-live-dot" aria-hidden />
          语音实时筛选 · 直接联动全库
        </b>
        <div className="flex items-center gap-3">
          <div className="meter" aria-label="麦克风电平">
            {[0.35, 0.65, 1, 0.75, 0.95, 0.55, 0.8, 0.45, 0.3].map(
              (scale, index) => (
                <i
                  key={index}
                  style={{
                    height: 5 + 22 * scale * (voice.onset ? 1 : voice.level),
                  }}
                />
              ),
            )}
          </div>
          <button
            type="button"
            className="float-head-btn"
            onClick={endVoice}
            aria-label="收起并取消语音"
          >
            收起 ⌄
          </button>
        </div>
      </div>

      <div className="subtitle" aria-live="polite">
        {voice.final}{" "}
        <em>
          {voice.partial ||
            (!voice.final ? "正在聆听，请直接说出筛选条件…" : "")}
        </em>
      </div>

      {voice.preview && (
        <div className="voice-telemetry font-mono">
          <span className="float-db-tag">
            全库实时命中 {voice.preview.total} 款
          </span>
          <span className="voice-criteria-text">
            {activeFields(voice.draft ?? {})
              .map(([key, value]) => describe(key, value))
              .join(" · ") || "当前不限条件"}
          </span>
        </div>
      )}

      {voice.preview?.total === 0 && (
        <p className="warning mt-2">
          当前零匹配，可以继续口述放宽条件或撤销一步。
        </p>
      )}

      <div className="actions mt-3">
        <button type="button" onClick={undo}>
          撤销一步
        </button>
        <button type="button" onClick={toText}>
          转文字编辑
        </button>
        <button
          type="button"
          className="accent"
          disabled={voice.finishing}
          onClick={finish}
        >
          {voice.finishing
            ? "正在定稿…"
            : features.agent
              ? "停录并确认"
              : "停录并转文字"}
        </button>
        <button type="button" className="ml-auto" onClick={endVoice}>
          取消本轮
        </button>
      </div>
    </section>
  );
}
