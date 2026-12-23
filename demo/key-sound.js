// 只做轴体听感示意。参数是合成器的调音值，不是商品实录或声级测量。
(function (root) {
  'use strict';

  const profiles = new Map([
    ['线性轴', {}],
    ['轻压力线性轴', {light: true}],
    ['静音线性轴', {quiet: true}],
    ['轻压力静音线性轴', {light: true, quiet: true}],
    ['段落轴', {bump: 10}],
    ['提前段落轴', {bump: 19}],
    ['静音段落轴', {bump: 10, quiet: true}],
    ['点击轴', {bump: 14, click: true}]
  ]);
  const supported = product => profiles.has(product?.switchName);

  // 同一段节奏方便切换比较。每次击底的毫秒位置、相对力度、键宽。
  const pattern = [
    [64, 1], [224, .78], [328, .91], [421, .76], [552, .90], [681, 1.03, 6],
    [914, .89], [1020, .75], [1145, 1], [1235, .80], [1401, .92, 2],
    [1660, .89], [1772, .78], [1870, .85], [1986, .93], [2142, 1, 6],
    [2312, .94], [2396, .74], [2502, .85], [2644, .92], [2880, 1.1, 2]
  ];

  function synthesize(product, rate = 44100) {
    if (!supported(product)) throw new RangeError('此轴体暂无合成示意');
    if (!Number.isInteger(rate) || rate < 8000 || rate > 192000) throw new RangeError('采样率超出范围');
    const {light, quiet, bump, click} = profiles.get(product.switchName);
    const ms = rate / 1000;
    const out = new Float32Array(Math.round(3200 * ms));
    // 固定版本的力度、键位与材质变化可重复，不需要记录用户或生成文件。
    let seed = 17;
    for (const c of String(product.id ?? product.name ?? '')) seed = (Math.imul(seed, 31) + c.charCodeAt(0)) | 0;
    function random() {
      seed = (Math.imul(seed, 1664525) + 1013904223) | 0;
      return (seed >>> 0) / 4294967296;
    }
    const bodyPitch = .91 + .18 * random();
    const capPitch = .90 + .20 * random();
    const boardSeed = seed;

    // 由接触瞬态及短促的随机碰撞激发阻尼振子。振幅衰减至 1/e 的时间以毫秒计。
    function ring(time, hz, decay, volume) {
      if (hz >= rate * .44) return;
      const angle = 2 * Math.PI * hz / rate;
      const r = Math.exp(-1 / (ms * decay));
      const a = 2 * r * Math.cos(angle), b = r * r;
      const start = Math.round(time * ms);
      const end = Math.min(out.length, start + Math.ceil(ms * decay * 7));
      const taps = Math.round(1.3 * ms), noise = 3 / Math.sqrt(taps);
      const impact = volume * Math.sin(angle);
      let y = impact, prev = 0;
      for (let i = start; i < end; i++) {
        out[i] += y;
        const t = i - start;
        const drive = t < taps ? impact * noise * (random() * 2 - 1) * (1 - t / taps) : 0;
        const next = a * y - b * prev + drive;
        prev = y;
        y = next;
      }
    }

    // 两级低通之差得到带限摩擦声，起音慢时接近轴心滑动，起音快时接近塑料碰撞。
    function burst(time, hz, decay, volume, rise = .12) {
      const start = Math.round(time * ms);
      const end = Math.min(out.length, start + Math.ceil(ms * decay * 6));
      const low = 1 - Math.exp(-2 * Math.PI * hz / rate);
      const high = 1 - Math.exp(-2 * Math.PI * hz / (rate * 5));
      const fade = Math.exp(-1 / (ms * decay)), attack = Math.exp(-1 / (ms * rise));
      let fast = 0, slow = 0, filtered = 0, envelope = volume * Math.sqrt(rate / 44100), onset = 1;
      for (let i = start; i < end; i++) {
        const n = random() * 2 - 1;
        fast += low * (n - fast);
        slow += high * (n - slow);
        filtered += low * (fast - slow - filtered);
        out[i] += filtered * envelope * (1 - onset);
        envelope *= fade;
        onset *= attack;
      }
    }

    for (const [at, force, width = 1] of pattern) {
      // 各次击键独立播种，切换采样率、增减段落音都不改变后续击键时间。
      seed = boardSeed ^ Math.imul(at, 7919);
      const down = at + random() * 10 - 5;
      const up = down + 51 + 36 * random() + (width > 1 ? 14 : 0);
      const pitch = capPitch * (.94 + random() * .12) * (width === 6 ? .70 : width === 2 ? .86 : 1);
      const strength = force * (light ? .8 : 1) * (.92 + .16 * random());
      const base = strength * (quiet ? .56 : 1);
      const edge = strength * (quiet ? .18 : 1);

      burst(down - 26, 3200, 13, .126 * strength, 5);
      const contactSeed = seed;
      if (bump) {
        const hit = down - bump;
        burst(hit, click ? 9600 : 4600, 2.9, (click ? .84 : .34) * base);
        ring(hit, 2190 * pitch, 4.4, .14 * base);
        if (click) {
          ring(hit, 4580 * pitch, 4.8, .29 * edge);
          burst(hit + 1.8, 8300, 1.6, .49 * edge);
          ring(up - 8, 3910 * pitch, 3.7, .18 * edge);
          burst(up - 8, 7800, 2.5, .45 * edge);
        }
      }

      // 击底激励外壳、定位板及键帽。长键的键帽更低沉，两端的稳定器会先后接触。
      seed = contactSeed;
      ring(down, 192 * bodyPitch, 14, .061 * base);
      ring(down, 362 * bodyPitch, 11, .087 * base);
      ring(down, 573 * bodyPitch, 8, .087 * base);
      ring(down, 936 * pitch, 6, .085 * base);
      ring(down, 1570 * pitch, 4.6, .092 * edge);
      ring(down, 2740 * pitch, 3.8, .088 * edge);
      ring(down, 4220 * pitch, 3.4, .064 * edge);
      burst(down, quiet ? 2000 : 7200, 4, .88 * edge);
      burst(down + .7, 2470, 8, .55 * base);
      burst(down + 1, 1140, 15, .85 * base, .9);
      burst(down + 2, 530, 22, .61 * base, 1.6);
      if (width > 1) {
        ring(down + .5, 695 * pitch, 12, .09 * base);
        burst(down - 2.3, 5300, 3, .33 * edge);
        burst(down + 4.7, 4400, 3.6, .25 * edge);
        burst(up + 2, 6300, 3, .23 * edge);
      }

      // 松手后轴心回弹撞到上盖，音色较薄，尾部留少量弹簧余振。
      burst(up - 14, 3900, 9, .1 * strength, 3);
      burst(up, quiet ? 2500 : 6800, 3.8, .58 * edge);
      burst(up + 1, 2130, 9, .54 * base);
      burst(up + 1.6, 880, 15, .42 * base, 1);
      ring(up, 508 * bodyPitch, 9, .043 * base);
      ring(up, 1270 * pitch, 5.4, .058 * base);
      ring(up, 2330 * pitch, 4.7, .078 * edge);
      ring(up, 3620 * pitch, 4, .067 * edge);
      ring(up, 3170 * capPitch, 21, .009 * edge);
    }

    // 稀疏近场反射。倒序避免把反射重新送回延迟线；统一软限幅保留各轴体的相对动态。
    const taps = [5.3, 11.7, 23.1, 37.6].map(t => Math.round(t * ms));
    for (let i = out.length - 1; i >= 0; i--) {
      let x = out[i];
      if (i >= taps[3]) x += .14 * out[i - taps[0]] - .11 * out[i - taps[1]]
        + .077 * out[i - taps[2]] + .048 * out[i - taps[3]];
      out[i] = x;
    }
    const dc = 1 - Math.exp(-2 * Math.PI * 38 / rate);
    let baseline = 0;
    for (let i = 0; i < out.length; i++) {
      baseline += dc * (out[i] - baseline);
      out[i] = .84 * Math.tanh(1.23 * (out[i] - baseline));
    }
    return out;
  }

  let context, current = null, generation = 0;
  const listeners = new Set();
  function onChange(fn) {
    listeners.add(fn);
    return () => listeners.delete(fn);
  }
  function notify() { listeners.forEach(fn => fn()); }

  function stop() {
    generation++;
    if (!current) return;
    const {source, gain} = current;
    current = null;
    const now = context.currentTime;
    gain.gain.setValueAtTime(1, now);
    gain.gain.linearRampToValueAtTime(0, now + .005);
    source.stop(now + .005);
    notify();
  }

  async function play(product) {
    if (!supported(product)) throw new RangeError('此轴体暂无合成示意');
    const Audio = root.AudioContext || root.webkitAudioContext;
    if (!Audio) throw new Error('浏览器不支持本地声音合成');
    stop();
    const token = generation;
    if (!context || context.state === 'closed') context = new Audio();
    if (context.state !== 'running') await context.resume();
    if (token !== generation) throw new DOMException('试听已取消', 'AbortError');
    const samples = synthesize(product, context.sampleRate);
    const buffer = context.createBuffer(1, samples.length, context.sampleRate);
    buffer.getChannelData(0).set(samples);
    const source = context.createBufferSource();
    const gain = context.createGain();
    source.buffer = buffer;
    source.connect(gain);
    gain.connect(context.destination);
    source.onended = () => {
      source.disconnect();
      gain.disconnect();
      if (current?.source !== source) return;
      current = null;
      notify();
    };
    source.start();
    current = {id: product.id, source, gain};
    notify();
  }

  const api = Object.freeze({supported, synthesize, play, stop, onChange, get activeId() { return current?.id ?? null; }});
  if (typeof module === 'object' && module.exports) module.exports = api;
  if (typeof window === 'object') window.KeyMindSound = api;
})(typeof window === 'object' ? window : globalThis);
