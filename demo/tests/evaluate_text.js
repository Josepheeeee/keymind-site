// node demo/tests/evaluate_text.js。固定文本诊断，无音频、页面或线上调用。
'use strict';
const {isDeepStrictEqual: same} = require('node:util');
const Session = require('../session');
const products = require('../directory');
const raw = require('../../public/catalog');
if (raw.length !== 1000 || new Set(raw.map(p => p.id)).size !== 1000) throw Error('需要 1000 个唯一版本');

// 人工标注每步完整意图，金额单位为元。独立从原始目录取集合，不调用被测排序、过滤或解析函数。
const goal = (max = null, wireless = null, numpad = null, min = null, preferences = [], equal = []) =>
  ({minFen:min === null ? null : Math.round(min*100),maxFen:max === null ? null : Math.round(max*100),
    wireless,numpad,quiet:null,layout:null,colors:null,preferences,equalPriorityGroups:equal});
const all = goal(), w = 'must', b = goal(500), bw = goal(500,w), c = goal(450), cw = goal(450,w);
const equal = goal(500,w,null,null,['quiet','price'],[['quiet','price']]);
function oracle(g) {
  return new Set(raw.filter(p => (g.minFen===null || p.price*100>=g.minFen) &&
    (g.maxFen===null || p.price*100<=g.maxFen) &&
    (g.wireless===null || p.wireless===(g.wireless===w)) &&
    (g.numpad===null || p.numpad===g.numpad)).map(p=>p.id));
}
const cases = [
  ['预算','上限',['五百以内',b],['改到四百五',c],['再加五十',b]],
  ['预算','区间',['三百到五百元',goal(500,null,null,300)],['取消下限',b]],
  ['预算','分币',['预算399.99元',goal(399.99)]],
  ['预算','等价',['正好399元',goal(399,null,null,399)]],
  ['预算','下限',['最低价450',goal(null,null,null,450)]],
  ['预算','空集',['预算1元',goal(1)],['取消预算',all]],
  ['预算','倒置',['500以内',b],['最低600',b,'ask']],
  ['连接与数字区','同时',['必须无线，还要有数字区',goal(null,w,true)],['不要数字区',goal(null,w,false)]],
  ['连接与数字区','有线',['只考虑有线',goal(null,'wiredOnly')],['取消连接要求',all]],
  ['连接与数字区','重查',['预算500，必须无线',bw],['提交',bw,'finish'],['必须有数字区',goal(500,w,true)],['撤销上一步',bw]],
  ['同轮改口','分段',['500元以内',b],['必须无线',bw],['改到450',cw],['取消无线要求',c],['撤销',cw]],
  ['同轮改口','整句',['500元以内，必须无线，改到450，取消无线',c],['撤销上一步',cw]],
  ['同轮改口','半句修订',['预算500元',b,'partial'],['预算450元',c,'partial'],['预算450元，必须无线',cw]],
  ['同轮改口','同音',['必须无限，预算450',cw],['取消五线要求',c]],
  ['跨轮','取消预算',['450以内，必须无线',cw],['提交',cw,'finish'],['取消预算',goal(null,w)],['取消本轮',cw,'cancel']],
  ['跨轮','取消无线',['500以内，必须无线',bw],['提交',bw,'finish'],['改成450，取消无线',c],['提交',c,'finish'],['撤销上一步',cw]],
  ['跨轮','保留否定',['预算500，必须无线',bw],['提交',bw,'finish'],['不要取消无线',bw],['无线不是必须',b]],
  ['澄清','代词',['预算500，必须无线',bw],['改到450，取消那个',bw,'ask']],
  ['澄清','预算二选一',['500还是450',all,'ask']],
  ['澄清','无线歧义',['预算500',b],['不要无线',b,'ask']],
  ['偏好','同级',['500以内必须无线，安静便宜都要',equal]],
  ['偏好','反序',['500以内必须无线，便宜安静都要',equal]],
  ['偏好','优先',['预算500，必须无线，安静优先',goal(500,w,null,null,['quiet'])]],
];
function empty() {
  return {tasks:0,passed:0,steps:0,criteria:0,sets:0,process:0,violatingSteps:0,loosened:0,
    nonempty:0,falseEmpty:0,trueEmpty:0,correctEmpty:0,hit:0,returned:0,expected:0};
}
const groups={}, total=empty(), failures=[];
for (const [group,name,...steps] of cases) {
  const groupStats = groups[group] ??= empty();
  const s = new Session(products);
  s.toggle('K01'); s.toggle('K02');
  let passed=true, id=0, history=0;
  for (const [text,g,action] of steps) {
    const r=s.begin();
    if (action==='finish') {s.finish(r);history++;}
    else if (action==='cancel') s.cancel();
    else {s.segment(r,{id,text,final:action!=='partial'}); if(action!=='partial') id++;}
    const want=oracle(g), rows=s.matches.map(p=>p.id), got=new Set(rows);
    const excess=[...got].filter(x=>!want.has(x)), missing=[...want].filter(x=>!got.has(x));
    const criteria=same(g,s.current), sets=!excess.length&&!missing.length&&rows.length===got.size;
    const processOk=Boolean(s.question)===(action==='ask') && s.history.length===history &&
      s.active===!['finish','cancel'].includes(action) && same(s.picks,['K01','K02']);
    const t=s.current;
    const loose=(g.maxFen!==null&&(t.maxFen===null||t.maxFen>g.maxFen))||
      (g.minFen!==null&&(t.minFen===null||t.minFen<g.minFen))||
      (g.wireless!==null&&t.wireless===null)||(g.numpad!==null&&t.numpad===null);
    for(const m of [groupStats,total]) {
      m.steps++; m.criteria+=+criteria; m.sets+=+sets; m.process+=+processOk;
      m.violatingSteps+=+(excess.length>0); m.loosened+=+loose;
      m.nonempty+=+(want.size>0);m.falseEmpty+=+(want.size>0&&!got.size);
      m.trueEmpty+=+!want.size;m.correctEmpty+=+(!want.size&&!got.size);
      m.hit+=got.size-excess.length; m.returned+=rows.length; m.expected+=want.size;
    }
    if (!criteria||!sets||!processOk||loose) {
      passed=false;
      failures.push({group,name,text,want:g,got:t,question:s.question,processOk,
        extra:excess.length,missing:missing.length,extraIDs:excess.slice(0,5),missingIDs:missing.slice(0,5)});
    }
  }
  for(const m of [groupStats,total]) {m.tasks++;m.passed+=+passed;}
}
// 这些硬要求超出六个条件字段的表达范围。另报原始行为，不算作正常匹配成功。
const unsupported=[
  ['只看75%配列',raw.filter(p=>p.layout==='75%').length],
  ['必须是静音轴',raw.filter(p=>p.quiet===true).length],
  ['只要蓝牙连接',null],
  ['必须支持热插拔',null]
].map(([text,referenceCount])=>{
  const s=new Session(products);s.begin();s.command(text);
  return {text,referenceCount,expected:'未支持时保留原条件并明确提示能力限制',
    question:s.question,conditions:s.current,returned:s.matches.length};
});
console.log(JSON.stringify({size:raw.length,groups,total,failures,unsupported},null,2));
