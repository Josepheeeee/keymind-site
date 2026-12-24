const { DatabaseSync } = require("node:sqlite");
const fs = require("node:fs");
const path = require("node:path");
const os = require("node:os");

const dir = process.env.KEYMIND_DATA_DIR ||
  path.join(process.env.LOCALAPPDATA || path.join(os.homedir(), ".local", "share"), "KeyMind");
const file = path.join(dir, "keymind.sqlite");
const view = path.join(dir, "商品资料库.html");

function importBatch(db, batch, groups) {
  if (batch.currency !== "CNY") throw new Error("试验库只接收人民币记录");
  db.exec(`
    PRAGMA foreign_keys=ON;
    BEGIN IMMEDIATE;
  `);
  try {
    db.exec(`
      CREATE TABLE IF NOT EXISTS versions (
        id TEXT PRIMARY KEY, model TEXT NOT NULL, version TEXT NOT NULL,
        UNIQUE(model, version)
      ) STRICT;
      CREATE TABLE IF NOT EXISTS observations (
        id TEXT REFERENCES versions(id), checkedOn TEXT, source TEXT,
        priceFen INTEGER CHECK(priceFen > 0), unconditional INTEGER CHECK(unconditional IN (0,1)),
        available INTEGER CHECK(available IN (0,1)), evidence TEXT NOT NULL, note TEXT NOT NULL,
        PRIMARY KEY(id, checkedOn, source)
      ) STRICT;
      CREATE TABLE IF NOT EXISTS details (
        id TEXT REFERENCES versions(id), checkedOn TEXT, source TEXT,
        category TEXT, label TEXT, value TEXT NOT NULL, scope TEXT NOT NULL,
        PRIMARY KEY(id, checkedOn, source, category, label)
      ) STRICT;
    `);
    const add = db.prepare("INSERT INTO versions VALUES (?, ?, ?) ON CONFLICT(id) DO NOTHING");
    const existing = db.prepare("SELECT model, version FROM versions WHERE id=?");
    const record = db.prepare(`INSERT INTO observations VALUES (?,?,?,?,?,?,?,?)
      ON CONFLICT(id,checkedOn,source) DO NOTHING`);
    const fact = db.prepare(`INSERT INTO details VALUES (?,?,?,?,?,?,?)
      ON CONFLICT(id,checkedOn,source,category,label) DO NOTHING`);
    function checkSource(row) {
      if (new URL(row.source).protocol !== "https:" ||
          !/^\d{4}-\d{2}-\d{2}$/.test(row.checkedOn) ||
          new Date(row.checkedOn).toISOString().slice(0,10) !== row.checkedOn) {
        throw new Error("缺少有效来源或核对日期 " + row.id);
      }
    }
    function flag(value) {
      if (value == null) return null;
      if (typeof value !== "boolean") throw new Error("核验标记须为布尔值或 null");
      return Number(value);
    }
    for (const row of batch.items) {
      checkSource(row);
      add.run(row.id,row.model,row.version);
      const original = existing.get(row.id);
      if (original.model !== row.model || original.version !== row.version)
        throw new Error("编号已经关联其他版本 " + row.id);
      if (row.price !== null && (!Number.isFinite(row.price) || row.quotedVersion !== row.version ||
          row.evidence !== "store-listing")) throw new Error("版本与报价证据不符 " + row.id);
      record.run(row.id, row.checkedOn, row.source, row.price === null ? null : Math.round(row.price * 100),
        flag(row.unconditional), flag(row.available), row.evidence, row.note);
    }
    for (const group of groups) {
      checkSource(group);
      for (const [label,value] of Object.entries(group.fields)) {
        fact.run(group.id,group.checkedOn,group.source,group.category,label,value,group.scope);
      }
    }
    db.exec("COMMIT");
  } catch (error) {
    db.exec("ROLLBACK");
    throw error;
  }
}

function readCatalog(db) {
  // 只显示最近的核对结果。新记录缺价时不能沿用旧价格。
  const rows = db.prepare(`
    WITH latest AS (
      SELECT *,row_number() OVER (PARTITION BY id ORDER BY checkedOn DESC, rowid DESC) AS rn
      FROM observations
    )
    SELECT v.*, o.checkedOn, o.source, o.priceFen / 100.0 AS price,
           o.evidence, o.unconditional, o.available, o.note
    FROM versions v JOIN latest o ON o.id=v.id WHERE o.rn=1 ORDER BY v.id
  `).all();
  const details = db.prepare(`SELECT checkedOn, source, category, label, value, scope
    FROM details WHERE id=? ORDER BY rowid`);
  return rows.map(row => ({...row, available:row.available === null ? null : Boolean(row.available),
    unconditional:row.unconditional === null ? null : Boolean(row.unconditional), details:details.all(row.id)}));
}

function renderView(rows) {
  const template = fs.readFileSync(path.join(__dirname, "catalog-view.html"), "utf8");
  const safe = JSON.stringify(rows).replaceAll("<", "\\u003c");
  const player = fs.readFileSync(path.join(__dirname, "../docs/archive/键音播放器.js"), "utf8");
  return template.replace("/*__VIDEO_REFERENCE__*/", () => player)
    .replace("__CATALOG_JSON__", () => safe);
}

function main(action, term = "") {
  if (!["import","list","show","export"].includes(action)) {
    throw new Error("用法：node tools/catalog.js import | list | show P01 | export");
  }
  if (action === "import") fs.mkdirSync(dir, { recursive: true });
  else if (!fs.existsSync(file)) throw new Error("请先运行 node tools/catalog.js import");
  const db = new DatabaseSync(file, { readOnly:action !== "import" });
  try {
    if (action === "import") {
      importBatch(db, require("../tests/fixtures/price-pilot.json"), require("../tests/fixtures/catalog-details.json"));
    }
    const rows = readCatalog(db);
    if (action === "export") {
      fs.writeFileSync(view,renderView(rows),"utf8");
      console.log(view);
    } else if (action === "show") {
      const match = rows.filter(r => term && [r.id,r.model,r.version].some(v =>
        v.toLowerCase().includes(term.toLowerCase())));
      if (!match.length) throw new Error("本地库无匹配，请用编号或型号查询");
      console.log(JSON.stringify(match, null, 2));
    } else {
      console.log(file,rows.length+" 条商品记录，"+rows.reduce((n,r)=>n+r.details.length,0)+" 条补充资料");
      console.table(rows.map(({id,model,price,checkedOn}) =>
        ({id,model,标价待核验:price ?? "未知",核对日期:checkedOn})));
    }
  } finally { db.close(); }
}

if (require.main === module) main(...process.argv.slice(2));
module.exports = {importBatch,readCatalog,renderView};
