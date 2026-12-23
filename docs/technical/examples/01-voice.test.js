const test = require('node:test');
const assert = require('node:assert/strict');
const { VoiceDraft, readCommand, matches, products } = require('../../drafts/voice-preview.js');
const ids = (draft, list = products) => matches(draft.current, list).map(p => p.id).join('');
const say = (d, text) => d.change(readCommand(text));

test('原四款与新增的仅有线对照分开验证，撤掉中间条件保留后来修改的预算', () => {
  const d = new VoiceDraft();
  d.start();
  say(d, '500 元以内');
  assert.equal(ids(d, products.slice(0, 4)), '甲乙丙');
  assert.equal(ids(d), '甲乙丙戊');
  say(d, '必须无线');
  assert.equal(ids(d), '甲乙丙');
  say(d, '改到 450 元以内');
  assert.equal(ids(d), '丙');
  say(d, '取消无线');
  assert.equal(ids(d), '丙戊');
  assert.equal(d.current.price, 450);
  assert.equal(d.commits, 0);
  d.undo();
  assert.equal(ids(d), '丙');
  d.cancel();
  assert.equal(ids(d), '甲乙丙丁戊');
  assert.equal(d.commits, 0);
});

test('跨轮删除既有预算，保留无线，整轮取消恢复起点，结束只提交一次', () => {
  const d = new VoiceDraft();
  const first = d.start();
  say(d, '450元以内，必须无线');
  assert.equal(d.finish(first), true);
  assert.equal(d.finish(first), false);
  const next = d.start();
  say(d, '预算不限');
  assert.equal(ids(d), '甲乙丙丁');
  assert.equal(d.finish(first), false);
  d.cancel();
  assert.equal(d.finish(next), false);
  assert.equal(ids(d), '丙');
  assert.equal(d.commits, 1);
  d.start();
  say(d, '无线不是必须');
  d.finish(d.turn);
  assert.equal(ids(d), '丙戊');
  assert.equal(d.commits, 2);
});

test('同一片段修订替换旧动作，手动接管后重放原片段不能复活旧条件', () => {
  const d = new VoiceDraft();
  const t = d.start();
  const speech = (slot, revision, text) => d.fragment(t, slot, revision, readCommand(text));
  speech(1, 1, '500元以内');
  speech(1, 2, '450元以内');
  d.undo();
  assert.equal(d.current.price, null);
  speech(2, 1, '500元以内');
  d.change({price:470});
  speech(3, 1, '必须无线');
  assert.equal(ids(d), '甲丙');
  d.change({wireless:null});
  const rev = d.revision;
  speech(2, 2, '500元以内');
  speech(3, 2, '必须无线');
  speech(3, 1, '必须无线');
  assert.equal(d.revision, rev);
  assert.equal(ids(d), '甲丙戊');
  speech(4, 1, '450元以内');
  assert.equal(ids(d), '丙戊');
  speech(5, 1, '必须无线');
  assert.equal(ids(d), '丙');
  d.cancel();
  d.start();
  speech(6, 1, '必须无线');
  assert.equal(ids(d), '甲乙丙丁戊');
});

test('撤销和重复指令不多查，空录音、含糊与否定词不会静默更改或提交', () => {
  const d = new VoiceDraft();
  d.start();
  for (const phrase of ['五百…','500 元左右','取消那个','不要无线','-450元以内','必须无线，取消那个']) {
    assert.equal(readCommand(phrase), null);
  }
  assert.equal(d.finish(d.turn), false);
  assert.equal(d.commits, 0);
  d.start();
  say(d, '必须无线');
  const r = d.revision;
  say(d, '必须无线');
  assert.equal(d.revision, r);
  d.undo();
  assert.equal(ids(d), '甲乙丙丁戊');
  d.undo();
  assert.equal(ids(d), '甲乙丙丁戊');
});

test('无线优先只排序，零结果可通过单项删除恢复，闲置时手动修改不发消息', () => {
  const d = new VoiceDraft();
  d.change({price:298});
  assert.equal(ids(d), '');
  d.change({price:null});
  d.start();
  say(d, '必须无线');
  say(d, '最好无线');
  assert.equal(d.current.wireless, 'prefer');
  assert.equal(ids(d, [...products].reverse()), '丁丙乙甲戊');
  d.cancel();
  assert.equal(ids(d), '甲乙丙丁戊');
  assert.equal(d.commits, 0);
});
