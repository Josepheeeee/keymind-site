// 使用内存中的虚拟采音器和转写结果，禁止访问设备或真实网络。
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const script = fs.readFileSync(require.resolve('../speech'), 'utf8');
const idle = () => new Promise(resolve => setImmediate(resolve));

async function simulate({ response, mode = 'deepseek', onClip, continuous = false }) {
  let port, finalBlock, opened = 0;
  const events = [];
  const track = { stop() {} };
  class Audio {
    sampleRate = 16000;
    audioWorklet = { addModule: async () => {} };
    async resume() {}
    async close() {}
    createMediaStreamSource() { return {connect(){}, disconnect(){}}; }
  }
  class Worklet {
    port = port = { postMessage: () => send(finalBlock, true) };
    connect() {}
    disconnect() {}
  }
  const window = {AudioContext: Audio, AudioWorkletNode: Worklet, addEventListener(){}, removeEventListener(){}};
  const env = { window, AudioWorkletNode: Worklet, location: {hostname:'127.0.0.1'},
    navigator: {mediaDevices: {getUserMedia: async () => ({ getTracks: () => [track], getAudioTracks: () => [track] })}},
    AbortController, AbortSignal, DOMException, Blob, setTimeout, clearTimeout,
    fetch: async (url, options) => {
      const action = url.split('/').pop();
      const data = action === 'info' ? {mode} : action === 'open' ? {session:String(++opened)}
        : {results:response(action, Number(options.headers['X-KeyMind-Sequence']), opened)};
      return {ok:true, json:async () => data};
    }};
  vm.runInNewContext(script, env);
  const capture = await window.KeyMindSpeech.start({
    continuous, onLimit(){}, onClip: onClip || (c => { events.push(['clip', c]); }),
    onResult: s => events.push(['text', s]), onError: e => events.push(['error', e]),
  });
  function send(samples, final = false) {
    port.onmessage({data:{pcm: new Int16Array(samples).buffer, final}});
  }
  return {send, events, cancel:capture.cancel, finish: samples => {finalBlock=samples; return capture.finish();}};
}
const segment = (id, audioBytes) => ({id, text:'模拟语音', final:true, audioBytes});

async function verify(clip, id, samples) {
  assert.equal(clip.id, id);
  assert.equal(clip.text, '模拟语音');
  assert.equal(clip.blob.type, 'audio/wav');
  assert.equal(clip.durationMs, samples.length / 16);
  const bytes = Buffer.from(await clip.blob.arrayBuffer());
  assert.equal(bytes.subarray(0,4).toString(), 'RIFF');
  assert.equal(bytes.subarray(8,16).toString(), 'WAVEfmt ');
  assert.equal(bytes.readUInt32LE(4), bytes.length-8);
  assert.equal(bytes.readUInt16LE(22), 1);
  assert.equal(bytes.readUInt32LE(24), 16000);
  assert.equal(bytes.readUInt16LE(34), 16);
  assert.equal(bytes.subarray(36,40).toString(), 'data');
  assert.equal(bytes.readUInt32LE(40), 2*samples.length);
  assert.deepEqual(bytes.subarray(44), Buffer.from(new Int16Array(samples).buffer));
}

test('按服务端实际送识别的音频长度截取起音、停顿和尾句，无超前采音串入', async () => {
  const page = await simulate({response: (_, n) => n === 2 ? [segment(0,8)] : n === 4 ? [segment(1,6)] : []});
  page.send([1,2,3]); page.send([4,5,6]); page.send([7,8]); page.send([-1,-2]);
  await page.finish([-3]);
  assert.deepEqual(page.events.map(e => e[0]), ['clip','text','clip','text']);
  await verify(page.events[0][1], 0, [5,6,7,8]);
  await verify(page.events[2][1], 1, [-1,-2,-3]);
});

test('满 800 块轮换识别会话时先取前一段尾音，新会话沿用全局编号且不复用旧音频', async () => {
  const page = await simulate({continuous:true, response: (action,n,session) => {
    if (session === 1 && action === 'finish') return [segment(0, 4)];
    if (session === 2 && action === 'finish') return [segment(0, 6)];
    return [];
  }});
  for (let i=0;i<800;i++) {
    page.send(new Int16Array(1600).fill(i));
    if (i%100===99) await idle();
  }
  page.send([800,801]);
  await page.finish([802]);
  assert.deepEqual(page.events.map(e => e[1].id), [0,0,1,1]);
  await verify(page.events[0][1], 0, [799,799]);
  await verify(page.events[2][1], 1, [800,801,802]);
});

test('非法长度、重复分段、本机模式、未结束与取消都不生成额外录音', async () => {
  for (const mode of ['deepseek','local']) {
    const page = await simulate({mode, response: (_,n) => [[segment(0,3)], [segment(1,28)],
      [{...segment(2,2),final:false}], [segment(2,2)], [segment(2,2)], []][n]});
    for(let i=0;i<5;i++) page.send([i]);
    await page.finish([]);
    const clips = page.events.filter(e=>e[0]==='clip');
    assert.equal(clips.length,mode==='deepseek'?1:0);
    if(clips.length) await verify(clips[0][1],2,[3]);
  }
  const page = await simulate({response:()=>[segment(0,2)]});
  page.send([1]); page.cancel(); await idle();
  assert.deepEqual(page.events, []);
});

test('本机回调异常或无响应不阻塞识别结果与结束录音', async () => {
  for(const onClip of [() => {throw Error();}, async () => {throw Error();}, () => new Promise(()=>{})]) {
    const page = await simulate({response:()=>[segment(0,2)], onClip});
    await page.finish([1]);
    assert.deepEqual(page.events.map(e=>e[0]), ['text']);
  }
});

test('15 秒强制切分仍保留开头，先前静音块滚动丢弃', async () => {
  const page = await simulate({response: (_,n) => n === 154 ? [segment(0,480000)] : []});
  const expected = new Int16Array(1600*150);
  for(let i=0;i<155;i++){
    page.send(new Int16Array(1600).fill(i));
    if(i>=5) expected.fill(i,(i-5)*1600,(i-4)*1600);
  }
  await page.finish([]);
  await verify(page.events[0][1],0,expected);
});
