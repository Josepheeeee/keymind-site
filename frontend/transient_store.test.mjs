import assert from "node:assert/strict";
import { test } from "node:test";
import { channel, createTransientStore } from "./src/app/transientStore.ts";

test("100 次麦克风电平更新不通知任务、字幕、游标和拖动订阅者", () => {
  const store = createTransientStore();
  const task = channel({ picks: ["K01"] });
  let unrelated = 0,
    ticks = 0;
  for (const other of [task, store.subtitle, store.cursor, store.drag])
    other.subscribe(() => unrelated++);
  const off = store.meter.subscribe(() => ticks++);
  for (let i = 1; i <= 100; i++) store.level(i / 100, true);
  const snapshot = store.meter.getSnapshot();
  store.level(1, true);
  assert.strictEqual(store.meter.getSnapshot(), snapshot);
  assert.deepEqual(snapshot, { level: 1, onset: true });
  off();
  store.level(0, false);
  assert.equal(ticks, 100);
  assert.equal(unrelated, 0);
  task.set({ picks: [] });
  assert.equal(unrelated, 1);
});

test("半句转为定稿，停录清空字幕和电平，不干扰游标与拖动", () => {
  const store = createTransientStore();
  const segments = new Map([
    [0, "预算五百"],
    [1, "无线"],
  ]);
  store.transcribe(segments, 1);
  const partial = store.subtitle.getSnapshot();
  assert.deepEqual(partial, { final: "预算五百", partial: "无线" });
  store.transcribe(segments, 1);
  assert.strictEqual(store.subtitle.getSnapshot(), partial);
  store.transcribe(segments);
  assert.deepEqual(store.subtitle.getSnapshot(), {
    final: "预算五百，无线",
    partial: "",
  });
  store.cursor.set(12);
  store.drag.set(true);
  store.level(0.5, true);
  store.resetVoice();
  assert.deepEqual(store.subtitle.getSnapshot(), { final: "", partial: "" });
  assert.deepEqual(store.meter.getSnapshot(), { level: 0, onset: false });
  assert.equal(store.cursor.getSnapshot(), 12);
  assert.equal(store.drag.getSnapshot(), true);
});
