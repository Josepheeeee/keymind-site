import assert from "node:assert/strict";
import { test } from "node:test";
import {
  notifyAudio,
  playbackFor,
  playKeyboard,
  registerPlayback,
  releaseAudio,
  subscribeAudio,
  takeAudio,
} from "./src/features/compare/playback.ts";

function mount(t, scope, play, options = {}) {
  const unregister = registerPlayback({
    versionId: "K01",
    scope,
    isPlaying: () => false,
    play,
    ...options,
  });
  t.after(unregister);
  return unregister;
}

test("只按版本编号查找可用播放器，卸载后不再响应", (t) => {
  const played = [];
  const unmount = mount(t, "card", () => played.push("K01"));
  assert.equal(playKeyboard("K07"), false);
  assert.equal(playKeyboard("K01"), true);
  unmount();
  assert.equal(playKeyboard("K01"), false);
  assert.deepEqual(played, ["K01"]);
});

test("按详情、对话、完整对比、商品卡的顺序试听，与挂载顺序无关", (t) => {
  const played = [];
  const scopes = ["dialog", "reply", "compare", "card"];
  mount(t, "dialog", () => played.push("K07"), { versionId: "K07" });
  for (const order of [scopes, scopes.toReversed()]) {
    const unmounts = new Map();
    for (const scope of order)
      unmounts.set(
        scope,
        mount(t, scope, () => played.push(scope)),
      );
    for (const scope of scopes) {
      assert.equal(playKeyboard("K01"), true);
      unmounts.get(scope)();
    }
    assert.equal(playKeyboard("K01"), false);
  }
  assert.deepEqual(played, [...scopes, ...scopes]);
});

test("同作用域优先最近注册的播放器，清理任一实例不影响其余实例", (t) => {
  const played = [];
  mount(t, "reply", () => played.push("first"));
  const middle = mount(t, "reply", () => played.push("middle"));
  const latest = mount(t, "reply", () => played.push("latest"));
  middle();
  playKeyboard("K01");
  latest();
  playKeyboard("K01");
  assert.deepEqual(played, ["latest", "first"]);
});

test("先滚动再试听，重复指令只定位，不暂停或重播", (t) => {
  const calls = [];
  let playing = false;
  mount(
    t,
    "dialog",
    () => {
      calls.push("play");
      playing = true;
    },
    {
      scrollIntoView: () => calls.push("scroll"),
      isPlaying: () => playing,
    },
  );
  assert.equal(playKeyboard("K01"), true);
  assert.equal(playKeyboard("K01"), true);
  assert.deepEqual(calls, ["scroll", "play", "scroll"]);
});

test("回听与商品试听互斥，已失去控制权的音源不能更新动画", (t) => {
  const paused = [];
  const product = { currentTime: 1.25, pause: () => paused.push("product") };
  const review = { pause: () => paused.push("review") };
  const updates = [];
  const unsubscribe = subscribeAudio(() => updates.push(playbackFor("K01")));
  t.after(() => {
    unsubscribe();
    releaseAudio(product);
    releaseAudio(review);
  });
  takeAudio(product);
  notifyAudio(product, "K01", true);
  takeAudio(review);
  notifyAudio(product, "K01", true);
  releaseAudio(product);
  assert.equal(playbackFor("K01"), undefined);
  takeAudio(product);
  assert.deepEqual(paused, ["product", "review"]);
  assert.deepEqual(updates, [
    { versionId: "K01", demo: true, offsetMs: 1250 },
    undefined,
  ]);
});
