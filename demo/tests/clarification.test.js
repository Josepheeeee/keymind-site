const test=require('node:test');
const assert=require('node:assert/strict');
const flow=require('../guide-flow'), engine=require('../engine');
const base=engine.initial();
const request='想知道有没有有线键盘，配列要七五，想买白的，最好用金银轴';
const parsed={actions:[{layout:'75%'},{wireless:'wiredOnly'},{colors:['白色']},{quiet:true}]};

test('轴名只是待核实的近音词，保留原转写，只为核数询问模型',()=>{
  const probe=flow.probe(request);
  assert.ok(probe.text.includes('静音轴'));
  assert.ok(!probe.text.includes('想知道'));
  assert.ok(request.includes('金银轴'));
  for(const text of ['金银轴什么意思','我不要金银轴','我不想知道有没有有线键盘','什么是静音轴','我还要白色']){
    assert.equal(flow.probe(text),null);
  }
});
test('条件草稿只读。说对了才应用，没听准、改口或手选变动不得执行旧草稿',()=>{
  const check=flow.probeResult(flow.probe(request),parsed,base,2);
  assert.equal(check.question,true);
  assert.equal(check.draft.patch.quiet,undefined);
  assert.equal(check.draft.patch.layout,'75%');
  const yes=flow.confirmDraft('对，是静音轴。',check.draft,2);
  assert.deepEqual(yes.actions,[{layout:'75%',wireless:'wiredOnly',colors:['白色'],quiet:true}]);
  assert.equal(flow.confirmDraft('不是。',check.draft,2).actions,undefined);
  assert.equal(flow.confirmDraft('对，改成黑色。',check.draft,2),null);
  assert.equal(flow.confirmDraft('是的。',check.draft,3).actions,undefined);
  assert.equal(flow.confirmDraft('不限定轴体',check.draft,2).actions[0].quiet,null);
  assert.equal(flow.confirmDraft('对',null,2),null);
});
test('纯询价与工具权限边界，绝不执行假设中的操作或把轴名混进颜色',()=>{
  const read=flow.probe('想知道有没有白色的有线键盘');
  const check=flow.probeResult(read,{actions:[{colors:['白色']},{wireless:'wiredOnly'}]},base,1);
  assert.ok(check.draft);
  assert.equal(check.actions,undefined);
  assert.equal(flow.probeResult(read,{command:'clear',actions:[]},base,1).command,undefined);
  assert.equal(flow.probeResult(flow.probe(request),{actions:[{colors:['金色']}]},base,1).draft,undefined);
  assert.equal(flow.probeResult(read,{question:'需要补充'},base,1).question,'需要补充');
});
test('只在当前轮语音追问中接受同音确认，拒绝、撤回、解除该项分别处理',()=>{
  const {draft}=flow.probeResult(flow.probe(request),parsed,base,9);
  assert.equal(flow.confirmDraft('对视静音轴。',draft,9,true).actions[0].quiet,true);
  assert.equal(flow.confirmDraft('对视静音轴。',draft,9,false),null);
  assert.equal(flow.confirmDraft('不，我没说静音轴，先不限制轴体',draft,9,true).actions[0].quiet,null);
  for(const text of ['不是静音轴','不是','取消','算了'])assert.equal(flow.confirmDraft(text,draft,9).dismissed,true);
  assert.equal(flow.confirmDraft('对',draft,10).dismissed,true);
  assert.equal(flow.confirmDraft('对吗？',draft,9),null);
  assert.equal(flow.confirmDraft('改成黑色，先不限制轴体',draft,9),null);
  assert.equal(flow.confirmDraft('如果不限定轴体呢',draft,9),null);
  assert.equal(flow.confirmDraft('不我没说静音轴先不限制轴体',draft,9).actions[0].quiet,null);
  for(const text of ['我没说要金银轴','我不知道有没有有线键盘','如果我想知道有没有白色的','不确定是不是金银轴']){
    assert.equal(flow.probe(text),null);
  }
});
test('咨询保持只读，明确补充选购要求的正常词无需追问，不能把支持插线当纯有线',()=>{
  const terms=flow.probe('我想知道有没有纯有线键盘，配列想要七五的，我还想要白色和静音轴');
  assert.deepEqual(flow.probeResult(terms,parsed,base,1),parsed);
  assert.equal(flow.probeResult(flow.probe('想知道有没有纯有线键盘'),parsed,base,1).actions,undefined);
  assert.ok(flow.verifyWired('想要能接线用的键盘',parsed).question);
  assert.ok(flow.verifyWired('有线也可以',parsed).question);
  assert.ok(flow.verifyWired('可以插上数据线的',parsed).question);
  assert.ok(flow.verifyWired('有线无线都行',parsed).question);
  assert.deepEqual(flow.verifyWired('只考虑纯有线的',parsed),parsed);
  assert.deepEqual(flow.verifyWired('不要无线的',parsed),parsed);
});
test('新错写与反例只通过词卡读音判断，不得把识别候选当成已确认的筛选',()=>{
  for(const [field,term,variants] of [
    ['quiet','静音轴',['静音周','净音轴','静因轴','镜音轴','静音舟','静银轴']],
    ['numpad','数字区',['数字去','数自区','数子区','数字曲']]
  ]){
    for(const variant of variants){
      const input='我选白的，还需要'+variant;
      const probe=flow.probe(input);
      assert.ok(probe?.text.includes(term),variant);
      const {draft}=flow.probeResult(probe,{actions:[{colors:['白色'],[field]:true}]},base,3);
      assert.equal(draft.patch[field],undefined);
      assert.equal(draft.candidate.heard,variant);
      assert.deepEqual(flow.confirmDraft('对，是'+term,draft,3).actions,[{colors:['白色'],[field]:true}]);
    }
  }
  for(const s of ['红轴','静音轴','静音段落轴','数字区','不要数字去','净音轴是什么意思','加右边的','预算无限','银轴','静音轴和银轴']){
    assert.equal(flow.probe(s),null,s);
  }
});
