// 15 的离线计分器。输入为授权试验中整理好的标注与绘制记录，不读取麦克风或模型。
const {readFileSync} = require('node:fs');
const assert = require('node:assert/strict');
const {isDeepStrictEqual} = require('node:util');

const count = n => Number.isSafeInteger(n) && n >= 0;
const time = n => Number.isFinite(n) && n >= 0;
const distinct = ids => Array.isArray(ids) && ids.every(id => typeof id === 'string' && id.length > 0)
  && new Set(ids).size === ids.length;
function percentile(values, p) {
  if (!values.length) return null;
  const sorted = [...values].sort((a,b) => a-b);
  const value = sorted[Math.ceil(values.length*p)-1];
  return Number.isFinite(value) ? value : '未达';
}
function summarize(values) {
  return {n:values.length, correct:values.filter(Number.isFinite).length,
    p50Ms:percentile(values,0.5), p95Ms:percentile(values,0.95)};
}
function score({cases,arms}) {
  assert.ok(cases.length && distinct(cases.map(c=>c.id)), '任务编号缺失或重复');
  assert.ok(arms.length && distinct(arms.map(a=>a.name)), '方案编号缺失或重复');
  return arms.map(({name,runs}) => {
    const byId = new Map(runs.map(r=>[r.id,r]));
    assert.ok(byId.size === runs.length && runs.length === cases.length, '对照任务数量不一致');
    let successful=0, correctFinal=0, wrongFrames=0, early=0, earlyN=0, flagged=0;
    let hit=0, miss=0, unsplit=0, out=0, unknown=0, attempts=0;
    const delays = {all:[], first:[], correction:[], price:[], remove:[], undo:[], change:[]};
    const failures = [];
    for (const c of cases) {
      const r = byId.get(c.id);
      assert.ok(r, '缺少配对任务 '+c.id);
      assert.ok(c.steps.length && distinct(c.steps.map(s=>s.id)), '动作编号无效');
      assert.ok(time(c.endMs) && time(c.speechEndMs) && c.endMs >= c.speechEndMs);
      assert.ok(Array.isArray(r.violations) && count(r.commits) && [0,1].includes(c.commits));
      assert.ok(c.acceptedColumns.length && c.acceptedColumns.every(distinct));
      assert.ok(Array.isArray(r.columns) && Array.isArray(r.paints));
      for (const f of r.paints)
        assert.ok(time(f.atMs) && c.steps.some(s=>s.id===f.step), '未知绘制事件');
      const validFinal = r.commits === c.commits &&
        c.acceptedColumns.some(ids => isDeepStrictEqual(ids,r.columns));
      if (validFinal) correctFinal++;
      if (r.violations.length) flagged++;
      let pass = validFinal && !r.violations.length;
      for (const [i,s] of c.steps.entries()) {
        const until = c.steps[i+1]?.atMs ?? c.endMs;
        assert.ok(time(s.atMs) && s.atMs < until && s.atMs <= c.speechEndMs);
        assert.ok(i===0 ? s.kind === 'first' : ['add','price','remove','undo','change'].includes(s.kind));
        assert.ok(typeof s.state === 'string' && s.state && distinct(s.ids) && count(s.total)
          && s.total >= s.ids.length, '预期标签或编号不完整');
        let latency = Infinity;
        for (const f of r.paints.filter(f=>f.step === s.id)) {
          const right = f.atMs >= s.atMs && f.atMs < until && f.state === s.state &&
            f.total === s.total && f.pricesCorrect === true &&
            isDeepStrictEqual(f.ids,s.ids);
          if (right) latency = Math.min(latency,f.atMs-s.atMs);
          else { wrongFrames++; pass = false; }
        }
        delays.all.push(latency);
        if (s.kind === 'first') delays.first.push(latency);
        else if (s.kind !== 'add') {
          delays.correction.push(latency);
          delays[s.kind].push(latency);
        }
        if (!Number.isFinite(latency)) pass = false;
        if (s.kind === 'first' && c.earlyEligible) {
          earlyN++;
          if (s.atMs + latency < c.speechEndMs) early++;
          else pass = false;
        }
      }
      if (pass) successful++;
      else failures.push(c.id);
      assert.ok(Array.isArray(r.calls),'缺失调用记录，未调用请给空列表');
      for (const call of r.calls) {
        attempts++;
        if (!call || !count(call.out)) { unknown++; continue; }
        if (count(call.hit) && count(call.miss)) {
          if (call.input != null) assert.equal(call.input,call.hit+call.miss,'输入用量不一致');
          hit += call.hit;
          miss += call.miss;
        } else if (count(call.input)) unsplit += call.input;
        else { unknown++; continue; }
        out += call.out;
      }
    }
    const tokens = unknown ? null : hit+miss+unsplit+out;
    return {name, tasks:cases.length, successful, failures, correctFinal, flagged, wrongFrames,
      beforeEnd:{correct:early,n:earlyN},
      latency:Object.fromEntries(Object.entries(delays).map(([k,v])=>[k,summarize(v)])),
      usage:{attempts, unknown, knownHit:hit, knownMiss:miss, unsplitInput:unsplit, knownOutput:out, tokens,
        tokensPerSuccess:successful && tokens !== null ? tokens/successful : null}};
  });
}
if (require.main === module) {
  assert.ok(process.argv[2], '请指定评测 JSON 文件');
  const input = JSON.parse(readFileSync(process.argv[2],'utf8').replace(/^\uFEFF/,''));
  console.log(JSON.stringify(score(input), null, 2));
}
module.exports = {score, percentile};
