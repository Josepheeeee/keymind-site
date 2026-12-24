import { useEffect, useRef, useState } from "react";
import { useTask, useView } from "../../app/store";
import type { Item } from "../catalog/types";

let current: HTMLAudioElement | null = null;
export function SoundPlayer({ item }: { item: Item }) {
  const { temporary } = useTask();
  const { display } = useView();
  const audio = useRef<HTMLAudioElement>(null);
  const [playing, setPlaying] = useState(false);
  const [progress, setProgress] = useState(0);
  const [failed, setFailed] = useState(false);
  useEffect(() => {
    const element = audio.current;
    return () => {
      element?.pause();
      if (element === current) current = null;
    };
  }, [item.recording]);
  const source = item.recording;
  if (
    !source ||
    !URL.canParse(source, location.href) ||
    new URL(source, location.href).origin !== location.origin
  )
    return (
      <div>
        <small className="sound-empty">⊘ 暂无同版录音</small>
        {item.category && !temporary && (
          <button
            className="link"
            onClick={() =>
              display({
                feedback: { versionId: item.versionId, kind: "missing" },
              })
            }
          >
            申请补录
          </button>
        )}
      </div>
    );
  function toggle() {
    const element = audio.current!;
    if (!failed && !element.paused) {
      element.pause();
      return;
    }
    if (current !== element) current?.pause();
    current = element;
    if (failed) {
      element.load();
      setFailed(false);
    }
    element.play().catch((error) => {
      if (error.name !== "AbortError") setFailed(true);
    });
  }
  const bars = [5, 11, 7, 13, 9, 12, 6];
  return (
    <div className={"sound" + (playing ? " is-playing" : "")}>
      <audio
        aria-label={item.versionId + " 同版录音"}
        ref={audio}
        preload="none"
        src={source}
        onPlay={() => setPlaying(true)}
        onPause={() => setPlaying(false)}
        onError={() => setFailed(true)}
        onTimeUpdate={({ currentTarget }) =>
          setProgress(currentTarget.currentTime / currentTarget.duration || 0)
        }
      />
      <div className="flex items-center gap-2">
        <button className="sound-btn" onClick={toggle}>
          {failed ? "↺ 重试" : playing ? "❚❚ 暂停" : "▶ 试听"}
        </button>
        <span className="sound-bars" aria-hidden>
          {bars.map((height, index) => (
            <i
              key={index}
              style={
                {
                  "--bar-h": `${height}px`,
                  "--bar-delay": `${index * 85}ms`,
                } as React.CSSProperties
              }
            />
          ))}
        </span>
        <input
          type="range"
          aria-label={item.versionId + " 试听进度"}
          min="0"
          max="1"
          step=".001"
          value={progress}
          style={
            {
              "--km-progress": `${Math.round(progress * 100)}%`,
            } as React.CSSProperties
          }
          onChange={(event) => {
            const player = audio.current!;
            if (Number.isFinite(player.duration))
              player.currentTime = player.duration * event.target.valueAsNumber;
          }}
        />
      </div>
      <label className="flex items-center gap-2 text-xs">
        音量
        <input
          aria-label={item.versionId + " 播放音量"}
          type="range"
          min="0"
          max="1"
          step="0.01"
          defaultValue="1"
          onChange={(event) => {
            audio.current!.volume = event.target.valueAsNumber;
          }}
        />
      </label>
      {failed && (
        <p role="alert" className="mt-2">
          播放异常{" "}
          <button
            disabled={temporary}
            onClick={() =>
              display({
                feedback: { versionId: item.versionId, kind: "playback" },
              })
            }
          >
            反馈资料
          </button>
        </p>
      )}
      <small className="sound-note">
        实测 {item.dba == null ? "未知" : item.dba + " dBA"} ·
        试听音量仅影响播放
      </small>
    </div>
  );
}
