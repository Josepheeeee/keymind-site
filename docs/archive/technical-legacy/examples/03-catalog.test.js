// 仅用于《03》的离线设计验证。各用例使用独立的内存库和虚构资料。
const test = require('node:test');
const assert = require('node:assert/strict');
const { DatabaseSync } = require('node:sqlite');
const { readFileSync } = require('node:fs');
const { join } = require('node:path');

const morning = Date.parse('2026-12-23T09:00:00+08:00');
const noon = morning + 3 * 3600000;
const evening = morning + 9 * 3600000;

function setup(t) {
  const db = new DatabaseSync(':memory:');
  t.after(() => db.close());
  db.exec(readFileSync(join(__dirname, '03-catalog.sql'), 'utf8'));
  assert.equal(db.prepare('PRAGMA foreign_keys').get().foreign_keys, 1);
  db.exec(`
    INSERT INTO product_model VALUES ('M', 'keyboard'), ('S', 'switch');
    INSERT INTO product_version VALUES
      ('A', 'M', 'keyboard', 'white-silent', NULL),
      ('B', 'M', 'keyboard', 'white-normal', NULL),
      ('X', 'S', 'switch', 'linear-10', 10),
      ('Y', 'S', 'switch', 'linear-35', 35);
    INSERT INTO catalog_release VALUES ('r1', 'p1'), ('r2', 'p1');
    INSERT INTO catalog_item
      SELECT catalog_revision, version_id FROM catalog_release CROSS JOIN product_version;
    INSERT INTO offer VALUES ('a1', 'A', 'site'), ('a2', 'A', 'flagship'),
      ('b1', 'B', 'site'), ('x1', 'X', 'site'), ('y1', 'Y', 'site');
  `);
  const record = db.prepare('INSERT INTO offer_revision VALUES (?,?,?,?,?,?,?,?,?)');
  const link = db.prepare('INSERT INTO catalog_offer VALUES (?,?,?,?,?)');
  function add(id, rev, fen, { state='listed', start=morning, end=evening,
                               open=1, stock=1 }={}) {
    record.run(id, rev, state, fen, open, stock, start, end, 'https://example.invalid/' + id);
  }
  function bind(snapshot, version, channel, id, rev=1) {
    link.run(snapshot, version, channel, id, rev);
  }
  const query = db.prepare(`
    WITH basket AS (
      SELECT version_id, channel, price_fen, pack_size,
             CASE WHEN category='switch'
                  THEN 1 + (CAST(:qty AS INTEGER) - 1) / pack_size ELSE 1 END AS n
        FROM price_basis
       WHERE catalog_revision=:rev AND valid_from <= :at AND :at < valid_until
         AND (category <> 'switch' OR (:qty IS NOT NULL AND pack_size IS NOT NULL))
    )
    SELECT version_id, channel, n, n * price_fen, n * pack_size - :qty
      FROM basket
     WHERE (:min IS NULL OR n * price_fen >= :min) AND (:max IS NULL OR n * price_fen <= :max)
     ORDER BY version_id`);
  query.setReturnArrays(true);
  function results({ rev='r1', at=noon, qty=null, min=null, max=null }={}) {
    if (qty !== null && (!Number.isSafeInteger(qty) || qty <= 0)) throw new RangeError('数量无效');
    if ([min,max].some(x => x !== null && (!Number.isSafeInteger(x) || x < 0))) throw new RangeError('金额无效');
    if (min !== null && max !== null && min > max) throw new RangeError('区间无效');
    return query.all({qty, rev, at, min, max});
  }
  return { db, add, bind, results };
}

test('同版两渠道只取官网，先定来源再筛选，价格两端包含等号', t => {
  const { add, bind, results } = setup(t);
  add('a1', 1, 49900); add('a2', 1, 47900);
  bind('r1', 'A', 'flagship', 'a2'); bind('r1', 'A', 'site', 'a1');
  assert.deepEqual(results({min:49900,max:49900}), [['A','site',1,49900,null]]);
  assert.deepEqual(results({max:49899}), []);
  assert.deepEqual(results({min:49901}), []);
  assert.throws(() => results({min:50000,max:49000}), /区间无效/);
});

test('只有核实官网无价才允许旗舰店，回退依据过期也要停止', t => {
  const { add, bind, results } = setup(t);
  add('a2', 1, 47900);
  bind('r1', 'A', 'flagship', 'a2');
  assert.deepEqual(results(), []);
  add('a1', 1, null, {state:'confirmed_absent', end:noon+1, open:null, stock:null});
  bind('r1', 'A', 'site', 'a1');
  assert.deepEqual(results(), [['A','flagship',1,47900,null]]);
  assert.deepEqual(results({at:noon+1}), []);
  add('a1', 2, null, {state:'unverified',open:null,stock:null});
  bind('r2', 'A', 'site', 'a1', 2); bind('r2', 'A', 'flagship', 'a2');
  assert.deepEqual(results({rev:'r2'}), []);
});

test('同日两次核价固定到不同快照，旧回复可复算，新查询不能拿旧价', t => {
  const { add, bind, results } = setup(t);
  add('a1', 1, 49900, {end:noon});
  add('a1', 2, 52900, {start:noon});
  bind('r1', 'A', 'site', 'a1'); bind('r2', 'A', 'site', 'a1', 2);
  assert.deepEqual(results({at:morning,max:50000}), [['A','site',1,49900,null]]);
  assert.deepEqual(results({at:noon}), []);
  assert.deepEqual(results({rev:'r2',at:noon,max:50000}), []);
  assert.deepEqual(results({rev:'r2'}), [['A','site',1,52900,null]]);
  assert.throws(() => add('a1', 2, 39900), /UNIQUE/);
});

test('轴体整包计价，缺数量不计算，涨价后重新判断上限', t => {
  const { add, bind, results } = setup(t);
  add('x1', 1, 3000); add('y1', 1, 7000); add('y1', 2, 7700);
  bind('r1', 'X', 'site', 'x1'); bind('r1', 'Y', 'site', 'y1');
  bind('r2', 'Y', 'site', 'y1', 2);
  assert.deepEqual(results(), []);
  assert.throws(() => results({qty:0}), /数量无效/);
  assert.throws(() => results({qty:2.5}), /数量无效/);
  assert.deepEqual(results({qty:87}), [['X','site',9,27000,3],['Y','site',3,21000,18]]);
  assert.deepEqual(results({qty:87,max:23000}), [['Y','site',3,21000,18]]);
  assert.deepEqual(results({qty:87,max:23000,rev:'r2'}), []);
  assert.deepEqual(results({qty:87,max:23100,rev:'r2'}), [['Y','site',3,23100,18]]);
  assert.deepEqual(results({qty:70,rev:'r2'}), [['Y','site',2,15400,0]]);
});

test('未知包装不按一颗计价，键帽套件按整套标价', t => {
  const { db, add, bind, results } = setup(t);
  db.exec(`
    INSERT INTO product_model VALUES ('K','keycap');
    INSERT INTO product_version VALUES ('Z','S','switch','unknown-pack',NULL),
      ('C','K','keycap','base-kit',NULL);
    INSERT INTO catalog_item VALUES ('r1','C'),('r1','Z');
    INSERT INTO offer VALUES ('c1','C','site'),('z1','Z','site');
  `);
  add('z1', 1, 200); add('c1', 1, 9900);
  bind('r1', 'Z', 'site', 'z1'); bind('r1', 'C', 'site', 'c1');
  assert.deepEqual(results({qty:87}), [['C','site',1,9900,null]]);
});

test('条件价、库存未知、错误渠道、错版报价及重复绑定不能补位', t => {
  const { db, add, bind, results } = setup(t);
  add('a1', 1, 39900, {open:0}); add('a2', 1, 37900); add('b1', 1, 35900, {stock:null});
  bind('r1', 'A', 'site', 'a1'); bind('r1', 'A', 'flagship', 'a2');
  bind('r1', 'B', 'site', 'b1');
  assert.deepEqual(results(), []);
  assert.throws(() => bind('r2','A','site','b1'), /FOREIGN KEY/);
  assert.throws(() => bind('r2','A','site','a2'), /FOREIGN KEY/);
  assert.throws(() => bind('r1','A','site','a1'), /UNIQUE/);
  assert.throws(() => db.exec("INSERT INTO offer VALUES ('t','A','third_party')"), /CHECK/);
  assert.throws(() => add('b1', 2, null), /CHECK/);
});

test('跨版本或把录音当声级的绑定失败，回滚后不残留部分证据', t => {
  const { db } = setup(t);
  db.exec("INSERT INTO evidence VALUES ('e1','A','audio'); BEGIN");
  const attach = db.prepare('INSERT INTO catalog_evidence VALUES (?,?,?,?)');
  attach.run('r1','A','audio','e1');
  assert.throws(() => attach.run('r1','B','audio','e1'), /FOREIGN KEY/);
  db.exec('ROLLBACK');
  assert.equal(db.prepare('SELECT count(*) AS n FROM catalog_evidence').get().n, 0);
  assert.throws(() => attach.run('r1','A','sound_level','e1'), /FOREIGN KEY/);
  assert.deepEqual(db.prepare('PRAGMA foreign_key_check').all(), []);
});
