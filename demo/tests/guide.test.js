const test=require('node:test');
const assert=require('node:assert/strict');
const guide=require('../guide');
const kb=require('../knowledge');
const [a,b]=require('../directory');
test('术语查询命中审定知识，dB 和 dBA 含义有区别，不把分贝数当商品实测',()=>{
  for(const q of ['DB 是什么意思','ｄＢ','dBA','分贝'])assert.equal(kb.answer(q)?.id,'level');
  assert.match(kb.answer('DB').summary,/分贝/);
  assert.match(guide.explain({term:'静音线性轴',field:'轴体',name:a.name},kb),/没有整机实测/);
  assert.match(guide.explain(null,kb),/哪个参数/);
});
test('比较用同版价格，按用途区分建议，缺价或口径不同不得推断差价',()=>{
  const response=guide.compare([b,a],'typing');
  assert.match(response,/贵 100 元/);
  assert.match(response,/没必要/);
  assert.doesNotMatch(response,/K0[12]|左侧|右侧/);
  for(const p of [{priceFen:null},{priceUnit:'套'},{priceExpired:true}])
    assert.doesNotMatch(guide.compare([a,{...b,...p}]),/100 元/);
});
test('换位需要重新确认，旧指令不写入新商品',()=>{
  assert.equal(guide.changed([a.id,b.id],[a.id,b.id],'left',x=>x),'');
  const message=guide.changed([a.id,b.id],[b.id,a.id],'left',id=>id===a.id?a.name:b.name);
  assert.ok(message.includes(a.name)&&message.includes(b.name));
});
test('目录没有蓝牙字段，不能用必须无线替代蓝牙要求',()=>{
  const result=guide.verify('预算500元，只要蓝牙连接',{actions:[{maxFen:50000},{wireless:'must'}]});
  assert.match(result.question,/蓝牙/);
  assert.equal(result.actions,undefined);
  assert.equal(guide.verify('无线就行',{actions:[{wireless:'must'}]}).actions.length,1);
});
