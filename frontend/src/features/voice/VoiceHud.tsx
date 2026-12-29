import {
  useEffect,
  useLayoutEffect,
  useRef,
  useState,
  useSyncExternalStore,
} from "react";
import { transientStore } from "../../app/transientStore";
import { useTask, useVoice, useView } from "../../app/store";
import type { Criteria, Highlight, Item } from "../catalog/types";
import type { VoicePhase } from "../../voice";
import { ProductArt } from "../catalog/ProductArt";
import { DetailGallery } from "../compare/DetailGallery";
import { PickButton } from "../catalog/ProductCard";
import { SoundPlayer } from "../compare/SoundPlayer";
import { transcriptMarks } from "./transcript";
import {
  activeFields,
  clearField,
  describe,
  fields,
  formatPriceRange,
  groups,
  label,
  money,
  priceBasisLabel,
  specChips,
} from "../catalog/formatters";

// 高亮依据服务端已生效的条件，仅标记最后一次提及，半句与锁定字段不冒充识别结果。
function Transcript({
  text,
  draft,
  locked,
  highlights,
}: {
  text: string;
  draft: Criteria;
  locked: string[];
  highlights: Highlight[];
}) {
  const matches = transcriptMarks(text, draft, locked, highlights);
  let last = 0;
  const fragments = matches.flatMap(({ field, index, word, source }) => {
    if (index < last) return [];
    const start = last;
    last = index + word.length;
    return [
      text.slice(start, index),
      <mark
        key={index}
        data-source={source}
        title={source === "inferred" ? "根据语境推断" : undefined}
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
function VoiceTrack({ phase }: { phase: VoicePhase }) {
  const { meter } = transientStore;
  const { level } = useSyncExternalStore(
    meter.subscribe,
    meter.getSnapshot,
    meter.getSnapshot,
  );
  const latest = useRef(level);
  const [envelope, setEnvelope] = useState<number[]>(() => Array(96).fill(0));
  const [seconds, setSeconds] = useState(0);
  useEffect(() => {
    latest.current = level;
  }, [level]);
  useEffect(() => {
    if (phase !== "listening") return;
    const start = performance.now();
    const timer = window.setInterval(() => {
      setEnvelope((samples) => [...samples.slice(1), latest.current]);
      setSeconds(Math.floor((performance.now() - start) / 1000));
    }, 100);
    return () => window.clearInterval(timer);
  }, [phase]);
  const time = [Math.floor(seconds / 60), seconds % 60]
    .map((n) => String(n).padStart(2, "0"))
    .join(":");
  const remaining = Math.max(0, 180 - seconds);
  const track = (
    <div className="voice-track">
      <span role="status">
        {
          {
            connecting: "正在连接…",
            listening: "正在听",
            finishing: "正在定稿…",
          }[phase]
        }
      </span>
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
  return (
    <>
      {track}
      {phase === "listening" && remaining <= 20 && (
        <p className="voice-inline-hint" role="timer">
          单轮录音最多 3 分钟，还剩 {remaining} 秒，可停录确认。
        </p>
      )}
    </>
  );
}

function VoiceChips() {
  const { criteria, manual } = useTask();
  const { voice } = useVoice();
  const active = activeFields(criteria);
  const keys = new Set([...active.map(([field]) => field), ...voice.locked]);
  if (!keys.size) return null;
  return (
    <div className="voice-chips" aria-label="本轮筛选条件">
      {[...keys].map((field) => {
        const locked = voice.locked.includes(field);
        const current = active.find(([key]) => key === field);
        const inferred =
          !locked &&
          voice.highlights.some(
            (mark) => mark.field === field && mark.source === "inferred",
          );
        return (
          <span
            className={"voice-chip" + (locked ? " is-locked" : "")}
            key={field}
            data-field={field}
          >
            {locked && (
              <span aria-label="已手动锁定" title="已手动锁定">
                🔒
              </span>
            )}
            {current
              ? describe(field, current[1])
              : fields[field] + " · 已重置"}
            {inferred && <small>推断</small>}
            {current && !locked && (
              <button
                type="button"
                aria-label={"移除" + fields[field]}
                title="移除并锁定本轮条件"
                disabled={voice.phase === "finishing"}
                onClick={() => manual(clearField(field))}
              >
                ×
              </button>
            )}
          </span>
        );
      })}
    </div>
  );
}

function VoiceKnowledgeCard() {
  const { features } = useTask();
  const { voice, dismissKnowledgeCard } = useVoice();
  const card = voice.knowledgeCard;
  if (!card) return null;
  const reviewed = !card.simulated && features.simulatedCatalog === false;
  return (
    <section
      className="voice-overlay-card voice-knowledge-card"
      role="region"
      aria-label="实时术语知识卡"
    >
      <header>
        <span>站内词卡 · {reviewed ? "已审核" : "模拟词卡"}</span>
        <strong>关于「{card.query}」</strong>
        <button
          type="button"
          className="dock-icon"
          aria-label="关闭知识卡"
          onClick={dismissKnowledgeCard}
        >
          ×
        </button>
      </header>
      {card.status === "empty" ? (
        <p>站内词库暂未收录「{card.query}」的可靠依据。</p>
      ) : (
        <ul>
          {card.items.map((item) => (
            <li key={item.sourceId + ":" + item.passageId}>
              <strong>{item.title}</strong>
              <p>{item.summary}</p>
              <small>
                {item.sourceId} · {item.passageId}
              </small>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}

function VoiceCompareSpecs({ item }: { item: Item }) {
  if (item.coreSpecs) {
    const chips = specChips(item);
    const price = formatPriceRange(item);
    return (
      <>
        <p className="voice-v3-price">
          <strong>{price}</strong>
          {price !== "待核价" && <span>{priceBasisLabel(item)}</span>}
        </p>
        <small className="voice-v3-chips">
          {chips.length
            ? chips.map((chip) => <span key={chip.key}>{chip.label}</span>)
            : "核心规格待确认"}
        </small>
      </>
    );
  }
  const specs = Object.entries(groups[item.category] ?? {})
    .filter(([field]) => field !== "name" && field !== "quiet")
    .slice(0, 3)
    .map(([field, title]) => title + " " + label(item[field]));
  return (
    <>
      <p>
        <span>官方参考价 {money(item.subtotalFen)}</span>
        <span>
          {item.dba != null
            ? item.dba + " dBA"
            : item.quiet == null
              ? "声级未知"
              : "静音轴 " + label(item.quiet)}
        </span>
      </p>
      <small>{specs.join(" · ")}</small>
    </>
  );
}

function VoiceListenCard({ item }: { item: Item }) {
  const { dismissListenCard } = useVoice();
  const { display } = useView();
  const variant = item.variantLabel;
  const name =
    variant && !item.name.endsWith(variant)
      ? item.name + " · " + variant
      : item.name;
  return (
    <section
      className="voice-overlay-card voice-listen-card"
      aria-label={name}
      data-version={item.versionId}
    >
      <header>
        <strong>{name}</strong>
        <b>{formatPriceRange(item)}</b>
        <button
          type="button"
          className="dock-icon"
          aria-label="关闭试听卡"
          onClick={dismissListenCard}
        >
          ×
        </button>
      </header>
      <div className="voice-listen-body">
        <DetailGallery item={item} compact />
        <div className="voice-listen-info">
          <SoundPlayer item={item} scope="listen" />
          <small className="voice-v3-chips">
            {specChips(item)
              .slice(0, 4)
              .map((chip) => (
                <span key={chip.key}>{chip.label}</span>
              ))}
          </small>
          <div className="voice-listen-actions">
            <PickButton item={item} />
            <button
              className="accent"
              type="button"
              onClick={() => {
                dismissListenCard();
                display({ detail: item });
              }}
            >
              查看详情
            </button>
          </div>
        </div>
      </div>
    </section>
  );
}

function VoiceCompareCard() {
  const { writePicks } = useTask();
  const { voice, dismissCompareCard } = useVoice();
  const card = voice.compareCard;
  if (!card || card.result.items.length !== 2) return null;
  const { items, difference } = card.result;
  const [a, b] = items;
  return (
    <section
      key={card.actionKey}
      className={
        "voice-overlay-card voice-compare-card" +
        (a.coreSpecs ? " voice-compare-v3" : "")
      }
      aria-label="实时对比卡"
    >
      <header>
        <span>实时对比</span>
        <strong>
          <span>
            {difference.priceFen == null
              ? "价差待核"
              : (a.coreSpecs ? "起价差 " : "价差 ") +
                money(difference.priceFen)}
          </span>
          {difference.dba != null && (
            <span>同条件声级差 {difference.dba} dBA</span>
          )}
        </strong>
        <button
          className="accent"
          type="button"
          onClick={() => writePicks([a.versionId, b.versionId])}
        >
          写入手选
        </button>
        <button
          type="button"
          className="dock-icon"
          aria-label="关闭对比卡"
          onClick={dismissCompareCard}
        >
          ×
        </button>
      </header>
      <div className="voice-compare-columns">
        {items.map((item, index) => (
          <div
            className="voice-compare-item"
            key={item.versionId}
            data-version={item.versionId}
          >
            {item.category && <ProductArt item={item} scope="dialog" />}
            <p className="voice-compare-name">
              <small title={item.versionId}>
                {index ? "右" : "左"} · {item.versionId}
              </small>{" "}
              <strong>{item.name}</strong>
            </p>
            <VoiceCompareSpecs item={item} />
            <SoundPlayer item={item} scope="dialog" />
          </div>
        ))}
      </div>
    </section>
  );
}

function Subtitles({ phase }: { phase: VoicePhase }) {
  const { voice } = useVoice();
  const { subtitle } = transientStore;
  const { final, partial } = useSyncExternalStore(
    subtitle.subscribe,
    subtitle.getSnapshot,
    subtitle.getSnapshot,
  );
  const transcript = useRef<HTMLDivElement>(null);
  useLayoutEffect(() => {
    const el = transcript.current;
    if (el) el.scrollTop = el.scrollHeight;
  }, [final, partial, voice.highlights, voice.hint, voice.draft]);
  return (
    <div className="voice-subtitle" ref={transcript} aria-live="polite">
      {phase === "connecting" ? (
        <span className="voice-connecting">
          正在连接麦克风与识别服务，马上就绪（提前开口会自动缓冲）…
        </span>
      ) : (
        <>
          {final && (
            <span className="voice-final">
              <Transcript
                text={final}
                draft={voice.draft ?? {}}
                locked={voice.locked}
                highlights={voice.highlights}
              />
            </span>
          )}
          {final && partial && "，"}
          <em className="voice-partial">
            {partial ||
              (!final && phase === "listening" && "请说出你的选购需求…")}
            {phase === "listening" && <i aria-hidden="true" />}
          </em>
        </>
      )}
    </div>
  );
}

export function VoiceHud() {
  const {
    voiceActive,
    voice,
    undo,
    toText,
    finish,
    endVoice,
    dismissListenCard,
  } = useVoice();
  const listen = voice.overlayKind === "listen" && voice.listenItem;
  const { view } = useView();
  useEffect(() => {
    if (
      (!voiceActive && !listen) ||
      view.dialog ||
      view.feedback ||
      view.detail
    )
      return;
    const escape = (event: KeyboardEvent) => {
      if (
        event.key === "Escape" &&
        !event.isComposing &&
        !document.querySelector("dialog[open]")
      )
        listen ? dismissListenCard() : endVoice();
    };
    window.addEventListener("keydown", escape);
    return () => window.removeEventListener("keydown", escape);
  }, [
    voiceActive,
    listen,
    dismissListenCard,
    view.dialog,
    view.feedback,
    view.detail,
    endVoice,
  ]);
  const { phase } = voice;
  const player = listen && (
    <VoiceListenCard key={listen.versionId} item={listen} />
  );
  if (!phase) return <>{player}</>;
  const hint =
    voice.hint ||
    (voice.preview?.total === 0 && "没有匹配项，可放宽条件或撤销一步。");
  const popover = (
    <section
      className="voice-popover"
      data-phase={phase}
      aria-label="语音筛选浮窗"
    >
      <VoiceTrack phase={phase} />
      <div className="voice-main">
        <Subtitles phase={phase} />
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
          disabled={phase !== "listening"}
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
      {hint && (
        <p className="voice-inline-hint" role="status">
          {hint}
        </p>
      )}
      <VoiceChips />
      <div className="voice-actions">
        <span className="voice-hint" aria-live="polite">
          {voice.preview
            ? "匹配 " + voice.preview.total + " 款"
            : phase === "listening" && "说「说完了」确认"}
          {voice.semanticPending && " · 语义识别中"}
        </span>
        <button type="button" onClick={undo} disabled={phase !== "listening"}>
          撤销一步
        </button>
        <button type="button" onClick={endVoice}>
          取消本轮
        </button>
      </div>
    </section>
  );
  return (
    <>
      {player}
      {voice.overlayKind === "compare" && <VoiceCompareCard />}
      {voice.overlayKind === "knowledge" && <VoiceKnowledgeCard />}
      {popover}
    </>
  );
}
