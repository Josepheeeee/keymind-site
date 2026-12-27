import { test } from "node:test";
import assert from "node:assert/strict";
import { resolveCommand } from "./src/app/commands.ts";
import {
  activeFields,
  describe,
  clearField,
} from "./src/features/catalog/formatters.ts";
import * as playback from "./src/features/compare/playback.ts";

test("中文口语指定当前页序号播放，保留否定与解释边界", () => {
  const rows = Array.from({ length: 7 }, (_, i) => ({
    versionId: "V" + i,
    name: "键盘" + i,
  }));
  for (const [text, index] of [
    ["我想听一下第一个的声音", 0],
    ["听一下第7个的声音", 6],
    ["放一下第二个的打字音", 1],
    ["播放第三个的声音", 2],
  ])
    assert.deepEqual(resolveCommand(text, rows, []), {
      kind: "play",
      item: rows[index],
    });
  for (const text of ["别放一下第二个的打字音", "为什么第一个的声音很闷"])
    assert.notEqual(resolveCommand(text, rows, [])?.kind, "play");
});

test("测试实录筛选仅 true 生效且可撤销", () => {
  assert.equal(describe("hasAudio", true), "仅看有实录");
  assert.deepEqual(activeFields({ hasAudio: false }), []);
  assert.deepEqual(activeFields(clearField("hasAudio")), []);
});

test("卡片限定作用域，语音自动播放不滚动，整段能撤销单键", () => {
  const events = [];
  const remove = ["listen", "dialog", "card"].map((scope) =>
    playback.registerPlayback({
      versionId: "V2",
      scope,
      isPlaying: () => false,
      play: () => events.push(scope),
      scrollIntoView: () => events.push("scroll"),
    }),
  );
  const off = playback.onContinuousPlay(() => events.push("cancel"));
  const audio = { pause() {} };
  try {
    playback.playKeyboard("V2");
    playback.togglePlayback("V2", "card");
    playback.takeAudio(audio);
    assert.deepEqual(events, ["listen", "card", "cancel"]);
  } finally {
    playback.releaseAudio(audio);
    off();
    remove.forEach((f) => f());
  }
});

test("拒绝伪造文件名、非同源或编号不匹配的实录", (t) => {
  globalThis.location = new URL("https://keymind.example/");
  t.after(() => {
    delete globalThis.location;
  });
  const id = "a".repeat(64) + ".wav";
  const base = "/api/v1/media/v3/audio/";
  const valid = { id, url: base + id };
  const urls = [
    base + "demo-typing.wav",
    base + id + "?src=other",
    base + id + "#other",
    base + "b".repeat(64) + ".wav",
    "//other.example" + base + id,
  ];
  const item = {
    simulated: false,
    audioClips: [valid, ...urls.map((url) => ({ id, url }))],
  };
  assert.deepEqual(playback.playableClips(item), [valid]);
});

test("单键抢占整段播放器，取消自动敲击", () => {
  let paused = 0;
  const player = {
    pause() {
      paused++;
    },
    currentTime: 0,
  };
  playback.takeAudio(player);
  playback.notifyAudio(player, "V1");
  playback.stopCurrentAudio();
  assert.equal(paused, 1);
  assert.equal(playback.playbackFor("V1"), undefined);
});

function wavHeader(rate, padding = 0) {
  const fmt = padding ? 20 + padding + (padding % 2) : 12;
  const bytes = new ArrayBuffer(fmt + 24);
  const header = Buffer.from(bytes);
  header.write("RIFF");
  header.writeUInt32LE(bytes.byteLength - 8, 4);
  header.write("WAVE", 8);
  if (padding) {
    header.write("JUNK", 12);
    header.writeUInt32LE(padding, 16);
  }
  header.write("fmt ", fmt);
  header.writeUInt32LE(16, fmt + 4);
  header.writeUInt16LE(1, fmt + 8);
  header.writeUInt16LE(2, fmt + 10);
  header.writeUInt32LE(rate, fmt + 12);
  return bytes;
}

test("WAV 采样率跳过 fmt 前的扩展块和奇数字节填充", async () => {
  const { wavSampleRate } = await import("./src/features/compare/wavHeader.ts");
  for (const rate of [8000, 44100, 48000, 192000]) {
    for (const padding of [0, 4, 5])
      assert.equal(wavSampleRate(wavHeader(rate, padding)), rate);
  }
});

test("WAV 短头、越界块、非 WAVE 和异常采样率安全回退", async () => {
  const { wavSampleRate } = await import("./src/features/compare/wavHeader.ts");
  const valid = wavHeader(48000);
  for (let n = 0; n < valid.byteLength; n++)
    assert.equal(wavSampleRate(valid.slice(0, n)), 44100);
  for (const rate of [0, 7999, 192001])
    assert.equal(wavSampleRate(wavHeader(rate)), 44100);
  for (const [offset, value] of [
    [0, 0],
    [4, 12],
    [8, 0],
    [12, 0],
    [16, 8],
    [16, 0xffffffff],
  ]) {
    const bad = valid.slice(0);
    new DataView(bad).setUint32(offset, value, true);
    assert.equal(wavSampleRate(bad), 44100);
  }
});

test("纯 DSP 同时覆盖两种采样率、独立大键和不确定时放行", async () => {
  const { extractKeystrokeSlices } =
    await import("./src/features/compare/keystrokeSampler.ts");
  for (const rate of [44100, 48000]) {
    const samples = new Float32Array(rate);
    [3000, 3000, 3000, 200].forEach((hz, i) => {
      for (let j = 0; j < rate / 25; j++)
        samples[rate / 10 + (i * rate) / 5 + j] =
          Math.sin((2 * Math.PI * hz * j) / rate) * Math.exp((-60 * j) / rate);
    });
    const r = extractKeystrokeSlices(samples, rate);
    assert.equal(r.status, "ok_both");
    assert.ok(r.hasDistinctBigKeys && !r.needsReview);
    assert.equal(r.big.length, 1);
    assert.equal(r.small.length, 3);
    assert.ok(Math.abs(r.big[0].startSample / rate - 0.688) < 0.001);
    const uncertain = extractKeystrokeSlices(
      samples.slice(0, rate * 0.6),
      rate,
    );
    assert.equal(uncertain.status, "missing_big_key");
    assert.ok(
      uncertain.needsReview && uncertain.small.includes(uncertain.big[0]),
    );
    const ramp = Float32Array.from(samples, (_, i) => i / rate);
    const peak = extractKeystrokeSlices(ramp, rate);
    assert.equal(peak.status, "no_onset_detected");
    assert.equal(peak.totalOnsets, 0);
    assert.deepEqual(peak.big, peak.small);
    assert.equal(peak.small[0].startSample, rate * 0.82);
    assert.equal(
      extractKeystrokeSlices(new Float32Array(), rate).status,
      "missing_recording",
    );
  }
});

test("尾部不足一窗的两次敲击只分配一次原声，80 ms 内只留强峰", async () => {
  const { extractKeystrokeSlices } =
    await import("./src/features/compare/keystrokeSampler.ts");
  const x = new Float32Array(48000);
  for (const i of [10, 15, 23, 85, 95]) x[480 * i] = i === 10 ? 0.3 : 1;
  const original = x.slice();
  const r = extractKeystrokeSlices(x, 48000);
  assert.equal(r.totalOnsets, 3);
  assert.equal(new Set(r.small.map((s) => s.startSample)).size, 3);
  assert.equal(r.small[0].startSample, 480 * 15 - 576);
  assert.deepEqual(original, x);
});

test("按实体键码映射到模型 ID，大键仅限指定七个键", async () => {
  const { keyIdForCode, poolForKey } =
    await import("./src/features/keyboard3d/keyCodes.ts");
  for (const [code, id] of Object.entries({
    Space: "SPC",
    Enter: "ENT",
    ShiftLeft: "LSFT",
    ShiftRight: "RSFT",
    Backspace: "BSPC",
    Tab: "TAB",
    CapsLock: "CAPS",
    KeyA: "A",
    Digit0: "0",
    F12: "F12",
    Escape: "ESC",
    ArrowRight: "RGHT",
    Quote: "QUOT",
    Numpad9: "P9",
  })) {
    assert.equal(keyIdForCode(code), "KC_" + id);
    assert.equal(
      poolForKey("KC_" + id),
      ["SPC", "ENT", "LSFT", "RSFT", "BSPC", "TAB", "CAPS"].includes(id)
        ? "big"
        : "small",
    );
  }
  assert.equal(keyIdForCode("Unidentified"), undefined);
});
