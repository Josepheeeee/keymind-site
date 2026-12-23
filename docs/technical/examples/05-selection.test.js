// 仅用于 05 的离线契约回放。虚构键盘均已核价，不实现语音识别或正式商品查询。
const test = require('node:test');
const assert = require('node:assert/strict');
const { readFileSync } = require('node:fs');
const { join } = require('node:path');
const { products } = require('../../drafts/voice-preview.js');

const markdown = readFileSync(join(__dirname, '../05-后端服务与API设计.md'), 'utf8');
const examples = [...markdown.matchAll(/\x60{3}json\r?\n([\s\S]*?)\r?\n\x60{3}/g)].map(m => JSON.parse(m[1]));
const sample = (requestId, status) => {
  const matches = examples.filter(x => x.requestId === requestId && x.status === status);
  assert.equal(matches.length, 1, requestId);
  return matches[0];
};
const q3 = sample('Q3');
const reply = sample('Q3', 'ok');
const finalRequest = sample('F1');
const suggestion = sample('I3', 'proposed');
const base = { minFen:null, maxFen:null, wireless:'must', numpad:null, qty:1, preferences:[] };

test('T21 同轴四款中，安静与价格并列时保留甲丙，不用说话顺序取代同级', () => {
  const {category, criteria:c} = sample('Q-T21');
  assert.equal(category,'keyboard');
  assert.equal(c.wireless,'must');
  assert.equal(c.maxFen,50000);
  assert.deepEqual(c.equalPriorityGroups,[c.preferences]);
  const eligible = products.slice(0,4).map((p,i) => ({
    id:p.id, price:p.price * 100, quiet:[36,37,45,34][i]
  })).filter(p => p.price <= c.maxFen);
  const bestFor = field => eligible.reduce((a,b) => a[field] <= b[field] ? a : b);
  for (const fields of [c.preferences,[...c.preferences].reverse()]) {
    const ids = new Set(fields.map(k => bestFor(k).id));
    assert.deepEqual(ids,new Set(['甲','丙']));
  }
  assert.equal(bestFor('quiet').price-bestFor('price').price,16000);
  assert.equal(bestFor('price').quiet-bestFor('quiet').quiet,9);
});

test('键帽按同版清单核对 7u，未知覆盖或只有 6.25u 不能通过', () => {
  const {category,criteria} = sample('Q-KC');
  assert.equal(category,'keycap');
  assert.equal(criteria.qty,1);
  assert.deepEqual(criteria.requiredKeySizes,['7u']);
  const kits = [{id:'KC1',sizes:['6.25u','7u']},{id:'KC2',sizes:['6.25u']},{id:'KC3',sizes:null}];
  const ids = kits.filter(k=>criteria.requiredKeySizes.every(s=>k.sizes?.includes(s))).map(k=>k.id);
  assert.deepEqual(ids,['KC1']);
  assert.ok(!Object.hasOwn(criteria,'wireless'));
});

test('轴体 87 颗整包小计，涨价后须重判上限', () => {
  const {category,criteria:c} = sample('Q-SW');
  assert.equal(category,'switch');
  assert.equal(c.qty,87);
  assert.equal(c.maxFen,23000);
  assert.ok(!Object.hasOwn(c,'wireless'));
  const packs = Math.ceil(c.qty/35);
  assert.deepEqual([packs,packs*35-c.qty],[3,18]);
  assert.deepEqual([7000,7700].map(unit=>unit*packs<=c.maxFen),[true,false]);
});

// 只回放本文五款及 T64 价格样本。未知条件不能被当作无限制。
function valid(c) {
  return Object.keys(c).length === Object.keys(base).length &&
    Object.keys(base).every(k => Object.hasOwn(c, k)) &&
    [c.minFen,c.maxFen].every(n => n === null || (Number.isSafeInteger(n) && n >= 0)) &&
    (c.minFen === null || c.maxFen === null || c.minFen <= c.maxFen) &&
    [null,'must'].includes(c.wireless) && c.numpad === null &&
    c.qty === 1 && Array.isArray(c.preferences) && c.preferences.length === 0;
}
function matches(c, rows = products) {
  assert.ok(valid(c), 'invalidCriteria');
  return rows.filter(p => (c.wireless === null || p.wireless === true) &&
    (c.minFen === null || p.price * 100 >= c.minFen) &&
    (c.maxFen === null || p.price * 100 <= c.maxFen)).map(p => p.id);
}

test('Q3 的完整请求可独立重算，计数、官方小计、候选与 F1 相符', () => {
  for (const envelope of [q3,reply,finalRequest]) assert.equal(envelope.contractVersion, 1);
  assert.equal(q3.purpose, 'recommend');
  assert.equal(q3.category, 'keyboard');
  assert.equal(q3.mode, 'normal');
  assert.deepEqual(q3.anchorIds, []);
  assert.deepEqual(q3.criteria, {...base, wireless:null, maxFen:45000});
  assert.deepEqual(matches(q3.criteria), ['丙','戊']);
  assert.deepEqual(reply.items.map(x => x.versionId), matches(q3.criteria));
  assert.deepEqual(reply.counts, {checked:5,eligible:2,excludedAnchors:0,matched:2,returned:2});
  assert.deepEqual(reply.excludedByReason, {aboveMax:3});
  const {asOf,validUntil} = reply.snapshot;
  for (const item of reply.items) {
    const q = item.quote;
    assert.equal(q.source,'officialSite');
    assert.ok(q.evidenceIds.length && q.checkedAt <= asOf && asOf < validUntil && validUntil <= q.validUntil);
    assert.equal(q.units, Math.ceil(q3.criteria.qty / q.packSize));
    assert.equal(item.subtotalFen, q.units * q.unitFen);
    assert.equal(item.subtotalFen, products.find(p => p.id === item.versionId).price * 100);
  }
  for (const key of ['category','purpose','mode','criteriaRevision','criteria','anchorIds'])
    assert.deepEqual(finalRequest[key], q3[key]);
  assert.equal(reply.criteriaRevision,q3.criteriaRevision);
  assert.deepEqual(finalRequest.previewRef.shownIds, matches(finalRequest.criteria));
  for (const k of ['catalogRevision','policyRevision','revocationRevision'])
    assert.equal(finalRequest.previewRef[k], reply.snapshot[k]);
});

test('跨轮删除无线只改一项，撤销仍有 450 上限，取消整轮回到仅无线', () => {
  const source = examples.find(x => x.type === 'transcript');
  const request = sample('I3');
  for (const key of ['utteranceId','segmentId','revision']) {
    assert.equal(request[key],source[key]);
    assert.equal(suggestion[key],request[key]);
  }
  assert.equal(request.text, source.text);
  assert.equal(request.baseCriteriaRevision, suggestion.baseCriteriaRevision);
  assert.deepEqual(Object.keys(suggestion.patch), request.allowedFields);
  const history = [base];
  function edit(patch) {
    const prev = history.at(-1);
    const next = {...prev,...patch};
    if (valid(next) && Object.keys(patch).some(k => next[k] !== prev[k])) history.push(next);
  }
  edit({maxFen:50000});
  assert.deepEqual(matches(history.at(-1)),['甲','乙','丙']);
  edit({maxFen:45000});
  assert.deepEqual(matches(history.at(-1)),['丙']);
  assert.equal(history.length-1,suggestion.baseCriteriaRevision);
  edit(suggestion.patch);
  edit(suggestion.patch);
  assert.equal(history.length-1,q3.criteriaRevision);
  assert.deepEqual(history.at(-1), q3.criteria);
  history.pop();
  assert.deepEqual(matches(history.at(-1)),['丙']);
  assert.deepEqual(matches(history[0]),['甲','乙','丙','丁']);
});

test('T64 的区间含两端，矛盾修改不覆盖，单端和整段均能移除', () => {
  const rows = [449,450,500,501,550,551].map(price => ({id:price,price}));
  let current = {...base,wireless:null};
  function edit(patch) {
    const next = {...current,...patch};
    if (valid(next)) current = next;
    return matches(current,rows);
  }
  assert.deepEqual(edit({maxFen:50000}), [449,450,500]);
  assert.deepEqual(edit({minFen:45000,maxFen:55000}), [450,500,501,550]);
  assert.deepEqual(edit({maxFen:50000}), [450,500]);
  assert.deepEqual(edit({minFen:51000}), [450,500]);
  assert.deepEqual(edit({minFen:50000}), [500]);
  assert.deepEqual(edit({minFen:null}), [449,450,500]);
  assert.equal(edit({minFen:null,maxFen:null}).length,6);
  assert.deepEqual(edit({maxFen:0}), []);
  const {maxFen, ...incomplete} = current;
  for (const bad of [incomplete, {...current,budget:500}, {...current,maxFen:'500'},
                    {...current,maxFen:450.1}, {...current,minFen:-1}])
    assert.throws(() => matches(bad), /invalidCriteria/);
});

test('相对降价按原位置只算一次，迟到修订不能盖过手改、移除或撤销', () => {
  const ops = new Map();
  const undone = new Set();
  function apply(id, pos, revision, change) {
    const prev = ops.get(id);
    if (!prev || revision > prev.revision) ops.set(id,{id,pos:prev?.pos ?? pos,revision,change});
  }
  function replay() {
    let c = {...base};
    for (const op of [...ops.values()].sort((a,b) => a.pos - b.pos)) {
      if (undone.has(op.id)) continue;
      const next = {...c,...op.change(c)};
      if (valid(next)) c = next;
    }
    return c;
  }
  apply('S1',1,1,() => ({maxFen:50000}));
  const lower = c => ({maxFen:c.maxFen-5000});
  apply('S2',2,1,lower);
  apply('S2',2,1,lower);
  assert.equal(replay().maxFen,45000);
  undone.add('S2');
  apply('manual',3,1,() => ({maxFen:47000}));
  apply('remove',4,1,() => ({wireless:null}));
  apply('S1',5,2,() => ({maxFen:50000,wireless:'must'}));
  apply('S2',6,2,lower);
  assert.deepEqual(replay(),{...base,maxFen:47000,wireless:null});
  apply('S3',7,1,() => ({maxFen:45000}));
  assert.deepEqual(replay(),q3.criteria);
});

// 每个请求在本地保留独立记录。即使网络错误没有 JSON 也要先检查来源。
function canPaint(active, sent, response, snapshot, now) {
  if (!active || active !== sent) return false;
  if (response instanceof Error) return true;
  if (response.requestId !== sent.requestId || response.criteriaRevision !== sent.criteriaRevision ||
      response.contractVersion !== sent.contractVersion) return false;
  return ['catalogRevision','policyRevision','revocationRevision'].every(k =>
    response.snapshot[k] === snapshot[k]) &&
    response.snapshot.asOf <= now && now < response.snapshot.validUntil;
}

test('Q1 迟到的成功和错误都丢弃，同条件重查、打断和切任务也不串回', () => {
  const q1 = {...q3,requestId:'Q1',criteriaRevision:1,criteria:{...base,maxFen:50000}};
  const r1 = {...reply,requestId:'Q1',criteriaRevision:1};
  const accept = (active,sent,body) => canPaint(active,sent,body,reply.snapshot,reply.snapshot.asOf);
  assert.ok(accept(q3,q3,reply));
  assert.ok(!accept(q3,q1,r1));
  assert.ok(!accept(q3,q1,new Error('过时的错误')));
  assert.ok(!accept(null,q1,r1));
  assert.ok(!accept({...q3,requestId:'Q4'},q3,reply));
  assert.ok(!accept({...q3,taskId:'other'},q3,reply));
  assert.ok(!accept(q3,q3,r1));
  assert.ok(accept(q3,q3,new Error('当前错误应由页面处理')));
});

test('过期、撤权、目录或规则变化要求复核，定稿从完整品类找回刚降价的甲', () => {
  const s = reply.snapshot;
  assert.ok(!canPaint(q3,q3,reply,s,s.validUntil));
  for (const k of ['revocationRevision','catalogRevision','policyRevision'])
    assert.ok(!canPaint(q3,q3,reply,{...s,[k]:'changed'},s.asOf));
  const updated = products.map(p => p.id === '甲' ? {...p,price:449} : p);
  assert.deepEqual(matches(finalRequest.criteria,updated),['甲','丙','戊']);
  assert.deepEqual(finalRequest.previewRef.shownIds,['丙','戊']);
});

test('片段定稿、缺尾段、空白与取消均不提交，有效结束只冻结一次', () => {
  function finish({ended=false,completed=false,expected=[],received=[],cancelled=false}) {
    if (!ended || !completed || cancelled || !expected.length ||
        expected.some(id => !received.includes(id))) return false;
    return true;
  }
  const full = {ended:true,completed:true,expected:['S1','S2'],received:['S1','S2']};
  assert.ok(!finish({...full,ended:false}));
  assert.ok(!finish({...full,completed:false}));
  assert.ok(!finish({...full,received:['S1']}));
  assert.ok(!finish({...full,expected:[],received:[]}));
  assert.ok(!finish({...full,cancelled:true}));
  let state = 'draining';
  let commits = 0;
  for (const event of [full,full]) {
    if (state === 'draining' && finish(event)) {
      state = 'submitting';
      commits++;
    }
  }
  assert.equal(commits,1);
});

test('同一会话内正式重试复用消息，拒绝换条件重放，取消先到不再执行', () => {
  const turns = new Map();
  let calls = 0;
  function submit({requestId, ...payload}) {
    const {turnId} = payload;
    const existing = turns.get(turnId);
    if (existing?.cancelled) return {requestId,status:'cancelled'};
    if (existing) assert.deepEqual(payload,existing.payload,'turnConflict');
    else turns.set(turnId, {payload:structuredClone(payload),messageId:'M'+(++calls)});
    return {requestId,messageId:turns.get(turnId).messageId};
  }
  const original = submit(finalRequest);
  assert.deepEqual(submit({...finalRequest,requestId:'F2'}),{requestId:'F2',messageId:original.messageId});
  assert.throws(() => submit({...finalRequest,requestId:'F3',criteria:base}),/turnConflict/);
  turns.set('T8',{cancelled:true});
  assert.equal(submit({...finalRequest,requestId:'F4',turnId:'T8'}).status,'cancelled');
  assert.equal(calls,1);
});
