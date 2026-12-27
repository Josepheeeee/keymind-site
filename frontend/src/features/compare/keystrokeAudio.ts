import { useEffect, useRef, useState } from "react";
import type { Item } from "../catalog/types";
import { poolForKey } from "../keyboard3d/keyCodes";
import {
  extractKeystrokeSlices,
  type Slice,
  type AuditStatus,
} from "./keystrokeSampler";
import { onContinuousPlay, playableClips, stopCurrentAudio } from "./playback";
import { wavSampleRate } from "./wavHeader";

type Sample = Slice & { buffer: AudioBuffer };
type Pool = {
  big: Sample[];
  small: Sample[];
  status: AuditStatus;
  last?: Sample;
};
type LoadStatus = AuditStatus | "loading" | "failed";
const cache = new Map<string, Promise<Pool>>();
let context: AudioContext | undefined;

async function decode(url: string) {
  const response = await fetch(url, { mode: "same-origin", redirect: "error" });
  if (!response.ok) throw new Error("无法读取同版录音");
  const bytes = await response.arrayBuffer();
  // 以源 WAV 的采样率解码，避免硬件默认采样率影响离线审计的分帧位置。
  const rate = wavSampleRate(bytes);
  const decoder = new OfflineAudioContext(1, 1, rate);
  const buffer = await decoder.decodeAudioData(bytes);
  const slices = extractKeystrokeSlices(
    buffer.getChannelData(0),
    buffer.sampleRate,
  );
  return { buffer, slices };
}

async function loadClips(urls: string[]): Promise<Pool> {
  const results = await Promise.allSettled(urls.map(decode));
  const clips = results.flatMap((r) =>
    r.status === "fulfilled" ? [r.value] : [],
  );
  if (!clips.length) throw new Error("同版录音暂不可用");
  const distinct = clips.some((c) => c.slices.hasDistinctBigKeys);
  const fallback = clips.some((c) => c.slices.status === "no_onset_detected");
  function collect(key: "small" | "big") {
    return clips.flatMap(({ buffer, slices }) => {
      if (key === "big" && distinct && !slices.hasDistinctBigKeys) return [];
      return slices[key].map((slice) => ({ ...slice, buffer }));
    });
  }
  return {
    big: collect("big"),
    small: collect("small"),
    status: fallback
      ? "no_onset_detected"
      : distinct
        ? "ok_both"
        : "missing_big_key",
  };
}

function prepare(item: Item) {
  const urls = playableClips(item)
    .filter((clip) => clip.id.endsWith(".wav"))
    .slice(0, 3)
    .map((c) => c.url);
  if (!urls.length) return;
  const id = JSON.stringify([item.versionId, urls]);
  const cached = cache.get(id);
  if (cached) {
    cache.delete(id);
    cache.set(id, cached);
    return cached;
  }
  const pending = loadClips(urls);
  cache.set(id, pending);
  if (cache.size > 8) cache.delete(cache.keys().next().value!);
  pending.catch(() => {
    if (cache.get(id) === pending) cache.delete(id);
  });
  return pending;
}

function trigger(ctx: AudioContext, pool: Pool, id: string) {
  const entries = pool[poolForKey(id)];
  const choices =
    entries.length > 1
      ? entries.filter(
          (s) =>
            s.buffer !== pool.last?.buffer ||
            s.startSample !== pool.last.startSample,
        )
      : entries;
  const slice =
    choices[Math.floor(Math.random() * choices.length)] ?? entries[0];
  if (!slice) return;
  pool.last = slice;
  const { buffer, startSample, endSample } = slice;
  const source = ctx.createBufferSource(),
    gain = ctx.createGain();
  source.buffer = buffer;
  source.connect(gain).connect(ctx.destination);
  const start = ctx.currentTime,
    duration = (endSample - startSample) / buffer.sampleRate;
  gain.gain.setValueAtTime(0, start);
  gain.gain.linearRampToValueAtTime(1, start + Math.min(0.004, duration / 2));
  gain.gain.setValueAtTime(1, start + duration - Math.min(0.02, duration / 2));
  gain.gain.linearRampToValueAtTime(0, start + duration);
  source.start(start, startSample / buffer.sampleRate, duration);
  return source;
}

export function useKeystrokes(item: Item, active: boolean) {
  const [status, setStatus] = useState<LoadStatus>("loading");
  const press = useRef<(id: string) => void>(() => {});
  useEffect(() => {
    if (!active) return;
    const pending = prepare(item);
    let loaded: Pool | undefined;
    let disposed = false,
      revision = 0;
    const sources = new Set<AudioBufferSourceNode>();
    const cancel = () => {
      revision++;
      sources.forEach((s) => s.stop());
      sources.clear();
    };
    const unsubscribe = onContinuousPlay(cancel);
    setStatus(pending ? "loading" : "missing_recording");
    const failed = () => {
      if (!disposed) setStatus("failed");
    };
    pending?.then((pool) => {
      if (!disposed) {
        loaded = pool;
        setStatus(pool.status);
      }
    }, failed);
    press.current = (id) => {
      stopCurrentAudio();
      if (!pending) return;
      const ticket = revision;
      try {
        const ctx = (context ??= new AudioContext({
          latencyHint: "interactive",
        }));
        const play = (pool: Pool) => {
          if (ticket !== revision) return;
          const node = trigger(ctx, pool, id);
          if (node) {
            sources.add(node);
            node.onended = () => sources.delete(node);
          }
        };
        if (ctx.state !== "running") void ctx.resume().catch(failed);
        if (loaded) play(loaded);
        else void pending.then(play).catch(failed);
      } catch {
        failed();
      }
    };
    return () => {
      disposed = true;
      unsubscribe();
      cancel();
      press.current = () => {};
    };
  }, [active, item]);
  return { status, playKey: (id: string) => press.current(id) };
}
