const test=require('node:test'), assert=require('node:assert/strict');
const flow=require('../guide-flow'),kb=require('../knowledge');
test('精确术语可以查卡，裸的筛选条件交给语义模型判别',()=>{
  for(const t of ['无线','静音轴','数字区','带数字区的','预算','白色','75%','我还要无线的'])assert.equal(flow.localCard(t,kb),null);
  for(const t of ['dB','什么是数字区','PBT是什么','解释一下静音轴'])assert.ok(flow.localCard(t,kb));
});
test('回查只能看到当前已确认条件和选择，读操作不会改动',()=>{
  const active={tags:[['maxFen','最高 500 元'],['wireless','必须无线']],picks:['雾白 75'],selected:'暮蓝 98'};
  assert.match(flow.recall('budget',active),/500/);
  assert.doesNotMatch(flow.recall('budget',active),/无线/);
  assert.match(flow.recall('selection',active),/暮蓝/);
  assert.match(flow.recall('picks',active),/雾白/);
  assert.match(flow.recall('criteria',active),/无线/);
  assert.deepEqual(active.picks,['雾白 75']);
  assert.doesNotMatch(flow.recall('criteria',{tags:[],picks:[]}),/无线/);
});
test('给模型的上下文不含商品编号、完整对话和私人字段',()=>{
  const page=flow.context({ids:['K01','K02'],context:{field:'配列',name:'型号',term:'75%'}},['K01'],'K02','filter');
  assert.deepEqual(page,{focus:'配列',visible:2,picked:1,selected:true,last:'filter'});
  assert.equal(flow.context({ids:[]},[],null,'恶意内容').last,'');
});
test('问具体商品查版本事实，没指定唯一型号时澄清，不把术语解释当成有无',()=>{
  const items=[{name:'雾白',numpad:false,priceFen:25000},{name:'暮蓝',numpad:true,priceFen:35000}];
  assert.match(flow.productFact(items,'right','numpad'),/暮蓝.*有独立数字区/);
  assert.match(flow.productFact(items,'this','numpad'),/哪一款/);
  assert.match(flow.productFact([items[0]],'this','numpad'),/没有独立数字区/);
  assert.match(flow.productFact(items,'left','price'),/250 元/);
  assert.match(flow.productFact(items,'right','wireless'),/未核实/);
});
test('对比页回查同时说明对比的两款和当前单选，不混淆两个状态',()=>{
  const result=flow.recall('selection',{comparing:true,selected:'暮蓝',picks:['雾白','暮蓝']});
  assert.match(result,/对比栏里有 雾白 和 暮蓝/);
  assert.match(result,/选中的是 暮蓝/);
});
test('三列的第二款与最右款分开定位，明确型号只允许选可见商品',()=>{
  const row={visibleIds:['A','B','C'],ids:['A','C']};
  assert.deepEqual(flow.positions(row,'right','要第二款'),['A','B']);
  assert.deepEqual(flow.positions(row,'right','右手边这款'),['A','C']);
  assert.deepEqual(flow.positions(row,'right','右边第二款'),[]);
  const control=require('../voice-control');
  const pair=flow.positions(row,'named','选B');
  const select=namedId=>control.apply({pair,picks:[],namedId},{command:'select',target:'named'}).selected;
  assert.equal(select('B'),'B');
  assert.equal(select('D'),undefined);
});
