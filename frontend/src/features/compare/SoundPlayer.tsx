import { useLayoutEffect, useRef, useState } from "react";
import { useView } from "../../app/store";
import type { Item } from "../catalog/types";
import {
  notifyAudio,
  registerPlayback,
  releaseAudio,
  takeAudio,
  type PlaybackScope,
} from "./playback";
import "./sound.css";

export function SoundPlayer({
  item,
  scope,
}: {
  item: Item;
  scope: PlaybackScope;
}) {
  const { display } = useView();
  const button = useRef<HTMLButtonElement>(null);
  const audio = useRef<HTMLAudioElement>(null);
  const player = useRef<HTMLAudioElement | null>(null);
  const [playing, setPlaying] = useState(false);
  const [progress, setProgress] = useState(0);
  const [volume, setVolume] = useState(1);
  const [failed, setFailed] = useState(false);
  const failedRef = useRef(failed);
  failedRef.current = failed;
  const volumeRef = useRef(volume);
  volumeRef.current = volume;
  const recording =
    item.recording &&
    URL.canParse(item.recording, location.href) &&
    new URL(item.recording, location.href).origin === location.origin
      ? item.recording
      : undefined;
  const demo =
    !recording && item.simulated === true && item.category === "keyboard";
  const source = recording ?? (demo ? "/demo-typing.wav" : undefined);
  const { versionId } = item;

  useLayoutEffect(() => {
    setProgress(0);
    setPlaying(false);
    setFailed(false);
    if (!source) return;
    // 模拟练习音只供示意，不写入商品资料，也不作为同版录音报错。
    const element = audio.current ?? new Audio();
    player.current = element;
    element.volume = volumeRef.current;
    if (demo) {
      element.preload = "none";
      element.src = source;
    }
    function onPlay() {
      if (element.paused) return;
      notifyAudio(element, versionId, demo);
      setPlaying(true);
    }
    function pause() {
      notifyAudio(element);
      setPlaying(false);
    }
    function error() {
      pause();
      setFailed(true);
    }
    function progress() {
      setProgress(element.currentTime / element.duration || 0);
    }
    element.addEventListener("play", onPlay);
    element.addEventListener("playing", onPlay);
    element.addEventListener("seeked", onPlay);
    element.addEventListener("pause", pause);
    element.addEventListener("waiting", pause);
    element.addEventListener("ended", pause);
    element.addEventListener("error", error);
    element.addEventListener("timeupdate", progress);
    const unregister = registerPlayback({
      versionId,
      scope,
      isPlaying: () => !failedRef.current && !element.paused,
      play: () => play(element),
      scrollIntoView() {
        const control = button.current;
        if (!control) return;
        const rect = control.getBoundingClientRect();
        if (rect.top < 0 || rect.bottom > window.innerHeight - 90)
          control.scrollIntoView({ block: "center" });
      },
    });
    return () => {
      unregister();
      element.removeEventListener("play", onPlay);
      element.removeEventListener("playing", onPlay);
      element.removeEventListener("seeked", onPlay);
      element.removeEventListener("pause", pause);
      element.removeEventListener("waiting", pause);
      element.removeEventListener("ended", pause);
      element.removeEventListener("error", error);
      element.removeEventListener("timeupdate", progress);
      element.pause();
      releaseAudio(element);
      player.current = null;
    };
  }, [source, versionId, demo, scope]);

  function play(element: HTMLAudioElement) {
    takeAudio(element);
    if (failedRef.current) {
      element.load();
      setFailed(false);
    }
    element.play().catch((error) => {
      if (error.name !== "AbortError" && player.current === element) {
        notifyAudio(element);
        setPlaying(false);
        setFailed(true);
      }
    });
  }
  function toggle() {
    const element = player.current;
    if (!element) return;
    if (!failed && !element.paused) element.pause();
    else play(element);
  }
  return (
    <div className={"km-sound" + (playing ? " is-playing" : "")}>
      {recording && (
        <audio
          aria-label={versionId + " 同版录音"}
          ref={audio}
          preload="none"
          src={recording}
        />
      )}
      <div className="km-sound-line">
        {source && (
          <button
            ref={button}
            className="km-listen-btn"
            type="button"
            data-listen={versionId}
            data-playing={playing}
            onClick={toggle}
          >
            {failed
              ? "↺ 重试"
              : playing
                ? "❚❚ 暂停"
                : demo
                  ? "▷ 模拟试听"
                  : "▶ 试听"}
          </button>
        )}
        {!recording && (
          <span className="km-no-recording">
            暂无同版录音
            {item.category && (
              <button
                className="link"
                type="button"
                onClick={() =>
                  display({ feedback: { versionId, kind: "missing" } })
                }
              >
                申请补录
              </button>
            )}
          </span>
        )}
        {recording && (
          <input
            type="range"
            aria-label={versionId + " 试听进度"}
            min="0"
            max="1"
            step=".001"
            value={progress}
            onChange={(event) => {
              const element = player.current;
              if (element && Number.isFinite(element.duration))
                element.currentTime =
                  element.duration * event.target.valueAsNumber;
            }}
          />
        )}
      </div>
      {source && (
        <label className="km-volume">
          音量
          <input
            aria-label={versionId + " 播放音量"}
            type="range"
            min="0"
            max="1"
            step="0.01"
            value={volume}
            onChange={(event) => {
              const next = event.target.valueAsNumber;
              setVolume(next);
              if (player.current) player.current.volume = next;
            }}
          />
        </label>
      )}
      {failed && (
        <p role="alert">
          {demo ? "模拟音暂不可用" : "播放异常"}{" "}
          {!demo && (
            <button
              type="button"
              onClick={() =>
                display({ feedback: { versionId, kind: "playback" } })
              }
            >
              反馈资料
            </button>
          )}
        </p>
      )}
      {source && (
        <small className="km-sound-note">
          {demo
            ? "通用模拟音 · 不代表商品实录"
            : `实测 ${item.dba == null ? "未知" : item.dba + " dBA"} · 音量仅影响播放`}
        </small>
      )}
    </div>
  );
}
