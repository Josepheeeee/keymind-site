const test = require("node:test");
const assert = require("node:assert/strict");
const catalog = require("../public/catalog.js");
const search = require("../public/search.js");

const defaults = { budget: "500", wireless: true, preferQuiet: true };
function ids(options = {}) {
  return search(catalog, { ...defaults, ...options }).rows.map(item => item.id);
}

test("商品数据完整，编号唯一", () => {
  assert.equal(new Set(catalog.map(item => item.id)).size, catalog.length);
  for (const item of catalog) {
    assert.match(item.id, /^K\d+$/);
    for (const field of ["name", "layout", "switchName", "color"]) assert.ok(item[field]?.trim());
    assert.ok(Number.isInteger(item.price) && item.price > 0);
    for (const field of ["wireless", "numpad"]) assert.equal(typeof item[field], "boolean");
    assert.ok([true, false, null].includes(item.quiet));
  }
});
test("T01 默认预算含 500 元，静音轴在前，未知仍保留", () => {
  assert.deepEqual(ids(), ["K01","K02","K03","K04"]);
  assert.equal(ids({ budget: "499" }).includes("K04"), false);
});
test("T02 同时要求无线和数字区", () => {
  assert.deepEqual(ids({ numpad: true }), ["K02"]);
});
test("T03 无匹配时不自行放宽预算，取消无线后恢复候选", () => {
  assert.deepEqual(ids({ numpad: true, budget: "300" }), []);
  assert.deepEqual(ids({ numpad: true, budget: "300", wireless: false }), ["K05"]);
});
test("T04 关闭偏好只改变顺序", () => {
  assert.deepEqual(ids({ preferQuiet: false }), ["K03","K01","K02","K04"]);
});
test("T05 拒绝非法预算", () => {
  for (const budget of ["", "0", "012", "abc", "-1", "2.2", "100000", "2e3"]) {
    const result = search(catalog, { budget });
    assert.ok(result.error);
    assert.deepEqual(result.rows, []);
  }
});
