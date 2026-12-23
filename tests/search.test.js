const test = require("node:test");
const assert = require("node:assert/strict");
const catalog = require("../public/catalog.js");
const search = require("../public/search.js");

const defaults = { budget: "500", wireless: true, preferQuiet: true };
// T01–T05 回放 PRD 中的六款教学样本。
const baseline = catalog.filter(item => /^K0[1-6]$/.test(item.id));
function ids(options = {}) {
  return search(baseline, { ...defaults, ...options }).rows.map(item => item.id);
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
    const result = search(baseline, { budget });
    assert.ok(result.error);
    assert.deepEqual(result.rows, []);
  }
});

test("模拟目录包含 1000 款可检索键盘，名称唯一，配色有效", () => {
  const { rows } = search(catalog, { budget: "99999" });
  assert.equal(rows.length, 1000);
  assert.equal(new Set(rows.map(item => item.name)).size, 1000);
  for (const item of rows) assert.match(item.color, /^#[0-9a-f]{6}$/i);
});

test("全量目录按预算、无线和数字区过滤，静音优先保留未知项", () => {
  const { rows } = search(catalog, defaults);
  assert.equal(search(catalog, { budget: "500" }).rows.length, 620);
  assert.equal(rows.length, 310);
  assert.ok(rows.every(item => item.price <= 500 && item.wireless));
  assert.ok(rows.some(item => item.id === "K04" && item.quiet === null));
  const firstOther = rows.findIndex(item => item.quiet !== true);
  assert.ok(firstOther > 0 && rows.slice(firstOther).every(item => item.quiet !== true));
  const withPad = search(catalog, { ...defaults, numpad: true });
  assert.deepEqual(withPad.rows, rows.filter(item => item.numpad));
  assert.deepEqual(search(catalog, { ...defaults, budget: "300", numpad: true }).rows, []);
});

test("只在最后一条命中时，改变目录顺序也能找到 K1000", () => {
  const items = catalog.map(item => ({ ...item, wireless: item.id === "K1000" }));
  assert.equal(items.at(-1).id, "K1000");
  for (const list of [items, items.toReversed()]) {
    const { rows } = search(list, { budget: "99999", wireless: true });
    assert.deepEqual(rows.map(item => item.id), ["K1000"]);
  }
});

test("所有模拟键盘按配色名归类，保留色值和编号", () => {
  const names = new Set(['白色','黑色','灰色','蓝色','绿色','紫色','粉色','红色','橙色','金色','棕色']);
  assert.deepEqual(new Set(catalog.map(item => item.colorFamily)), names);
  const byId = id => catalog.find(item => item.id === id).colorFamily;
  assert.deepEqual(['K01','K02','K05','K06','K1000'].map(byId), ['白色','蓝色','紫色','黑色','灰色']);
});
