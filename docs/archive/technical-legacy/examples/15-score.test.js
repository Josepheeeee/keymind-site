const test = require('node:test');
const assert = require('node:assert/strict');
const {score,percentile} = require('./15-score');
const example = require('./15-synthetic.json');
function change(fn) {
  const x=structuredClone(example);
  fn(x.arms[0].runs[0],x);
  return score(x)[0];
}
test('首次、改价和移除分开计时，缓存命中不重复计，输入保持不变', () => {
  const [a] = score(example);
  assert.equal(a.latency.first.p95Ms,200);
  assert.equal(a.latency.price.p95Ms,420);
  assert.equal(a.latency.remove.p95Ms,320);
  assert.deepEqual(a.latency.correction,{n:2,correct:2,p50Ms:320,p95Ms:420});
  assert.equal(a.usage.tokensPerSuccess,100);
  assert.equal(change(r=>r.calls=[{input:90,out:10}]).usage.tokensPerSuccess,100);
  assert.equal(change(r=>r.calls=[{input:90,hit:20,miss:70,out:10}]).usage.tokensPerSuccess,100);
  assert.throws(()=>change(r=>r.calls=[{input:50,hit:20,miss:70,out:10}]));
  assert.equal(a.successful,1);
  assert.deepEqual(a.beforeEnd,{correct:1,n:1});
});
test('缺改价预览时最终答案对仍失败，未知费用不填零', () => {
  const [,b] = score(example);
  assert.equal(b.correctFinal,1);
  assert.equal(b.successful,0);
  assert.equal(b.latency.correction.p95Ms,'未达');
  assert.equal(b.usage.tokens,null);
  assert.equal(b.usage.unknown,1);
  assert.equal(b.usage.tokensPerSuccess,null);
});
test('最近秩按全分母取值，失败在末尾，空集不记成零时延', () => {
  assert.equal(percentile([],0.95),null);
  assert.equal(percentile([...Array(19).fill(1),Infinity],0.95),1);
  assert.equal(percentile([...Array(18).fill(1),Infinity,Infinity],0.95),'未达');
});
test('旧帧回写、候选重复、错误金额和仅最终正确都不能通过', () => {
  for(const patch of [{atMs:2501},{ids:['丙','丙']},{pricesCorrect:false},{total:2},{state:'≤450'}]){
    const a=change(r=>Object.assign(r.paints[1],patch));
    assert.equal(a.successful,0);
    assert.equal(a.wrongFrames,1);
  }
  assert.equal(change(r=>r.paints.push({...r.paints[0],atMs:2900})).successful,0);
});
test('等价双列可交换，越权、双提交、漏任务与重复编号拦截', () => {
  assert.equal(change(r=>r.columns.reverse()).successful,1);
  assert.equal(change(r=>r.violations.push('overspend')).successful,0);
  assert.equal(change(r=>r.commits++).successful,0);
  assert.throws(()=>change((r,x)=>x.arms[1].runs.pop()));
  assert.throws(()=>change((r,x)=>x.cases.push(x.cases[0])));
});
test('每成功任务的用量包括失败任务与取消后仍计费的尝试', () => {
  const a=change((r,x)=>{
    x.cases.push({...x.cases[0],id:'second'});
    for(const arm of x.arms) arm.runs.push({...r,id:'second',violations:['staleWrite'],
      calls:[{hit:0,miss:20,out:10}]});
  });
  assert.equal(a.tasks,2);
  assert.equal(a.successful,1);
  assert.equal(a.usage.tokensPerSuccess,130);
});
