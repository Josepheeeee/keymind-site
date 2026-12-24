const test = require('node:test');
const assert = require('node:assert/strict');
const Session = require('../session');
const items = require('../catalog');
const start = () => new Session(items);
const ids = s => s.matches.map(x=>x.id).sort().join('');
const expected = x => [...x].sort().join('');

test('无线不是必须的同音误识别只在已有无线要求和完整独立短句中生效',()=>{
  const s=start();
  s.patch({maxFen:45000,wireless:'must'});
  s.begin();
  for (const text of ['诬陷','诬陷不是','我没说诬陷不是必须','诬陷不是必须的吗','诬陷不是必须保留']) {
    s.command(text);
    assert.equal(s.current.wireless,'must');
  }
  s.command('诬陷不是必须');
  assert.equal(s.current.wireless,null);
  assert.equal(s.current.maxFen,45000);
  s.patch({wireless:'wiredOnly'});
  s.command('诬陷不是必须');
  assert.equal(s.current.wireless,'wiredOnly');
});

test('明确撤掉“五线要求”兼容口述同音，缺词或五线谱不作推断',()=>{
  const s=start();
  s.patch({maxFen:45000,wireless:'must'});
  s.begin();
  for(const text of ['取消五线谱','取消五','必须无','取消五线','不要取消五线要求']) {
    s.command(text);
    assert.equal(s.current.wireless,'must');
  }
  s.command('取消五线要求');
  assert.equal(s.current.wireless,null);
  assert.equal(s.current.maxFen,45000);
});

test('含糊的复合要求既不改价也不选定，等待澄清后再提交',()=>{
  for(const text of ['改到450，取消那个','取消那个，就选左边']) {
    const s=start();s.patch({maxFen:50000,wireless:'must'});
    const r=s.begin();
    s.segment(r,{id:0,text,final:true});
    assert.ok(s.question);
    assert.equal(s.current.maxFen,50000);
    assert.equal(s.choice,null);
    assert.equal(s.finish(r),false);
    assert.equal(s.history.length,0);
    assert.equal(s.active,false);
    assert.equal(ids(s),expected('甲乙丙'));
  }
});

test('同一轮前一段有改动，尾句不明确，结束时回到轮前状态',()=>{
  const s=start(),r=s.begin();
  s.segment(r,{id:0,text:'500以内',final:true});
  s.segment(r,{id:1,text:'取消那个',final:true});
  assert.equal(s.finish(r),false);
  assert.equal(s.current.maxFen,null);
  assert.equal(s.history.length,0);
});

test('下一轮撤销只退最后一个条件，取消撤销轮不消耗历史',()=>{
  const s=start();
  s.patch({maxFen:50000,wireless:'must'});
  let r=s.begin();
  s.command('改到450，再取消无线');
  s.finish(r);
  s.begin();s.command('撤销上一步');
  assert.equal(s.current.wireless,'must');
  assert.equal(s.current.maxFen,45000);
  s.cancel();
  assert.equal(s.current.wireless,null);
  r=s.begin();s.command('撤销上一步');
  assert.ok(s.finish(r));
  assert.equal(ids(s),'丙');
  assert.equal(s.current.maxFen,45000);
  s.undo();assert.equal(s.current.maxFen,50000);
});

test('正在说时预览 4→3→1→2，手选不动，重复结束只提交一次',()=>{
  const s=start();
  s.toggle('乙'); s.toggle('甲');
  const round=s.begin();
  ['500 元以内','必须无线','改到 450','取消无线要求'].forEach((text,i)=>{
    s.segment(round,{id:i,text,final:true});
    assert.equal(ids(s),expected(['甲乙丙戊','甲乙丙','丙','丙戊'][i]));
    assert.equal(s.history.length,0);
  });
  assert.ok(s.finish(round)); assert.ok(!s.finish(round));
  assert.equal(s.history.length,1);
  assert.deepEqual(s.picks,['乙','甲']);
});
test('跨轮删除，取消整轮恢复旧条件，无声不提交',()=>{
  const s=start();
  const first=s.begin();
  s.segment(first,{id:0,text:'450以内，必须无线',final:true});
  s.finish(first);
  const second=s.begin();
  s.segment(second,{id:0,text:'取消预算',final:true});
  assert.equal(ids(s),expected('甲乙丙丁'));
  s.cancel();
  s.segment(second,{id:1,text:'取消无线',final:true});
  assert.equal(ids(s),'丙');
  assert.equal(s.finish(s.begin()),false);
  assert.equal(s.history.length,1);
});
test('一句和分句撤销都只恢复无线，同一段的相对金额只计算一次',()=>{
  for(const parts of [['改到450，再取消无线'],['改到450','取消无线']]){
    const s=start();
    s.patch({maxFen:50000,wireless:'must'});
    const r=s.begin();
    parts.forEach((text,i)=>s.segment(r,{id:i,text,final:true}));
    s.undo();
    assert.equal(ids(s),'丙');
    assert.equal(s.current.maxFen,45000);
    s.segment(r,{id:5,text:'上限再少五十',final:false});
    s.segment(r,{id:5,text:'上限再少五十',final:true});
    assert.equal(s.current.maxFen,40000);
  }
});
test('手动移除早于最终转写，晚到内容不能盖回条件',()=>{
  const s=start(),r=s.begin();
  s.segment(r,{id:0,text:'500以内，必须无线',final:false});
  s.patch({maxFen:47000});s.patch({wireless:null});
  s.segment(r,{id:0,text:'五百以内，必须无线',final:true});
  assert.equal(s.current.maxFen,47000);
  assert.equal(s.current.wireless,null);
  s.segment(r,{id:1,text:'改到450以内',final:true});
  assert.equal(ids(s),expected('丙戊'));
});
test('同一段复合指令撤销只退最后一步，下一条新要求不被重复撤销',()=>{
  const s=start();
  s.patch({maxFen:50000,wireless:'must'});
  const r=s.begin();
  s.segment(r,{id:0,text:'改到450再取消无线撤销上一步',final:true});
  assert.equal(s.current.maxFen,45000);
  assert.equal(s.current.wireless,'must');
  s.segment(r,{id:1,text:'取消预算',final:true});
  assert.equal(ids(s),expected('甲乙丙丁'));
});
test('区间改动不明时保留结果，点击指定端点后提交；零匹配能恢复',()=>{
  const s=start();s.patch({minFen:40000,maxFen:60000});
  const r=s.begin();
  s.segment(r,{id:0,text:'改成五百',final:true});
  assert.ok(s.question);assert.equal(s.current.maxFen,60000);
  s.patch({maxFen:50000}); s.finish(r);
  assert.equal(s.current.minFen,40000);
  s.patch({maxFen:10000,minFen:null});assert.equal(s.matches.length,0);
  s.reset();assert.equal(s.matches.length,5);
});
