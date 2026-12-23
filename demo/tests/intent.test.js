const test=require('node:test');
const assert=require('node:assert/strict');
const Session=require('../session');
const boards=require('../directory');
const engine=require('../engine');

test('模型给出的硬条件必须逐条核对，未知静音属性不通过，配列不改价格',()=>{
  for(const [change,n] of [
    [{maxFen:50000,wireless:'must',numpad:false},208],
    [{maxFen:50000,wireless:'must',numpad:true},102],
    [{maxFen:50000,quiet:true},212],
    [{maxFen:39999},405],
    [{maxFen:50000,layout:'98%'},106],
    [{layout:'75%'},167]
  ]){
    const s=new Session(boards), round=s.begin();
    s.segment(round,{id:0,text:'只看75%配列',final:true,interpretation:{actions:[change]}});
    assert.equal(s.matches.length,n);
    assert.ok(s.matches.every(p=>engine.eligible(p,change)));
    assert.ok(s.finish(round));
    s.reset();
    assert.equal(s.matches.length,1000);
  }
});

test('已解析的口语跨轮保留，追问不改条件，迟到消息不能覆盖取消',()=>{
  const s=new Session(boards);
  const send=(round,id,text,interpretation)=>s.segment(round,{id,text,final:true,interpretation});
  let r=s.begin();
  send(r,0,'预算五百，平时在办公室用，想要无线的',{actions:[{maxFen:50000},{wireless:'must'}]});
  assert.equal(s.matches.length,310);
  s.finish(r);
  r=s.begin();
  send(r,0,'还得能用蓝牙',{question:'没有蓝牙资料，请确认。'});
  assert.equal(s.finish(r),false);
  assert.equal(s.history.length,1);
  r=s.begin();
  send(r,0,'再少五十',{actions:[{maxFen:45000}]});
  assert.equal(s.matches.length,241);
  s.cancel();
  send(r,1,'不用无线',{actions:[{wireless:null}]});
  assert.equal(s.matches.length,310);
});

test('多选颜色取并集，预算和无线仍取交集，撤销及取消均保留之前的条件',()=>{
  const s=new Session(boards);
  s.patch({maxFen:50000,wireless:'must'});
  s.begin();
  s.patch({colors:['蓝色','白色']});
  const expected=boards.filter(p=>p.price<=500&&p.wireless&&/^(暮蓝|潮汐|海盐|雾白|雪原)|·(雪白|浅蓝)/.test(p.name));
  assert.deepEqual(s.matches.map(p=>p.id),expected.map(p=>p.id));
  s.patch({colors:['白色']});
  assert.ok(!s.matches.some(p=>p.id==='K02'));
  s.undo();
  assert.ok(s.matches.some(p=>p.id==='K02'));
  s.cancel();assert.equal(s.matches.length,310);
  s.patch({colors:['紫色'],maxFen:100});
  assert.equal(s.matches.length,0);
  s.reset();assert.equal(s.matches.length,1000);
});

test('位置按屏幕顺序，选中后可以用“它”加入，两款满了不静默替换',()=>{
  const control=require('../voice-control');
  const context={pair:['K05','K02'],picks:[],selected:null};
  const run=(command,target)=>Object.assign(context,control.apply(context,{command,target}));
  run('select','left');assert.equal(context.selected,'K05');
  run('add','selected');assert.deepEqual(context.picks,['K05']);
  run('add','right');assert.deepEqual(context.picks,['K05','K02']);
  run('add','right');assert.deepEqual(context.picks,['K05','K02']);
  context.pair=['K01','K03'];
  run('add','left');assert.deepEqual(context.picks,['K05','K02']);
  assert.ok(context.notice);
  run('compare');assert.equal(context.comparing,true);
  run('swap');assert.deepEqual(context.picks,['K02','K05']);
  run('back');assert.equal(context.comparing,false);
});
