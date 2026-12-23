'use strict';
const test = require('node:test');
const assert = require('node:assert/strict');
const vm = require('node:vm');
const { readFileSync } = require('node:fs');
const { cards, search, answer } = require('../knowledge.js');

test('知识卡覆盖三个品类，编号唯一，有可读的依据说明', () => {
  assert.ok(cards.length >= 12 && cards.length <= 18);
  assert.equal(new Set(cards.map(c => c.id)).size, cards.length);
  assert.deepEqual(new Set(cards.map(c => c.category)), new Set(['键盘', '键帽', '轴体']));
  for (const card of cards) {
    for (const k of ['id', 'title', 'summary', 'body', 'source']) assert.ok(card[k].trim(), card.id);
    assert.ok(card.keywords.length > 0);
    assert.equal(search(card.title)[0], card);
    assert.equal(answer(card.title), card);
  }
});

test('空查询返回全部，按分类、同义词、全角英文和短问句排序', () => {
  assert.deepEqual(search('  '), cards);
  assert.notEqual(search(''), cards);
  for (const group of ['键盘', '键帽', '轴体']) {
    assert.deepEqual(search(group), cards.filter(c => c.category === group));
  }
  for (const [input, id] of [
    ['数字小键盘', 'numpad'], ['蓝牙', 'wireless'], ['dB(A)', 'level'], ['ＰＢＴ', 'material'],
    ['键帽字符工艺', 'legends'], ['触发压力', 'force'], ['轴体每包多少钱', 'packs'],
    ['线性和段落', 'feel'], ['试听音量', 'playback'], ['官方参考价', 'budget']
  ]) assert.equal(search(input)[0]?.id, id, input);
  assert.deepEqual(search('未收录的火星术语'), []);
  assert.deepEqual(search('['), []);
});

test('单独术语与真正的解释问题只返回命中卡片', () => {
  for (const [q, id] of [
    ['无线是什么意思？', 'wireless'], ['什么是无线', 'wireless'], ['请问，P B T 是什么？', 'material'],
    ['PBT 和 ABS 有什么区别', 'material'], ['请解释一下触底压力', 'force'],
    ['触发力和触底力有何区别？', 'force'], ['触发力等于触底力吗', 'force'],
    ['压力曲线', 'curve'], ['什么是键帽高度', 'profile'], ['总行程和触发行程有什么区别', 'travel'],
    ['为什么调大试听音量，实测分贝没变？', 'playback'], ['预算怎么算', 'budget'],
    ['轴体整包怎么算？', 'packs'], ['dBA是什么', 'level'],
    ['无线键盘是什么意思', 'wireless'], ['PBT和ABS键帽的区别', 'material'],
    ['为什么听起来轻的键盘，实测分贝反而更高？', 'playback'],
    ['静音轴一定更安静吗', 'silent'], ['预算包含运费吗？', 'budget'],
    ['触发压力和触底压力的区别是什么', 'force'], ['触发力和触底力是一样的吗？', 'force']
  ]) assert.equal(answer(q)?.id, id, q);
});

test('不接管筛选、修改、混合意图、型号、指代、未知问题和实物核对', () => {
  for (const input of [
    '', null, '想买一把键盘', '键盘', '无线键盘', '必须无线', '无线优先', '最好无线', '无线不是必须',
    '不要数字区', '再便宜一点', '想要安静便宜都要', '500 元以内，必须无线', '改到四百五',
    '取消无线要求', '删掉预算', '撤销上一步', '取消本轮', '就左边这款', '给我推荐 PBT 键帽',
    '预算不变，顺便问一下无线是什么意思', 'PBT 是什么？我要无线', '这套键帽是PBT吗',
    '甲和丙哪一把声音更小', '琥珀 68 是无线吗', 'K01 触发力是多少', '87 颗为什么要买 3 包',
    '为什么这款只有 37 分贝', '键帽和轴体哪个无线', '请解释一下火星轴', '无线还是有线'
  ]) assert.equal(answer(input), null, String(input));
});

test('声级、静音和整包计价的解释包含限制与可复算示例', () => {
  assert.match(answer('静音轴').body, /整机/);
  assert.match(answer('实测声级').body, /距离/);
  assert.match(answer('整包计价').body, /87.*35.*3.*210.*18/);
  assert.match(answer('预算').body, /运费/);
});

test('静态浏览器入口与 Node 同一数据，查询不需要页面、网络或持久化', () => {
  const env = { window: {} };
  vm.runInNewContext(readFileSync(require.resolve('../knowledge.js'), 'utf8'), env);
  const api = env.window.KeyMindKnowledge;
  assert.equal(JSON.stringify(api.cards), JSON.stringify(cards));
  assert.equal(api.answer('PBT是什么')?.id, 'material');
  assert.equal(api.search('触发力')[0]?.id, 'force');
});
