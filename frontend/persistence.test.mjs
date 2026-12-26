import { test } from "node:test";
import assert from "node:assert/strict";
import { restore, persist, fresh } from "./src/app/persistence.ts";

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
