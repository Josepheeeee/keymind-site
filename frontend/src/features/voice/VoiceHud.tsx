import { useEffect, useRef, useState } from "react";
import { useVoice, useView } from "../../app/store";
import type { Criteria } from "../catalog/types";
import { activeFields, describe } from "../catalog/formatters";

// 高亮依据服务端已生效的条件，仅标记最后一次提及，半句与锁定字段不冒充识别结果。
function Transcript({
  text,
  draft,
  locked,
}: {
  text: string;
  draft: Criteria;
  locked: string[];
}) {
  const patterns: [keyof Criteria, RegExp][] = [
    [
      "maxFen",
      /(?:最高(?:改到)?|不超过|上限)?[零一二两三四五六七八九十百千万元块\d.]+(?:以内|以下)|(?:最高(?:改到)?|不超过|上限)[零一二两三四五六七八九十百千万元块\d.]+/g,
    ],
    ["minFen", /[零一二两三四五六七八九十百千万元块\d.]+(?:以上|起)/g],
    [
      "wireless",
      draft.wireless === "must"
        ? /(?:必须|一定要|要)?无线/g
        : /(?:仅|只要)?有线/g,
    ],
    ["quiet", /(?:必须|要)?静音轴/g],
    ["numpad", /(?:独立)?数字区/g],
    ["layout", /(?:60|65|75|98|100)%|TKL/gi],
  ];
  const matches = patterns
    .flatMap(([field, regex]) => {
      if (!draft[field] || locked.includes(field)) return [];
      const match = [...text.matchAll(regex)].at(-1);
      if (
        !match ||
        /取消|不要|去掉|不$/.test(
          text.slice(Math.max(0, match.index - 2), match.index),
        )
      )
        return [];
      return [{ field, index: match.index, word: match[0] }];
    })
    .sort((a, b) => a.index - b.index);
  let last = 0;
  const fragments = matches.flatMap(({ field, index, word }) => {
    if (index < last) return [];
    const start = last;
    last = index + word.length;
    return [
      text.slice(start, index),
      <mark
        key={index}
        className={field === "wireless" ? "wireless-word" : undefined}
      >
        {word}
      </mark>,
    ];
  });
  return (
    <>
      {fragments}
      {text.slice(last)}
    </>
  );
}

// 只保留近几秒的电平，不收集音频样本。
function VoiceTrack({
  level,
  finishing,
}: {
  level: number;
  finishing: boolean;
}) {
  const latest = useRef(level);
  const [envelope, setEnvelope] = useState<number[]>(() => Array(96).fill(0));
  const [seconds, setSeconds] = useState(0);
  useEffect(() => {
    latest.current = level;
  }, [level]);
  useEffect(() => {
    if (finishing) return;
    const start = performance.now();
    const timer = window.setInterval(() => {
      setEnvelope((samples) => [...samples.slice(1), latest.current]);
      setSeconds(Math.floor((performance.now() - start) / 1000));
    }, 100);
    return () => window.clearInterval(timer);
  }, [finishing]);
  const time = [Math.floor(seconds / 60), seconds % 60]
    .map((n) => String(n).padStart(2, "0"))
    .join(":");
  return (
    <div className="voice-track">
      <span>{finishing ? "正在定稿…" : "正在听"}</span>
      <svg
        viewBox="0 0 384 28"
        preserveAspectRatio="none"
        role="img"
        aria-label="实时麦克风电平"
      >
        {envelope.map((value, i) => {
          const h = 2 + Math.min(24, Math.sqrt(value) * 24);
          return (
            <rect
              key={i}
              x={i * 4}
              y={14 - h / 2}
              width={2}
              height={h}
              rx={1}
              fill="currentColor"
              opacity={0.35 + (0.65 * i) / envelope.length}
            />
          );
        })}
      </svg>
      <time>{time}</time>
    </div>
  );
}

export function VoiceHud() {
  const { listening, voice, undo, toText, finish, endVoice } = useVoice();
  const { view } = useView();
  const transcript = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const el = transcript.current;
    if (el) el.scrollTop = el.scrollHeight;
  }, [voice.final, voice.partial]);
  useEffect(() => {
    if (!listening || view.dialog || view.feedback || view.detail) return;
    const escape = (event: KeyboardEvent) => {
      if (
        event.key === "Escape" &&
        !event.isComposing &&
        !document.querySelector("dialog[open]")
      )
        endVoice();
    };
    window.addEventListener("keydown", escape);
    return () => window.removeEventListener("keydown", escape);
  }, [listening, view.dialog, view.feedback, view.detail, endVoice]);
  if (!listening) return null;
  const active = activeFields(voice.draft ?? {})
    .map(([field, value]) => describe(field, value))
    .join(" · ");
  const text = [voice.final, voice.partial].filter(Boolean).join("，");
  return (
    <section className="voice-popover" aria-label="语音筛选浮窗">
      <VoiceTrack level={voice.level} finishing={voice.finishing} />
      <div className="voice-main">
        <div className="voice-subtitle" ref={transcript} aria-live="polite">
          <em>
            {text ? (
              <Transcript
                text={text}
                draft={voice.draft ?? {}}
                locked={voice.locked}
              />
            ) : (
              "请说出你的选购需求…"
            )}
          </em>
          {!voice.finishing && <i aria-hidden="true" />}
        </div>
        <button
          type="button"
          className="dock-icon"
          aria-label="转文字编辑"
          title="转文字编辑"
          onClick={() => {
            toText();
            requestAnimationFrame(() =>
              document
                .getElementById("guide-input")
                ?.focus({ preventScroll: true }),
            );
          }}
        >
          <svg
            width="24"
            height="24"
            viewBox="0 0 24 24"
            stroke="currentColor"
            fill="none"
            strokeWidth="1.8"
            strokeLinecap="round"
            aria-hidden
          >
            <rect x="1" y="5" width="22" height="14" rx="3" />
            <path d="M5 9h.1M8.5 9h.1M12 9h.1M15.5 9h.1M19 9h.1M5 12h.1M8.5 12h.1M12 12h.1M15.5 12h.1M19 12h.1M8 15.5h8" />
          </svg>
        </button>
        <button
          type="button"
          className="dock-icon dock-primary"
          aria-label="停录并确认"
          title="停录并确认"
          disabled={voice.finishing}
          onClick={finish}
        >
          <svg width="20" height="20" viewBox="0 0 20 20" aria-hidden>
            <rect
              x="3"
              y="3"
              width="14"
              height="14"
              rx="3"
              fill="currentColor"
            />
          </svg>
        </button>
      </div>
      <div className="voice-actions">
        <span className="voice-hint" aria-live="polite">
          {voice.preview?.total === 0 ? (
            "没有匹配项，可放宽条件"
          ) : voice.locked.length ? (
            <span aria-label="已手动锁定">已锁定 · {active || "不限"}</span>
          ) : (
            [voice.preview && "匹配 " + voice.preview.total + " 款", active]
              .filter(Boolean)
              .join(" · ") || "说「说完了」确认"
          )}
        </span>
        <button type="button" onClick={undo} disabled={voice.finishing}>
          撤销一步
        </button>
        <button type="button" onClick={endVoice}>
          取消本轮
        </button>
      </div>
    </section>
  );
}
