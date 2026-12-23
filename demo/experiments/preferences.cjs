'use strict';
// E06，仅在本地比较排序规则与预先声明的期望。--strict 同时要求满足正式证据门槛。
const assert = require('node:assert/strict');
const {createHash} = require('node:crypto');
const engine = require('../engine.js');
const boards = require('../directory.js');
const catalog = require('../../public/catalog.js');
const fixture = require('../catalog.js').slice(0,4);
const ids = list => list.map(p => p.id);
const digest = list => createHash('sha256').update(JSON.stringify(list)).digest('hex');
const number = p => Number(p.id.slice(1));
const byID = (a,b) => number(a)-number(b);
const byPrice = (a,b) => a.price-b.price;
const marked = (a,b) => Number(b.quiet===true)-Number(a.quiet===true);
const base = {...engine.initial(), maxFen:50000, wireless:'must'};
const modes = {
  base,
  equal:{...base, preferences:['quiet','price'], equalPriorityGroups:[['quiet','price']]},
  quiet:{...base, preferences:['quiet','price']},
  price:{...base, preferences:['price','quiet']},
};
const scenarios = [
  ['无偏好', 'base', [], '甲乙丙'],
  ['同级', 'equal', ['安静便宜都要'], '甲丙乙'],
  ['同级换序', 'equal', ['便宜安静都要'], '甲丙乙'],
  ['安静优先', 'quiet', ['安静便宜都要','先安静'], '甲乙丙'],
  ['价格优先', 'price', ['安静便宜都要','先安静','省钱第一，其次安静'], '丙甲乙'],
];
const raw = catalog.filter(p=>Number.isSafeInteger(p.price) && p.price>=0 && p.price<=500 && p.wireless===true)
  .sort(byID);
const ascending = [...raw].sort((a,b)=>byPrice(a,b)||byID(a,b));

// 独立基准直接扫描每一层，逐款比较，不调用 engine.eligible / rank / pair。
function byFront(rows) {
  const outranks = (a,b) => marked(a,b)<=0 && a.price<=b.price && (marked(a,b)<0 || a.price<b.price);
  const ranked = [];
  let remaining = [...rows];
  while (remaining.length) {
    const front = remaining.filter(p=>!remaining.some(q=>outranks(q,p)));
    assert(front.length>0);
    // 这批目录的第一层恰好两款，将来变更样本应重新核对三款以上的并列规则。
    if (!ranked.length) assert.deepEqual(ids(front), ['K305','K431']);
    ranked.push(...front);
    remaining = remaining.filter(p=>!front.includes(p));
  }
  return ranked;
}

function apply(state, words) {
  const parsed = engine.parse(words,state);
  assert(!parsed.question && !parsed.pending,words);
  return Object.assign({},state,...parsed.actions);
}

const expected = {
  base:raw, equal:byFront(raw),
  quiet:[...raw].sort((a,b)=>marked(a,b)||byPrice(a,b)||byID(a,b)),
  price:[...raw].sort((a,b)=>byPrice(a,b)||marked(a,b)||byID(a,b)),
};
const checks = [];
function test(group,label,check) {
  try { checks.push({group,label,ok:true,...check()}); }
  catch (e) { checks.push({group,label,ok:false,error:e.message.slice(0,320)}); }
}

function verify(rows,state,want) {
  for (const input of [rows,[...rows].reverse()]) {
    const list = engine.rank(input,state);
    const actual = ids(list);
    assert.deepEqual([...actual].sort(),[...want].sort(),'入围编号或数量不符');
    assert.deepEqual(actual,want,'全量顺序不符');
    assert.deepEqual(ids(engine.pair(list,state)),want.slice(0,2),'首两款不符');
    for (const p of list) {
      assert(p.wireless===true && p.priceFen>=0 && p.priceFen<=50000);
      if (rows===boards) assert.equal(p.db,undefined);
    }
  }
  return {count:want.length, top:want.slice(0,3), hash:digest(want)};
}

test('规则','目录与同轴样本',()=>{
  assert.equal(boards.length,1000);
  assert.equal(new Set(ids(boards)).size,1000);
  assert.equal(raw.length,310);
  const counts = [true,false,null].map(v=>raw.filter(p=>p.quiet===v).length);
  assert.deepEqual(counts,[98,179,33]);
  assert.deepEqual(boards.map(p=>[p.id,p.priceFen,p.wireless,p.quiet,p.db]),
    catalog.map(p=>[p.id,p.price*100,p.wireless,p.quiet,undefined]));
  assert.equal(new Set(fixture.map(p=>p.switchName)).size,1);
  assert.equal(fixture[0].priceFen-fixture[2].priceFen,16000);
  assert.equal(fixture[2].db-fixture[0].db,9);
  return {counts};
});
for (const [label,key,words,small] of scenarios) {
  const state = modes[key];
  test('规则',label+'口述条件',()=>{
    assert.deepEqual(['500元以内，必须无线',...words].reduce(apply,engine.initial()),state);
  });
  test('规则',label+'同轴',()=>verify(fixture,state,[...small]));
  test('规则',label+'千款',()=>verify(boards,state,ids(expected[key])));
  if (key==='base') continue;
  test('声级门槛',label,()=>{
    const want = ids(key==='quiet'?raw:ascending);
    const actual = ids(engine.rank(boards,state));
    const differences = want.filter((id,i)=>actual[i]!==id).length;
    return {ok:differences===0,differences,expected:want.slice(0,3),actual:actual.slice(0,3)};
  });
}
const [a,b,c] = fixture;
const partial = [a,{...b,db:null},c];
const hard = {...base,quiet:true};
const silent = ids(raw.filter(p=>p.quiet===true));
test('规则','并列',()=>verify([a,b,c].map(p=>({...p,db:36,priceFen:45900})),modes.equal,[...'甲乙丙']));
test('规则','同级缺一项声级',()=>verify(partial,modes.equal,[...'丙甲乙']));
test('规则','首要声级不可比',()=>verify(partial,modes.quiet,[...'甲乙丙']));
test('规则','缺价和未知连接',()=>verify([{...a,priceFen:null},{...b,wireless:null},c],modes.equal,['丙']));
test('规则','无合格项',()=>verify([{...a,wireless:false},{...b,priceFen:50001}],modes.equal,[]));
test('规则','明确静音轴字段',()=>verify(boards,hard,silent));
test('口述门槛','本地解析必须静音轴',()=>{
  const state = apply({...base},'必须静音轴');
  const actual = ids(engine.rank(boards,state));
  return {ok:state.quiet===true && digest(actual)===digest(silent),quiet:state.quiet,
    preferences:state.preferences,expected:silent.length,actual:actual.length};
});

for (const row of checks) console.log(JSON.stringify(row));
const groups = [...new Set(checks.map(row=>row.group))];
for (const group of groups) {
  const tests = checks.filter(row=>row.group===group);
  console.log(group,tests.filter(row=>row.ok).length+'/'+tests.length);
}
if (checks.some(row=>!row.ok && (row.group==='规则'||process.argv.includes('--strict')))) process.exitCode=1;
