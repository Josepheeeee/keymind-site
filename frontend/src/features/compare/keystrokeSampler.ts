// 与 backend/experimental_v3/audio_keystroke_audit.py 逐段对齐。只返回索引，不修改录音。
export type Slice = {
  startSample: number;
  endSample: number;
  weight: number;
  peakRms: number;
};

export type AuditStatus =
  "ok_both" | "missing_big_key" | "no_onset_detected" | "missing_recording";

function result(
  status: AuditStatus,
  small: Slice[],
  big: Slice[],
  spectralGap = 0,
) {
  const hasDistinctBigKeys = status === "ok_both";
  const totalOnsets = hasDistinctBigKeys
    ? small.length + big.length
    : status === "missing_big_key"
      ? small.length
      : 0;
  return {
    status,
    small,
    big,
    totalOnsets,
    spectralGap,
    hasDistinctBigKeys,
    needsReview: !hasDistinctBigKeys,
  };
}

function median(values: number[]) {
  values.sort((a, b) => a - b);
  return (values[values.length >> 1] + values[(values.length - 1) >> 1]) / 2;
}

// 2048 点 radix-2 FFT。只量取起音附近的低频占比，排除直流和过渡频段。
function spectralWeight(samples: Float32Array, start: number, rate: number) {
  const n = 2048;
  const re = new Float64Array(n),
    im = new Float64Array(n);
  for (let i = 0, j = 0; i < n; i++) {
    re[j] = samples[start + i] ?? 0;
    let bit = n >> 1;
    while (j & bit) {
      j ^= bit;
      bit >>= 1;
    }
    j ^= bit;
  }
  for (let half = 1; half < n; half *= 2) {
    for (let j = 0; j < half; j++) {
      const angle = (-Math.PI * j) / half;
      const c = Math.cos(angle),
        s = Math.sin(angle);
      for (let a = j; a < n; a += 2 * half) {
        const b = a + half;
        const r = c * re[b] - s * im[b],
          t = s * re[b] + c * im[b];
        re[b] = re[a] - r;
        im[b] = im[a] - t;
        re[a] += r;
        im[a] += t;
      }
    }
  }
  let low = 0,
    high = 0;
  for (let i = 1; i <= n / 2; i++) {
    const hz = (i * rate) / n,
      power = re[i] ** 2 + im[i] ** 2;
    if (hz < 600) low += power;
    if (hz > 1200) high += power;
  }
  return low / (low + high + 1e-18);
}

export function extractKeystrokeSlices(
  samples: Float32Array,
  sampleRate: number,
) {
  if (!samples.length) return result("missing_recording", [], []);
  const ms = (n: number) => Math.round((sampleRate * n) / 1000);
  const hop = ms(10);
  if (!Number.isFinite(hop) || hop < 1) throw new RangeError("无效采样率");
  const rms: number[] = [];
  for (let i = 0; i < samples.length; i += hop) {
    let energy = 0;
    for (let j = i; j < Math.min(i + hop, samples.length); j++)
      energy += samples[j] ** 2;
    rms.push(Math.sqrt(energy / hop));
  }
  const sorted = [...rms].sort((a, b) => a - b);
  const threshold = Math.max(
    1e-7,
    2 * sorted[rms.length >> 2],
    0.14 * sorted[sorted.length - 1],
  );
  const candidates: number[] = [];
  for (let i = 1; i < rms.length; i++) {
    if (
      rms[i] >= threshold &&
      rms[i] > rms[i - 1] &&
      rms[i] >= (rms[i + 1] ?? 0) &&
      rms[i] >= 1.8 * Math.min(...rms.slice(Math.max(0, i - 3), i))
    )
      candidates.push(i);
  }
  // 尾部不足 180 ms 时多个波峰会共用最后一窗，只保留最强峰。
  const startOf = (i: number) =>
    Math.max(0, Math.min(i * hop - ms(12), samples.length - ms(180)));
  const peaks: number[] = [];
  for (const i of candidates.sort((a, b) => rms[b] - rms[a])) {
    if (
      peaks.every(
        (j) => Math.abs(i - j) * hop >= ms(80) && startOf(i) !== startOf(j),
      )
    )
      peaks.push(i);
  }
  if (!peaks.length) {
    let peak = 0;
    for (let i = 1; i < samples.length; i++)
      if (Math.abs(samples[i]) > Math.abs(samples[peak])) peak = i;
    const length = Math.min(ms(180), samples.length);
    const startSample = Math.max(
      0,
      Math.min(peak - Math.floor(length / 2), samples.length - length),
    );
    const slice = {
      startSample,
      endSample: startSample + length,
      weight: 0,
      peakRms: sorted[sorted.length - 1],
    };
    return result("no_onset_detected", [slice], [slice]);
  }
  const slices = peaks
    .sort((a, b) => a - b)
    .map((i) => {
      const startSample = startOf(i);
      return {
        startSample,
        endSample: Math.min(samples.length, startSample + ms(200)),
        weight: spectralWeight(samples, i * hop, sampleRate),
        peakRms: rms[i],
      };
    });
  const ranked = [...slices].sort((a, b) => a.weight - b.weight);
  let cut = ranked.length,
    gap = 0;
  for (let i = Math.ceil(ranked.length / 2); i < ranked.length; i++) {
    const delta = ranked[i].weight - ranked[i - 1].weight;
    if (delta > gap) {
      gap = delta;
      cut = i;
    }
  }
  const small = ranked.slice(0, cut),
    big = ranked.slice(cut);
  if (
    gap >= 0.11 &&
    big[0].weight >= 0.35 &&
    big[0].weight >= median(small.map((s) => s.weight)) + 0.22 &&
    median(big.map((s) => s.peakRms)) >=
      0.8 * median(small.map((s) => s.peakRms))
  ) {
    return result("ok_both", small, big, gap);
  }
  const loudest = Math.max(...slices.map((s) => s.peakRms));
  const depth = (s: Slice) => s.weight + (0.15 * s.peakRms) / loudest;
  const deepest = slices.reduce((a, b) => (depth(b) > depth(a) ? b : a));
  return result("missing_big_key", slices, [deepest], gap);
}
