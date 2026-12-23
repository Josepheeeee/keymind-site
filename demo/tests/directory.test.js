const test=require('node:test');
const assert=require('node:assert/strict');
const original=require('../../public/catalog');
const Session=require('../session');
const engine=require('../engine');
const boards=require('../directory');

test('浏览和助手共用原来的1000个编号、价格、无线和数字区，声级没有实测值',()=>{
  assert.equal(boards.length,1000);
  const conditions={maxFen:45000,wireless:'must'};
  assert.deepEqual(boards.filter(p=>engine.eligible(p,conditions)),engine.rank(boards,conditions));
  for (const [i,p] of boards.entries()) {
    const v=original[i];
    assert.deepEqual([p.id,p.name,p.priceFen,p.wireless,p.numpad,p.quiet],
      [v.id,v.name,v.price*100,v.wireless,v.numpad,v.quiet]);
    assert.equal(p.db,undefined);
  }
  assert.deepEqual(engine.rank(boards).map(p=>p.id), original.map(p=>p.id));
});

test('每次改口都按全库核对精确编号，取消无线恢复有线款，上一轮保留',()=>{
  const s=new Session(boards);
  const r=s.begin();
  const cases=[['500元以内',500,false,620],['必须无线',500,true,310],['改到450元',450,true,241],['取消无线要求',450,false,513]];
  for(const [id,[text,price,wireless,n]] of cases.entries()){
    s.segment(r,{id,text,final:true});
    assert.equal(s.matches.length,n);
    const shown=engine.pair(s.matches,s.current).map(p=>p.id);
    assert.deepEqual(shown,['K01',['K05','K02','K03','K05'][id]]);
    assert.deepEqual(s.matches.map(p=>p.id), original.filter(p=>p.price<=price&&(!wireless||p.wireless)).map(p=>p.id));
    assert.equal(s.history.length,0);
  }
  assert.ok(s.finish(r));
  s.begin(); s.command('撤销上一步');
  assert.equal(s.matches.length,241);
  assert.equal(s.history[0].ids.length,513);
});

test('无实测声级时用静音轴标记体现偏好，保留低价选择和未知项',()=>{
  const s=new Session(boards);s.begin();
  s.command('500以内，必须无线，安静和便宜都要');
  const pair=s.matches.slice(0,2);
  assert.ok(pair.some(p=>p.quiet===true));
  assert.ok(pair.some(p=>p.price===159));
  assert.ok(s.matches.some(p=>p.id==='K04'));
  assert.equal(s.matches.length,310);
});
