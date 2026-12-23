const test = require('node:test');
const assert = require('node:assert/strict');
const {hints, report} = require('../voice-journal.js');

test('诊断区分转写同音、强制切段边界、理解失败和正常追问，只给出核对线索', () => {
  const clip = {text:'要无限的', durationMs:15000};
  assert.deepEqual(hints(clip,{failed:true,question:'请确认'},{}).sort(), ['asr','intent','split']);
  for(const text of ['预算无限','无限制','无线','无限预算','无限量']){
    assert.deepEqual(hints({text,durationMs:14000},{question:'确认一下？'},{}), []);
  }
  assert.deepEqual(hints({text:'低比是什么'}, {command:'lookup'},{}), ['asr']);
});

test('相同数量不代表筛选没有变化。查询、换用途及主动重复操作不自动判错', () => {
  const clip = {text:'重复请求', durationMs:1200};
  const change = {actions:[{maxFen:50000}]};
  const info = {beforeCount:310, afterCount:310};
  assert.deepEqual(hints(clip, change, {...info,conditionsChanged:true}), []);
  assert.deepEqual(hints(clip, change, {...info,conditionsChanged:false}), ['unchanged']);
  assert.deepEqual(hints(clip, {command:'add'}, {operationApplied:false}), ['blocked']);
  assert.deepEqual(hints(clip, {command:'select'}, {operationApplied:true}), []);
  for(const command of ['value','lookup','explain','recall','finish']) {
    assert.deepEqual(hints(clip,{command},{operationApplied:false,conditionsChanged:false}), []);
  }
});

test('汇总报告将人工结论和自动提示分开。不导出任何音频、自由文本、时间或标识', () => {
  const secret = '私密标识';
  const example = {text:secret,words:secret,expected:secret,summary:secret,conversationId:secret,blob:secret,
    at:123456789,stage:secret,outcome:'pending',hints:['asr',secret]};
  const rows = [example, {...example,outcome:'action'}, {...example,outcome:'action',hints:['intent']}];
  const summary = report(rows);
  assert.ok(summary.includes('操作有误 | 2'));
  assert.ok(summary.includes('疑似同音转写 | 2'));
  assert.ok(summary.includes('人工核对中最多的是“操作有误”'));
  assert.ok(!summary.includes(secret) && !summary.includes('123456789'));
  assert.ok(report([example]).includes('自动提示中最多的是“疑似同音转写”'));
  assert.ok(report([{outcome:'correct',hints:[]}]).includes('还没有'));
});
