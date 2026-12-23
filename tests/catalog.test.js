const test = require("node:test");
const assert = require("node:assert/strict");
const { DatabaseSync } = require("node:sqlite");
const { importBatch, readCatalog, renderView } = require("../tools/catalog");
const batch = require("./fixtures/price-pilot.json");
const notes = require("./fixtures/catalog-details.json");

test("SQLite 重复导入本批不会重复计数，意见与型号规格分开", t => {
  const db = new DatabaseSync(":memory:");
  t.after(() => db.close());
  importBatch(db, batch, notes);
  const rows = readCatalog(db);
  assert.equal(rows.length, 5);
  assert.equal(rows.filter(r => r.price != null).length, 2);
  assert.equal(rows[0].price, 499);
  assert.equal(rows[0].available, null);
  assert.equal(rows[0].details.filter(d => d.category === "使用反馈").length, 2);
  assert.ok(rows[0].details.every(d => d.scope && d.source.startsWith("https://")));
  assert.equal(rows[2].price, null);
  importBatch(db, batch, notes);
  assert.deepEqual(readCatalog(db), rows);
  assert.equal(db.prepare("SELECT COUNT(*) AS n FROM observations").get().n, 5);
});

test("新记录保留历史，失败整批回滚，旧快照不会覆盖新证据", t => {
  const db = new DatabaseSync(":memory:");
  t.after(() => db.close());
  importBatch(db, batch, notes);
  const newer = { ...batch.items[0], checkedOn: "2026-12-24", price: null, evidence: "price-unreadable", quotedVersion: null };
  const invalid = { ...batch.items[1], model: "错误关联" };
  assert.throws(() => importBatch(db, { ...batch, items: [newer, invalid] }, []));
  assert.equal(readCatalog(db)[0].price, 499);
  importBatch(db, { ...batch, items: [newer] }, []);
  importBatch(db, batch, notes);
  assert.equal(readCatalog(db)[0].price, null);
  assert.equal(db.prepare("SELECT COUNT(*) AS n FROM observations").get().n, 6);
});

test("试听线索有版本标签，不能作为中国 98 键白款实测", t => {
  const db = new DatabaseSync(":memory:");
  t.after(() => db.close());
  importBatch(db, batch, notes);
  const sample = readCatalog(db)[0].details.find(d => d.category === "试听参考");
  assert.ok(sample);
  assert.match(sample.scope, /102 键/);
  assert.match(sample.value, /异配列/);
  assert.equal(new URL(sample.source).hostname, "gigazine.net");
});

test("本地页面安全嵌入文字，不开放外部脚本", () => {
  const html = renderView([{ model: "</script><script>alert(1)</script>" }]);
  assert.ok(!html.includes("__CATALOG_JSON__"));
  assert.ok(!html.includes("<script>alert(1)"));
  assert.doesNotMatch(html, /<script[^>]*\bsrc=/i);
});
