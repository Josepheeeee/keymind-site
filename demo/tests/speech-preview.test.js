// 假采音器和内存 HTTP 替身。不得申请真实麦克风或访问云端。
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const script = fs.readFileSync(require.resolve('../speech'), 'utf8');
const settle = () => new Promise(resolve => setImmediate(resolve));
const result = text => ({id:0, final:true, text, audioBytes:3200});
const response = (data, status=200) => ({ok:status===200, status, json:async()=>data});

async function run({mode='deepseek', continuous=true, enabled=true, intercept, onPreview}={}) {
  let port;
  const events=[], calls=[], tasks=new Map();
  const stream = {getTracks:()=>[{stop(){}}],getAudioTracks:()=>[{}]};
  class Audio {
    sampleRate = 16000;
    audioWorklet = {addModule:async()=>{}};
    async resume() {}
    async close() {}
    createMediaStreamSource(){return {connect(){}, disconnect(){}};}
  }
  class Worklet {
    port = port = {postMessage:()=>send(0,true)};
    connect(){}
    disconnect(){}
  }
  const window = {AudioContext: Audio, AudioWorkletNode:Worklet, addEventListener(){},removeEventListener(){}};
  let opened=0;
  const env = {window, AudioWorkletNode:Worklet, location:{hostname:'127.0.0.1'},
    navigator:{mediaDevices:{getUserMedia:async()=>stream}}, Blob, DOMException, AbortController, AbortSignal,
    setTimeout(fn,ms){ const id={}; tasks.set(id,{fn,ms}); return id; },clearTimeout(id){tasks.delete(id);},
    fetch:async (url,{headers={},body,signal})=>{
      const action=url.split('/').pop();
      if(action==='info')return response({mode});
      const id=action==='open'? ++opened : Number(headers['X-KeyMind-Session']);
      const seq=Number(headers['X-KeyMind-Sequence']);
      const frame=body.byteLength?new Int16Array(body)[0]:0;
      const call={action,id,seq,frame,signal};
      calls.push(call);
      const custom=intercept?.(call);
      if(custom)return custom;
      if(action==='open')return response({session:String(id)});
      const results=action==='finish'?[result(id===1?'主路定稿':'预览'+id)]:[];
      return response({results});
    }};
  vm.runInNewContext(script,env);
  const capture=await window.KeyMindSpeech.start({
    continuous,onLimit(){}, onClip:clip=>events.push(['clip',clip.text]),
    onPreview:enabled ? onPreview || (text=>events.push(['preview',text])) : undefined,
    onResult:row=>events.push(['final',row.text]),onError:text=>events.push(['error',text]),
  });
  function send(n,final=false) {
    port.onmessage({data:{pcm:new Int16Array(final?0:1600).fill(n).buffer,final}});
  }
  async function frames(n,value=700) {
    for(let i=0;i<n;i++)send(value?value+i:0);
    await settle();
  }
  function expire(){
    for(const [id,{fn}] of [...tasks]) {tasks.delete(id);fn();}
  }
  return {frames,events,calls,expire,capture,send};
}

test('长句只预览两次，前缀采音有序且会话独立，只有主路可提交定稿和录音', async()=>{
  const {frames,events,calls,capture}=await run();
  await frames(27);
  assert.ok(calls.every(c=>c.id===1));
  await frames(1,727);
  assert.deepEqual(events,[['preview','预览2']]);
  await frames(37,728);
  await frames(60,765);
  assert.deepEqual(events,[['preview','预览2'],['preview','预览3']]);
  for(const [id,expected] of [[1,125],[2,28],[3,65]]){
    const packets=calls.filter(c=>c.id===id&&c.frame);
    assert.deepEqual(packets.map(c=>c.seq),Array.from({length:expected},(_,i)=>i));
    assert.deepEqual(packets.map(c=>c.frame),Array.from({length:expected},(_,i)=>700+i));
  }
  await capture.finish();
  assert.deepEqual(events.slice(2),[['preview',''],['clip','主路定稿'],['final','主路定稿']]);
  assert.equal(calls.filter(c=>c.action==='open').length,3);
});

test('本机模式、不传回调、非连续或静音和短句都不开额外会话', async()=>{
  for(const options of [{mode:'local'},{continuous:false},{enabled:false},{}]){
    const {frames,calls,events,capture}=await run(options);
    if(Object.keys(options).length)await frames(70);
    else {await frames(70,0);await frames(18);await frames(30,0);await frames(22);}
    capture.cancel();
    assert.ok(calls.every(c=>c.id===1));
    assert.ok(!events.some(e=>e[1]));
  }
});

test('主路定稿与停顿优先，旧的预览回包不能复活，下一段从新音频开始', async()=>{
  let resolve;
  const old = new Promise(done=>{resolve=done;});
  const {frames,calls,events,capture}=await run({intercept:({action,id,seq})=>{
    if(id===2&&action==='finish')return old;
    if(id===1&&seq===34)return response({results:[result('第一句')]});
  }});
  await frames(28);
  await frames(7,0);
  assert.ok(calls.some(c=>c.id===2&&c.action==='cancel'));
  await frames(28,1000);
  resolve(response({results:[result('过期')]})); await settle();
  assert.deepEqual(events.filter(e=>e[1]),[['clip','第一句'],['final','第一句'],['preview','预览3']]);
  assert.equal(calls.find(c=>c.id===3&&c.seq===0).frame,1000);
  capture.cancel();
  assert.deepEqual(events.at(-1),['preview','']);
});

test('过期、手动停录或取消时立即清除草稿，主流程不等待迟到请求', async()=>{
  for (const action of ['expire','finish','cancel']){
    let resolve;
    const wait=new Promise(done=>{resolve=done;});
    const {frames,capture,events,expire}=await run({intercept:c=>c.id===3&&c.action==='finish'?wait:null});
    await frames(28);
    await frames(37);
    if(action==='expire')expire();
    else await capture[action]();
    resolve(response({results:[result('过期')]})); await settle();
    assert.deepEqual(events.filter(e=>e[0]==='preview'),[['preview','预览2'],['preview','']]);
    capture.cancel();
  }
});

test('预览识别故障不自动重发，回调异常不阻塞主路，正式结果不被替换', async()=>{
  for(const status of [410,429,502,0]){
    const {frames,calls,capture,events}=await run({
      onPreview:()=>{throw Error('回调异常');},
      intercept:c=>status&&c.id===2&&c.action==='finish'?response({},status):null
    });
    await frames(28);
    await frames(40);
    await capture.finish();
    if(status)assert.equal(calls.filter(c=>c.id!==1&&c.action==='finish').length,1);
    assert.deepEqual(events,[['clip','主路定稿'],['final','主路定稿']]);
  }
});

test('主路区分会话过期、响应失败、积压、忙碌、连接失败和超时，原始异常不外泄', async()=>{
  for(const [failure,expected] of [[410,'过期'],[502,'服务'],[429,'繁忙'],['TimeoutError','超时'],['TypeError','连接']]){
    const {frames,calls,events}=await run({intercept:c=>{
      if(c.action!=='audio')return;
      if(typeof failure==='number')return response({},failure);
      return Promise.reject(new DOMException('原始异常',failure));
    }});
    await frames(4);
    assert.equal(calls.filter(c=>c.action==='audio').length,1);
    assert.equal(events.at(-1)[0],'error');
    const message=events.at(-1)[1];
    assert.ok(message.includes('语音识别未完成')&&message.includes(expected)&&!message.includes('原始异常'),message);
  }
  const {frames,events}=await run();
  await frames(181);
  assert.match(events.at(-1)[1],/语音识别未完成.*积压/);
});

test('稀疏噪声不补发错过时间窗的长前缀，前缀超时不重传',async()=>{
  const noisy=await run();
  for(let i=0;i<20;i++){noisy.send(800);for(let j=0;j<4;j++)noisy.send(0);}
  await settle();
  assert.ok(noisy.calls.every(c=>c.id===1));
  noisy.capture.cancel();
  const slow=await run({intercept:c=>c.id===2&&c.action==='finish'?new Promise(()=>{}):null});
  await slow.frames(28);
  slow.expire();
  await slow.frames(40);
  assert.equal(slow.calls.filter(c=>c.action==='open').length,2);
  assert.ok(slow.calls.some(c=>c.id===2&&c.action==='cancel'));
  slow.capture.cancel();
});

test('主路先于预览定稿，包括强制切段时立即清空且不重复计费',async()=>{
  const {frames,events,capture}=await run({intercept:c=>c.id===1&&c.seq===29?
    response({results:[result('强制切段')]}):null});
  await frames(28);
  await frames(2);
  assert.deepEqual(events,[['preview','预览2'],['preview',''],['clip','强制切段'],['final','强制切段']]);
  capture.cancel();
});
