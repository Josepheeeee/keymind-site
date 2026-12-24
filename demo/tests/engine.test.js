'use strict';
const test = require('node:test');
const assert = require('node:assert/strict');
const { readFileSync } = require('node:fs');
const vm = require('node:vm');
const { initial, parse, rank } = require('../engine.js');

const products = Object.freeze(require('../catalog.js'));
function apply(text, current = initial()) {
  return Object.assign({}, current, ...parse(text, current).actions);
}
function ids(criteria, rows = products) {
  return rank(rows, criteria).map(p => p.id).join('');
}

test('可直接用 script 打开，初始状态、输入与返回商品互相独立', () => {
  const context = { window:{} };
  vm.runInNewContext(readFileSync(require.resolve('../engine.js'), 'utf8'), context);
  assert.equal(typeof context.window.KeyMindEngine.parse, 'function');
  const a = initial(), b = initial();
  a.preferences.push('price');
  assert.deepEqual(b, {minFen:null, maxFen:null, wireless:null, numpad:null, quiet:null, layout:null, colors:null, preferences:[], equalPriorityGroups:[]});
  const frozen = Object.freeze({...b, preferences:Object.freeze([]), equalPriorityGroups:Object.freeze([])});
  assert.equal(rank(products, apply('安静优先', frozen))[0], products[3]);
  assert.deepEqual(frozen, b);
});

test('T65 跨轮单项移除、纠正、无标点连续识别按原顺序给出动作', () => {
  let c = initial();
  for (const [text, expected] of [['五百元以内','甲乙丙戊'],['还要无线','甲乙丙'],
    ['不对，改到四百五','丙'],['取消之前的无线要求','丙戊']]) {
    c = apply(text, c);
    assert.equal(ids(c), expected, text);
  }
  const base = apply('500以内必须无线');
  assert.deepEqual(parse('改到450再取消无线', base).actions, [{maxFen:45000}, {wireless:null}]);
  assert.deepEqual(parse('改到450，再取消无线', base).actions, [{maxFen:45000}, {wireless:null}]);
  assert.equal(ids(apply('五百元以内必须无限改到四百五十元以内取消无线要求')), '丙戊');
  assert.equal(ids(apply('五百以内必须无线改成四百五十以内无线不是必须')), '丙戊');
  assert.equal(ids(apply('预算不限', base)), '甲乙丙丁');
});

test('T64 端点含等号，单端修改、精确金额、移除、冲突、左右和区间省略', () => {
  const rows = [449,450,500,501,550,551].map(y => ({id:String(y), priceFen:y*100}));
  let c = initial();
  for (const [text, expected] of [
    ['500元以内',[449,450,500]], ['500左右',[449,450,500]], ['四百五到五百五十块',[450,500,501,550]],
    ['最高改成五百',[450,500]], ['最低改到510',[450,500]], ['最低也是500',[500]],
    ['取消最低价',[449,450,500]], ['取消预算',[449,450,500,501,550,551]]
  ]) {
    c = apply(text, c);
    assert.deepEqual(rank(rows,c).map(p => Number(p.id)), expected, text);
  }
  for (const phrase of ['400到600元', '四百至六百', '400-600', '400～600块', '预算从四百元到六百元']) {
    const range = apply(phrase);
    assert.deepEqual([range.minFen,range.maxFen],[40000,60000],phrase);
    const ambiguous = parse('改成500', range);
    assert.deepEqual(ambiguous.actions, []);
    assert.match(ambiguous.question,/最高.*只看/);
    assert.deepEqual(parse('只看五百元',range).actions,[{minFen:50000,maxFen:50000}]);
    assert.ok(parse('最高改到300',range).question);
    assert.deepEqual(parse('取消价格上限',range).actions,[{maxFen:null}]);
  }
  for (const phrase of ['大约500块','500元左右','550到450','预算-1','预算500.001']) {
    assert.deepEqual(parse(phrase,initial()).actions,[],phrase);
    assert.ok(parse(phrase,initial()).question,phrase);
  }
});

test('人民币口语、数字、相对金额，用分计算且不以零表示不限', () => {
  for (const [text,n] of [['上限五百',50000],['不超过四百零五元',40500],['四百二以内',42000],
    ['预算两千五',250000],['最多三百九十九点五',39950],['最高 ４９９.９９ 元',49999],
    ['价格不高于0元',0],['不要超过一千零二十块',102000]]) {
    assert.equal(apply(text).maxFen,n,text);
  }
  assert.equal(apply('至少三百元').minFen,30000);
  assert.deepEqual(parse('五百以内上限再少五十再降20元').actions, [{maxFen:50000},{maxFen:45000},{maxFen:43000}]);
  const range = apply('三百到六百');
  assert.equal(apply('最低提高五十',range).minFen,35000);
  assert.equal(apply('上限加一百',range).maxFen,70000);
  assert.ok(parse('再少五十').question);
  assert.equal(apply('再便宜一点',range).maxFen,60000);
});

test('否定、软偏好、仅有线、歧义与不完整输入不可误删', () => {
  const base = apply('必须无线');
  for (const phrase of ['有线也行','有线也可以','不限连接方式','把无线要求去掉','无线可以不要','不一定要无线']) {
    assert.equal(apply(phrase,base).wireless,null,phrase);
  }
  assert.equal(ids(apply('只要有线',base)),'戊');
  assert.equal(ids(apply('只看有线键盘')),'戊');
  const soft = apply('无线不是必须，最好有', base);
  assert.equal(soft.wireless,null);
  assert.deepEqual(soft.preferences,['wireless']);
  assert.equal(ids(soft),'甲乙丙丁戊');
  assert.equal(apply('最好无线').wireless,null);
  assert.equal(apply('必须无限').wireless,'must');
  assert.equal(apply('预算无限',base).wireless,'must');
  for (const phrase of ['不要无线','取消那个','无线是什么意思','无线还是有线','不用取消无线']) {
    const r = parse(phrase,base);
    assert.deepEqual(r.actions,[],phrase);
    assert.equal(r.control,undefined);
  }
  assert.ok(parse('不要无线',base).question);
  for (const phrase of ['五百……','先等等，不对','就选…','取消之前的']) {
    assert.ok(parse(phrase,base).pending,phrase);
    assert.deepEqual(parse(phrase,base).actions,[]);
  }
  assert.deepEqual(parse('上限450，取消那个',base).actions,[{maxFen:45000}]);
});

test('T54 同轴比较，明确优先级与同级目标可切换，组内顺序不影响结果', () => {
  const base = apply('预算五百以内必须无线');
  for (const phrase of ['安静和便宜都要','既要便宜又要安静','越安静越好也想省钱','安静、便宜同样重要']) {
    const c = apply(phrase,base);
    assert.deepEqual(c.equalPriorityGroups,[['quiet','price']],phrase);
    assert.equal(ids(c),'甲丙乙',phrase);
    assert.equal(ids(c,[...products].reverse()),'甲丙乙');
    assert.equal(ids(apply('安静第一',c)),'甲乙丙');
    assert.equal(ids(apply('省钱第一，其次安静',c)),'丙甲乙');
    const removed = apply('取消安静偏好',c);
    assert.deepEqual(removed.preferences,['price']);
    assert.deepEqual(removed.equalPriorityGroups,[]);
  }
  assert.equal(ids(apply('越安静越好',base)),'甲乙丙');
  assert.equal(ids(apply('怕吵',base)),'甲乙丙');
  assert.equal(ids(apply('便宜优先',base)),'丙甲乙');
  const extra = {id:'己',priceFen:37900,db:40,wireless:true,numpad:false};
  assert.equal(ids(apply('安静便宜都要',base),[extra,...products]),'甲丙己乙');
});

test('T56 数字区与连接条件未知不算命中，零结果能经指定删除恢复', () => {
  const c = apply('预算四百以内，必须无线，还要数字区');
  assert.equal(ids(c),'');
  assert.equal(ids(apply('取消预算',c)),'乙丁');
  assert.equal(ids(apply('去掉数字区',c)),'丙');
  assert.equal(ids(apply('不要数字小键盘')),'甲丙戊');
  assert.equal(ids(apply('只要有线'),[{id:'unknown',priceFen:1,wireless:null}]),'');
  assert.equal(ids(initial(),[...products,products[1],{id:'?',priceFen:null}]),'甲乙丙丁戊');
});

test('T59 只有明确选择才指向对应列，撤销、整轮取消、清空与移除单项分开', () => {
  for (const [text,target] of [['就选右边这款','right'],['我要左边那个','left'],['选第二款','right'],['就选丙','丙']]) {
    assert.equal(parse(text).choice,target,text);
  }
  for (const text of ['右边挺好看','对比一下右边','不选左边这款','要不要选右边','就选右边还是左边']) {
    assert.equal(parse(text).choice,undefined,text);
  }
  for (const [text,control] of [['撤销上一步','undo'],['取消本轮','cancel'],['重新开始','reset'],['清空全部条件','reset']]) {
    assert.equal(parse(text).control,control);
  }
  assert.equal(parse('取消最低价').control,undefined);
});

test('本地目录 · 依次使用七条快捷示例，验证空集和放宽后重新进入的版本', () => {
  let c=initial();
  for (const [text,expected] of [['500 元以内','甲乙丙戊'],['必须无线','甲乙丙'],['改到 450 元','丙'],
    ['取消无线要求','丙戊'],['安静和便宜都要','丙戊'],['要数字区',''],['取消预算','乙丁']]) {
    c=apply(text,c);
    assert.equal(ids(c),expected,text);
  }
  assert.deepEqual(c.equalPriorityGroups,[['quiet','price']]);
});

test('口述左右侧或虚构型号选款，询问、数量和型号不匹配不算选定', () => {
  for (const [text,choice] of [['就右边这款','right'],['就左边这个','left'],['就右侧那把','right'],
    ['我选雾屿','甲'],['我选松岚 98','乙'],['我选琥珀68','丙'],['我要霞光九十八','丁'],['就选薄荷75吧','戊']]) {
    assert.equal(parse(text).choice,choice,text);
  }
  for (const text of ['我选薄荷98','我要一把键盘','我选一款','我不要右边这款','我选右边好吗','要不要选雾屿','右边这款']) {
    assert.equal(parse(text).choice,undefined,text);
  }
});

test('完整金额优先于局部数字，不确定的区间、备选金额和半句话保留原值', () => {
  for (const text of ['预算控制在400到600元','把预算改成四百到六百','预算400-600','价格在400到600之间']) {
    assert.deepEqual(parse(text).actions,[{minFen:40000,maxFen:60000}],text);
  }
  assert.deepEqual(parse('预算500元以上').actions,[{minFen:50000}]);
  assert.deepEqual(parse('只看500元以下').actions,[{maxFen:50000}]);
  assert.deepEqual(parse('只看500元以上').actions,[{minFen:50000}]);
  assert.deepEqual(parse('只看400到600元').actions,[{minFen:40000,maxFen:60000}]);
  assert.deepEqual(parse('只看500元左右').actions,[]);
  assert.ok(parse('只看500元左右').question);
  assert.deepEqual(parse('最低不要低于四百元').actions,[{minFen:40000}]);
  assert.deepEqual(parse('预算500到').actions,[]);
  assert.ok(parse('预算500到').pending);
  assert.ok(parse('500以内或者600以内').question);
  assert.deepEqual(parse('五百以内还是六百以内，要无线').actions,[{wireless:'must'}]);
  assert.deepEqual(parse('再便宜五十块',apply('五百以内')).actions,[{maxFen:45000}]);
});

test('自然话术与否定词，取消排序不改硬预算', () => {
  const base=apply('500以内必须无线，安静和便宜都要');
  for (const text of ['不一定非得是无线的','无线不是硬性要求','不用管无线了','取消掉上次那个必须无线',
    '有线无线都行','有线的也能接受','我不需要无线','不用无线了','取消无线的要求']) {
    assert.equal(apply(text,base).wireless,null,text);
  }
  const removed=apply('不考虑价格排序了',base);
  assert.equal(removed.maxFen,50000);
  assert.deepEqual(removed.preferences,['quiet']);
  assert.equal(parse('不要无线我只要有线').question,undefined);
  assert.equal(apply('不要无线我只要有线').wireless,'wiredOnly');
  assert.deepEqual(apply('安静和价格都要').equalPriorityGroups,[['quiet','price']]);
  assert.deepEqual(apply('无线和数字区都要'),{...initial(),wireless:'must',numpad:true});
  assert.equal(apply('必须有无线和数字区').numpad,true);
  assert.deepEqual(parse('无线和数字区是什么意思').actions,[]);
});

test('跨段补充同等目标与指定先后次序，重复提及不重置原来的同级组', () => {
  const base=apply('五百以内必须无线');
  const expected=apply('想安静，也想便宜',base);
  for (const [first,second] of [['想安静','也想便宜'],['想便宜','还要安静'],['想安静','便宜也要']]) {
    assert.deepEqual(apply(second,apply(first,base)),expected,second);
  }
  assert.deepEqual(apply('想便宜',expected),expected);
  for (const text of ['先看安静，再看价格','先安静，价格其次','优先考虑安静，其次价格']) {
    assert.equal(ids(apply(text,expected)),'甲乙丙',text);
    assert.deepEqual(apply(text,base).preferences,['quiet','price'],text);
  }
  assert.equal(ids(apply('先看价格，再看安静',expected)),'丙甲乙');
  assert.equal(ids(apply('安静优先',expected)),'甲乙丙');
});

test('部分否定不能误改硬约束，明确删除偏好只影响排序', () => {
  const base=apply('500以内，必须无线，要数字区');
  for (const text of ['不需要取消预算','不要再撤掉无线要求','不用删除数字区','别把无线要求取消']) {
    assert.deepEqual(apply(text,base),base,text);
  }
  assert.equal(apply('不强求无线',base).wireless,null);
  const soft=apply('最好无线',base);
  const hard=apply('必须无线',soft);
  const removed=apply('取消无线偏好',hard);
  assert.deepEqual(removed.preferences,[]);
  assert.equal(removed.wireless,'must');
});

test('连续转写半句“改道四”保留上限，听完整个金额后再更新', () => {
  const prefix='五百元以内必须无限';
  const partial=text=>parse(text,initial(),{partial:true});
  const base=[{maxFen:50000},{wireless:'must'}];
  for (const fragment of ['改道四','改到四百','改到四百五','改到450','预算三','最高四十','再少二','三百到四']) {
    const r=partial(prefix+fragment);
    assert.deepEqual(r.actions,base,fragment);
    assert.ok(r.pending,fragment);
  }
  for (const text of ['改道四百五十元','改到450块','改道450以内','改到450，']) {
    assert.deepEqual(partial(prefix+text).actions,[...base,{maxFen:45000}],text);
  }
  assert.deepEqual(partial(prefix+'改道450取消无线').actions,[...base,{maxFen:45000},{wireless:null}]);
  assert.deepEqual(parse(prefix+'改道四百五').actions,[...base,{maxFen:45000}]);
  assert.deepEqual(parse('改到4').actions,[{maxFen:400}]);
  assert.deepEqual(parse('前方请改道').actions,[]);
});
