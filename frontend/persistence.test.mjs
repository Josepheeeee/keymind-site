import { test } from "node:test";
import assert from "node:assert/strict";
import {
  restore,
  persist,
  persistScroll,
  forget,
  fresh,
} from "./src/app/persistence.ts";

function mockStorage(t) {
  const map = new Map();
  const original = Object.getOwnPropertyDescriptor(globalThis, "localStorage");
  Object.defineProperty(globalThis, "localStorage", {
    configurable: true,
    value: {
      getItem: (k) => (map.has(k) ? map.get(k) : null),
      setItem: (k, v) => map.set(k, String(v)),
      removeItem: (k) => map.delete(k),
    },
  });
  t.after(() => {
    if (original) Object.defineProperty(globalThis, "localStorage", original);
    else delete globalThis.localStorage;
  });
  return map;
}

test("restore 对损坏品类、非法页码或非数组购物车退回初始工作区并清理缓存", (t) => {
  const map = mockStorage(t);
  for (const bad of [
    { ...fresh(), category: "invalid-cat" },
    { ...fresh(), page: 0 },
    { ...fresh(), cart: "not-an-array" },
    { ...fresh(), at: Date.now() - 91 * 86400000, keep: false },
  ]) {
    map.set("keymind.v2", JSON.stringify(bad));
    const recovered = restore();
    assert.equal(recovered.category, "keyboard");
    assert.equal(recovered.page, 1);
    assert.equal(map.has("keymind.v2"), false);
  }
});

test("restore 正常恢复合法工作区以及开启 keep 的长期记录", (t) => {
  mockStorage(t);
  const saved = {
    ...fresh(),
    category: "switch",
    page: 2,
    keep: true,
    at: Date.now() - 120 * 86400000,
    cart: [],
  };
  persist(saved);
  const recovered = restore();
  assert.equal(recovered.category, "switch");
  assert.equal(recovered.page, 2);
  assert.equal(recovered.keep, true);
});

test("恢复旧任务时只丢弃已下线的实录筛选，保留其他条件和记录", (t) => {
  mockStorage(t);
  for (const mode of ["legacy", "v3"]) {
    for (const hasAudio of [true, false, null]) {
      const task = {
        ...fresh(),
        c: { hasKnob: true, quiet: false, maxFen: 50000 },
        history: [{ text: "hasAudio", result: { criteria: { quiet: false } } }],
        picks: ["K01"],
      };
      persist(
        {
          ...task,
          c: { ...task.c, hasAudio },
          history: [
            {
              text: "hasAudio",
              result: { criteria: { quiet: false, hasAudio } },
            },
          ],
        },
        mode,
      );
      assert.deepEqual(restore(mode), task);
    }
  }
});

test("V3 与旧目录的手选、购物车和滚动位置独立恢复，清除只影响当前目录", (t) => {
  mockStorage(t);
  const old = { ...fresh(), picks: ["K01"], cart: [{ versionId: "K01" }] };
  persist(old);
  assert.deepEqual(restore("v3").picks, []);
  const current = { ...fresh(), picks: ["KM0001__x"], c: { hasKnob: true } };
  persist(current, "v3");
  persistScroll(200, "v3");
  assert.deepEqual(restore("v3"), { ...current, y: 200 });
  forget("v3");
  assert.deepEqual(restore("legacy"), old);
  assert.deepEqual(restore("v3").picks, []);
});
