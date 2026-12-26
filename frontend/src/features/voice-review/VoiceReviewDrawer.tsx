// TEMP_TEST_ONLY: 上线前移除此目录及 AppShell 中的入口。
import { useEffect, useState } from "react";
import { createPortal } from "react-dom";
import { useView } from "../../app/store";
import { Overlay } from "../../components/ConfirmDialog";
import { takeAudio, releaseAudio } from "../compare/playback";
import {
  audioUrl,
  deleteTraces,
  listTraces,
  type VoiceTrace,
} from "./voiceReviewApi";
import "./voice-review.css";

const statusLabels = {
  completed: "已完成",
  cancelled: "已取消",
  error: "异常",
  recording: "录音中",
};

const timestamp = new Intl.DateTimeFormat("zh-CN", {
  dateStyle: "medium",
  timeStyle: "medium",
  hour12: false,
});

function duration(ms: number) {
  const seconds = Math.floor(ms / 1000);
  return [Math.floor(seconds / 60), seconds % 60]
    .map((part) => String(part).padStart(2, "0"))
    .join(":");
}

function bindPlayer(player: HTMLAudioElement | null) {
  if (!player) return;
  return () => {
    player.pause();
    releaseAudio(player);
  };
}

function VoiceReviewDrawer({ close }: { close: () => void }) {
  const { display } = useView();
  const [items, setItems] = useState<VoiceTrace[]>([]);
  const [busy, setBusy] = useState(true);
  const [error, setError] = useState("");

  async function refresh(signal?: AbortSignal) {
    setBusy(true);
    setError("");
    try {
      const traces = await listTraces(signal);
      if (!signal?.aborted) setItems(traces);
    } catch {
      if (!signal?.aborted) setError("未能读取录音，请刷新列表。");
    } finally {
      if (!signal?.aborted) setBusy(false);
    }
  }

  useEffect(() => {
    const controller = new AbortController();
    void refresh(controller.signal);
    return () => controller.abort();
  }, []);

  function remove(trace: VoiceTrace | null) {
    display({
      dialog: {
        title: trace ? "删除这条录音？" : "清空全部录音？",
        description: trace
          ? "将一并删除本条录音、转写和调试日志，删除后不可恢复。"
          : "将清空此服务保存的全部录音、转写和调试日志，删除后不可恢复。",
        danger: true,
        accept: async () => {
          setBusy(true);
          setError("");
          try {
            const conflict = await deleteTraces(trace ? trace.traceId : null);
            if (conflict) setError(conflict);
            else
              setItems((current) =>
                trace
                  ? current.filter((item) => item.traceId !== trace.traceId)
                  : [],
              );
          } catch {
            setError("未能删除录音，请刷新列表后重试。");
          } finally {
            setBusy(false);
          }
        },
      },
    });
  }

  return (
    <Overlay drawer title="录音回听" close={close}>
      <section className="voice-review">
        <header>
          <div className="bar">
            <h2>录音回听</h2>
            <button aria-label="关闭录音回听" onClick={close}>
              关闭 ×
            </button>
          </div>
          <strong className="voice-review-badge">
            测试阶段临时工具 · 上线前移除
          </strong>
          <div className="bar">
            <button disabled={busy} onClick={() => void refresh()}>
              刷新列表
            </button>
            <button
              className="voice-review-delete"
              disabled={busy || !items.length}
              onClick={() => remove(null)}
            >
              一键清空全部录音
            </button>
          </div>
          {error && (
            <p className="warning" role="alert">
              {error}
            </p>
          )}
        </header>
        {busy && <p role="status">正在更新录音列表…</p>}
        {!busy && !items.length && !error && <p className="empty">暂无录音</p>}
        <ul>
          {items.map((trace) => {
            const time = timestamp.format(new Date(trace.createdAt));
            return (
              <li
                className="voice-review-item"
                key={trace.traceId}
                data-trace-id={trace.traceId}
              >
                <div className="bar">
                  <time dateTime={trace.createdAt}>{time}</time>
                  <span
                    className="voice-review-status"
                    data-status={trace.status}
                  >
                    {statusLabels[trace.status]}
                  </span>
                </div>
                <div className="voice-review-source">
                  <b>{duration(trace.durationMs)}</b>
                  <small>
                    {trace.provider} · {trace.model}
                  </small>
                </div>
                {trace.hasAudio && (
                  <audio
                    controls
                    preload="none"
                    ref={bindPlayer}
                    aria-label={"回听 " + time}
                    src={audioUrl(trace.traceId)}
                    onPlay={({ currentTarget }) => {
                      if (!currentTarget.paused) takeAudio(currentTarget);
                    }}
                  />
                )}
                <p>{trace.transcript || "未识别出有效文字"}</p>
                <div className="bar">
                  {trace.criteriaSummary && (
                    <strong>{trace.criteriaSummary}</strong>
                  )}
                  <button
                    className="voice-review-delete link"
                    disabled={busy}
                    onClick={() => remove(trace)}
                  >
                    删除
                  </button>
                </div>
              </li>
            );
          })}
        </ul>
      </section>
    </Overlay>
  );
}

export function VoiceReviewEntry() {
  const [open, setOpen] = useState(false);
  return (
    <>
      <small>录音单独保存在服务端，取消或异常也会留存。请在回听中删除。</small>
      <button
        onClick={(event) => {
          const menu = event.currentTarget.closest("details");
          if (menu) {
            menu.open = false;
            menu.querySelector("summary")?.focus();
          }
          setOpen(true);
        }}
      >
        录音回听（测试）
      </button>
      {open &&
        createPortal(
          <VoiceReviewDrawer close={() => setOpen(false)} />,
          document.body,
        )}
    </>
  );
}
