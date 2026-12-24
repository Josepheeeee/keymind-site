'use strict';
const test = require('node:test');
const assert = require('node:assert/strict');
const vm = require('node:vm');
const {readFileSync} = require('node:fs');
const sound = require('../key-sound.js');
const catalog = require('../directory.js');
const script = readFileSync(require.resolve('../key-sound.js'), 'utf8');
const product = switchName => ({id: '试听-1', name: '测试键盘', switchName});

function rms(samples) {
  let power = 0;
  for (const sample of samples) power += sample * sample;
  return Math.sqrt(power / samples.length);
}

test('目录中八种已知轴体均可合成，未知轴体不冒充线性轴', async () => {
  const names = new Set(catalog.map(p => p.switchName));
  assert.equal(names.size, 9);
  for (const name of names) {
    const p = product(name);
    if (name === '轴体未知') continue;
    assert.ok(sound.supported(p));
    const samples = sound.synthesize(p);
    assert.ok(samples instanceof Float32Array);
    assert.equal(samples.length, 44100 * 3.2);
    assert.ok(samples.every(x => Number.isFinite(x) && Math.abs(x) < .85));
    assert.ok(rms(samples) > .01 && rms(samples) < .12);
    assert.equal(rms(samples.subarray(0, 1000)), 0);
    assert.ok(rms(samples.subarray(-1000)) < .00001);
    // 检查整段连打，也检查停顿。避免误用恒定噪声或单次击键。
    for (let i = 0; i < 3; i++) assert.ok(rms(samples.subarray(i * 44100, (i + 1) * 44100)) > .01);
    assert.ok(rms(samples.subarray(37000, 38500)) < .005);
  }
  for (const p of [null, {}, product('轴体未知'), product('其他轴')]) {
    assert.equal(sound.supported(p), false);
    assert.throws(() => sound.synthesize(p), /暂无合成/);
    await assert.rejects(sound.play(p), /暂无合成/);
  }
  assert.equal(sound.activeId, null);
});

test('同版可复现，按采样率变更长度，拒绝无效采样率', () => {
  const p = product('段落轴');
  for (const rate of [16000, 48000]) {
    const a = sound.synthesize(p, rate);
    assert.equal(a.length, Math.round(3.2 * rate));
    assert.deepEqual(a, sound.synthesize(p, rate));
    const b = sound.synthesize({...p, id: '试听-2'}, rate);
    assert.ok(a.some((v, i) => v !== b[i]));
  }
  for (const rate of [0, -1, 44100.1, NaN, Infinity, 1000000]) {
    assert.throws(() => sound.synthesize(p, rate), /采样率/);
  }
});

test('各档共用底噪基准，静音、轻压力、段落时机和点击层具有可区分的合成特征', () => {
  const synth = name => sound.synthesize(product(name), 24000);
  const linear = synth('线性轴');
  assert.ok(rms(synth('静音线性轴')) < .65 * rms(linear));
  assert.ok(rms(synth('轻压力线性轴')) < rms(linear));
  assert.ok(rms(synth('点击轴')) > rms(linear));
  const firstDifference = a => a.findIndex((sample, i) => sample !== linear[i]);
  const normal = firstDifference(synth('段落轴'));
  const early = firstDifference(synth('提前段落轴'));
  assert.ok(early > 0 && Math.abs(normal - early - 9 * 24) <= 1);
});

// 不需要扬声器或音频设备。记录 Web Audio 节点与生命周期，手动模拟浏览器的结束通知。
function browser(resume) {
  const sources = [];
  let contexts = 0;
  class AudioContext {
    constructor() {
      contexts++;
      this.sampleRate = 16000;
      this.state = resume ? 'suspended' : 'running';
      this.currentTime = 1;
      this.resume = resume;
      this.destination = {};
    }
    createBuffer(channels, size, rate) {
      assert.equal(channels, 1);
      assert.equal(rate, this.sampleRate);
      const data = new Float32Array(size);
      return {getChannelData: () => data};
    }
    createBufferSource() {
      const source = {
        connect() {}, disconnect() { this.disconnected = true; },
        start() { this.started = true; }, stop(time) { this.stopAt = time; }
      };
      sources.push(source);
      return source;
    }
    createGain() {
      return {connect() {}, disconnect() {}, gain: {setValueAtTime() {}, linearRampToValueAtTime() {}}};
    }
  }
  const window = {AudioContext};
  vm.runInNewContext(script, {window, DOMException});
  return {api: window.KeyMindSound, sources, contexts: () => contexts};
}

test('显式播放才创建上下文，切换只保留一段，旧结束事件不会清掉新状态', async () => {
  const {api, sources, contexts} = browser();
  const changes = [];
  const off = api.onChange((...args) => {
    assert.equal(args.length, 0);
    changes.push(api.activeId);
  });
  assert.equal(contexts(), 0);
  assert.equal(api.activeId, null);
  await api.play(product('线性轴'));
  assert.ok(sources[0].started);
  assert.ok(rms(sources[0].buffer.getChannelData(0)) > 0);
  await api.play({...product('段落轴'), id: '试听-2'});
  assert.equal(contexts(), 1);
  assert.ok(sources[0].stopAt <= 1.01);
  sources[0].onended();
  assert.ok(sources[0].disconnected);
  assert.equal(api.activeId, '试听-2');
  sources[1].onended();
  assert.equal(api.activeId, null);
  off();
  await api.play(product('线性轴'));
  api.stop();
  api.stop();
  assert.equal(api.activeId, null);
  assert.deepEqual(changes, ['试听-1', null, '试听-2', null]);
});

test('恢复上下文期间停止不补播，浏览器拒绝播放时不产生虚假播放状态', async () => {
  let resume;
  const pending = browser(() => new Promise(resolve => { resume = resolve; }));
  const playing = pending.api.play(product('点击轴'));
  pending.api.stop();
  resume();
  await assert.rejects(playing, {name: 'AbortError'});
  assert.equal(pending.sources.length, 0);
  assert.equal(pending.api.activeId, null);
  const blocked = browser(() => Promise.reject(new Error('浏览器已拦截')));
  await assert.rejects(blocked.api.play(product('点击轴')), /已拦截/);
  assert.equal(blocked.sources.length, 0);
  assert.equal(blocked.api.activeId, null);
});
