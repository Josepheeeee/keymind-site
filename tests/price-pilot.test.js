// 离线评审用例。只读这次核对的证据，运行测试不会刷新商家报价。
const test = require("node:test");
const assert = require("node:assert/strict");
const searchKeyboards = require("../public/search.js");
const batch = require("./fixtures/price-pilot.json");

function shortlist(records, budget, { reviewOnly = false } = {}) {
  const eligible = records.filter(item =>
    item.evidence === "store-listing" &&
    item.version && item.quotedVersion === item.version &&
    item.source?.startsWith("https://") && item.checkedOn === batch.observedOn &&
    Number.isFinite(item.price) && item.price > 0 &&
    (reviewOnly || (item.unconditional === true && item.available === true))
  );
  const result = searchKeyboards(eligible, { budget });
  assert.equal(result.error, null);
  return result.rows.map(row => row.id);
}

const { items } = batch;
test("小批量 · 5 个版本都有来源、记录日期和核对说明", () => {
  assert.equal(items.length, 5);
  assert.equal(new Set(items.map(item => item.id)).size, items.length);
  assert.match(batch.observedOn, /^\d{4}-\d{2}-\d{2}$/);
  for (const item of items) {
    assert.ok(item.version && item.model && item.note, item.id);
    assert.equal(new URL(item.source).protocol, "https:");
    assert.equal(item.checkedOn, batch.observedOn);
  }
});

test("仅复核标价 · 500 元内两款，498 元内只剩雷神", () => {
  assert.deepEqual(shortlist(items, 500, { reviewOnly: true }), ["P02", "P01"]);
  assert.deepEqual(shortlist(items, 498, { reviewOnly: true }), ["P02"]);
  assert.deepEqual(shortlist(items, 98, { reviewOnly: true }), []);
});

test("缺价、链接失效、过期报价均被排除，即使给它们填上低价", () => {
  const bad = items.filter(item => ["P03", "P04", "P05"].includes(item.id));
  assert.equal(bad.length, 3);
  assert.ok(bad.every(item => item.price === null));
  const stale = bad.map(item => ({ ...item, price: 1, quotedVersion: item.version, available: true, unconditional: true }));
  assert.deepEqual(shortlist(stale, 500), []);
});

test("正式推荐演练 · 公开购买条件或库存未核实，不自动推荐", () => {
  assert.deepEqual(shortlist(items, 500), []);
});

// 以下为反例和边界测试，虚构金额不写入实采文件。
const control = { ...items.find(item => item.id === "P01"), id: "TEST", price: 500,
  unconditional: true, available: true };
test("已确认的预算规则 · 500 元可入，529 元配新人券 479 元仍超预算", () => {
  assert.deepEqual(shortlist([control], 500), ["TEST"]);
  assert.deepEqual(shortlist([{ ...control, price: 529, conditionalPrice: 479 }], 500), []);
  assert.deepEqual(shortlist([{ ...control, price: 479, unconditional: false }], 500), []);
});

test("版本、日期、来源或库存证据不完整时拦截", () => {
  for (const patch of [{ quotedVersion: "其他轴体" }, { checkedOn: null }, { source: "" },
    { available: null }, { unconditional: null }, { price: null }]) {
    assert.deepEqual(shortlist([{ ...control, ...patch }], 500), []);
  }
});
