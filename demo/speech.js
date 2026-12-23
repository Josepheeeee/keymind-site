// 同一个静态文件在 AudioWorklet 中只注册采音器，在页面中只挂载接口。
if (typeof registerProcessor === 'function') {
  class KeyMindPCM extends AudioWorkletProcessor {
    constructor() {
      super();
      this.block = new Int16Array(1600);
      this.used = 0;
      this.done = false;
      this.port.onmessage = ({ data }) => {
        if (data !== 'finish' || this.done) return;
        this.done = true;
        this.send(true);
      };
    }
    send(final) {
      const pcm = this.block.slice(0, this.used).buffer;
      this.port.postMessage({ pcm, final }, [pcm]);
      this.used = 0;
    }
    process(inputs) {
      if (this.done) return false;
      const samples = inputs[0]?.[0];
      if (samples) {
        for (const x of samples) {
          this.block[this.used++] = Math.round(Math.max(-1, Math.min(1, x)) * 32767);
          if (this.used === this.block.length) this.send(false);
        }
      }
      return true;
    }
  }
  registerProcessor('keymind-pcm', KeyMindPCM);
} else {
  (() => {
    'use strict';
    const Recognition = window.SpeechRecognition || window.webkitSpeechRecognition;
    const Audio = window.AudioContext || window.webkitAudioContext;
    const service = '/api/speech/';
    const unavailable = { mode: 'unavailable', label: '语音暂不可用，可改用打字' };
    const browser = { mode: 'browser', label: '浏览器识别 · 音频可能发送至浏览器服务' };
    const abortError = () => new DOMException('已取消语音输入', 'AbortError');
    const failed = '语音识别未完成，请核对文字或改用打字。';
    let selection;

    async function info() {
      // 静态文件没有本机服务。浏览器识别可能联网，必须在点击前告知。
      if (location.protocol === 'file:' || !['localhost', '127.0.0.1'].includes(location.hostname)) {
        return (selection = Recognition ? browser : unavailable);
      }
      try {
        const res = await fetch(service + 'info', { cache: 'no-store', signal: AbortSignal.timeout(3000) });
        if (res.status === 404) return (selection = Recognition ? browser : unavailable);
        if (!res.ok) throw new Error();
        const data = await res.json();
        if (data.mode === 'browser') return (selection = Recognition ? browser : unavailable);
        const assistant=data.assistant==='deepseek-flash' && data.mode==='deepseek';
        const label=assistant?'DeepSeek Flash · 文字、条件与分段语音发送至云端':data.label;
        if (!['local', 'deepseek'].includes(data.mode) || !navigator.mediaDevices?.getUserMedia ||
            !Audio || !window.AudioWorkletNode) {
          return (selection = assistant ? {...unavailable,assistant,label:'DeepSeek Flash · 文字与条件发送至云端'} : unavailable);
        }
        return (selection = { mode: data.mode, label, assistant });
      } catch {
        return (selection = unavailable);
      }
    }

    function browserInput({ onResult, onLevel, onError, signal }) {
      const recognition = new Recognition();
      recognition.lang = 'zh-CN';
      recognition.continuous = true;
      recognition.interimResults = true;
      let closed = false, finishing, settle, timeout;
      const segments = new Map();
      function close(error) {
        if (closed) return;
        closed = true;
        clearTimeout(timeout);
        window.removeEventListener('pagehide', cancel);
        signal?.removeEventListener('abort', cancel);
        if (error) {
          try { recognition.abort(); } catch { /* 已结束 */ }
        }
        onLevel(0);
        if (settle) settle(error);
        else if (error && error.name !== 'AbortError') onError(error.message);
      }
      function cancel() { close(abortError()); }
      function finish() {
        if (finishing) return finishing;
        if (closed) return Promise.reject(abortError());
        finishing = new Promise((resolve, reject) => {
          settle = error => error ? reject(error) : resolve();
          timeout = setTimeout(() => close(new Error(failed)), 5000);
          try { recognition.stop(); } catch { close(new Error(failed)); }
        });
        return finishing;
      }
      recognition.onresult = event => {
        if (closed) return;
        // 浏览器可能直接移除先前的临时片段。
        for (const [id, segment] of segments) {
          if (!segment.final && id >= event.results.length) {
            segments.delete(id);
            onResult({ id, text: '', final: false });
          }
        }
        for (let id = event.resultIndex; id < event.results.length; id++) {
          const item = event.results[id];
          const next = { id, text: item[0].transcript.trim(), final: item.isFinal };
          const old = segments.get(id);
          if (old?.final || (old?.text === next.text && old.final === next.final)) continue;
          segments.set(id, next);
          onResult(next);
        }
      };
      recognition.onsoundstart = () => { if (!closed) onLevel(0.6); };
      recognition.onsoundend = () => { if (!closed) onLevel(0); };
      recognition.onerror = e => {
        const message = {
          'not-allowed': '未获麦克风权限，可改用打字。',
          'service-not-allowed': '浏览器不允许使用语音服务，可改用打字。',
          'audio-capture': '未找到可用麦克风，请检查设备。',
          'no-speech': '没有听到语音，请靠近麦克风再试。',
          network: '浏览器语音服务连接失败，请改用打字或本机识别。',
        }[e.error];
        close(new Error(message || failed));
      };
      recognition.onend = () => {
        if (closed) return;
        const pending = [...segments.values()].some(s => s.text && !s.final);
        close(!settle || pending ? new Error('浏览器已停录，请核对转写后再发送。') : null);
      };
      recognition.start();
      signal?.addEventListener('abort', cancel, { once: true });
      window.addEventListener('pagehide', cancel, { once: true });
      return { finish, cancel };
    }

    // 服务端只发送末尾一段 PCM16，已经裁掉的前导静音不进入回放。
    // 此缓存跟随有序上传队列，不能用正在采集的最新帧代替已经上传的帧。
    function clipBuffer(onClip) {
      const chunks = [];
      let size = 0, last = -1;
      function clear() { chunks.length = size = 0; }
      function append(pcm) {
        if (!pcm.byteLength) return;
        chunks.push(pcm);
        size += pcm.byteLength;
        // 对应 Utterance 的 15 秒上限，额外保留一个可能跨边界的块。
        while (size - chunks[0].byteLength >= 480000) size -= chunks.shift().byteLength;
      }
      function emit({final, text, audioBytes}, id) {
        if (!final || !Number.isSafeInteger(id) || id <= last) return;
        last = id;
        try {
          if (!Number.isSafeInteger(audioBytes) || audioBytes <= 0 || audioBytes % 2 ||
              audioBytes > size || audioBytes > 480000) return;
          const header = new DataView(new ArrayBuffer(44));
          for (const [offset, label] of [[0,'RIFF'],[8,'WAVEfmt '],[36,'data']]) {
            for (let i=0; i<label.length; i++) header.setUint8(offset+i, label.charCodeAt(i));
          }
          for (const [offset, value] of [[4,36+audioBytes],[16,16],[24,16000],[28,32000],[40,audioBytes]])
            header.setUint32(offset, value, true);
          for (const [offset, value] of [[20,1],[22,1],[32,2],[34,16]]) header.setUint16(offset, value, true);
          const tail = new Blob(chunks).slice(size - audioBytes);
          const blob = new Blob([header, tail], {type:'audio/wav'});
          // 本机存储和回放失败不影响识别，也不能让存储背压延迟下一条指令。
          Promise.resolve(onClip({id, text, blob, durationMs:audioBytes/32})).catch(() => {});
        } catch { /* 继续传递识别结果 */ }
        finally { clear(); }
      }
      return {append, emit, clear};
    }

    class SpeechError extends Error {
      constructor(reason) {
        super(reason ? '语音识别未完成，'+reason+'。请核对文字或改用打字。' : failed);
      }
    }
    async function post(mode, action, session, seq, pcm, signal) {
      const headers = { 'Content-Type': 'application/octet-stream', 'X-KeyMind-Mode': mode };
      if (session) headers['X-KeyMind-Session'] = session;
      if (action === 'audio' || action === 'finish') headers['X-KeyMind-Sequence'] = String(seq);
      const cancel = action === 'cancel';
      try {
        const res = await fetch(service + action, {
          method: 'POST', headers, body: pcm || new ArrayBuffer(0), cache: 'no-store', credentials: 'omit',
          keepalive: cancel, redirect: 'error',
          signal: cancel ? AbortSignal.timeout(2000) : AbortSignal.any([signal, AbortSignal.timeout(20000)]),
        });
        if (!res.ok) throw new SpeechError({
          409:'音频片段次序不一致', 410:'本次录音会话已过期', 429:'识别服务繁忙',
          502:'识别服务未能返回有效文字', 504:'识别服务响应超时',
        }[res.status]);
        return await res.json();
      } catch (error) {
        if (error instanceof SpeechError) throw error;
        if (error.name === 'TimeoutError') throw new SpeechError('等待识别服务超时');
        if (error.name === 'TypeError') throw new SpeechError('无法连接本机语音服务');
        throw new SpeechError();
      }
    }

    // DeepSeek 接收完整音频。每次预览使用独立短会话，只有主路能定稿或写入录音。
    function prefixPreview(onPreview) {
      const frames = [];
      // 单位为 100 ms。时间窗内还须有足量有声块，超过窗口不补发。
      const gates = [{start:28,end:30,minVoice:16}, {start:65,end:70,minVoice:34}];
      let active, expiry, visible = false, attempt = 0, voiced = 0, quiet = 0;
      let received = 0, cutoff = 0;
      function show(text) {
        visible = !!text;
        try { Promise.resolve(onPreview(text)).catch(() => {}); } catch { /* 不阻塞主路 */ }
      }
      function clear() {
        clearTimeout(expiry);
        const job = active;
        active = null;
        if (job) {
          job.controller.abort();
          if (job.session) post('deepseek','cancel',job.session).catch(() => {});
        }
        if (visible || job) show('');
      }
      function reset() {
        clear();
        frames.length = voiced = attempt = 0;
      }
      async function preview(prefix) {
        if (active) clear();
        const job = active = {controller:new AbortController()};
        const send = (action, seq, pcm) => post('deepseek',action,job.session,seq,pcm,job.controller.signal);
        clearTimeout(expiry);
        expiry = setTimeout(() => {
          if (active === job) { attempt = gates.length; clear(); }
        }, 3500);
        try {
          job.session = (await send('open')).session;
          if (!job.session) throw new SpeechError();
          if (active !== job) return post('deepseek','cancel',job.session).catch(() => {});
          for (const [i, block] of prefix.entries()) {
            const end = i === prefix.length - 1;
            const {results} = await send(end?'finish':'audio',i,block);
            if (active !== job) return;
            if (!end) {
              // 服务端切段规则可能已变。遇到提前断句，不再发送后续块。
              if (results.length) throw new SpeechError();
              continue;
            }
            const text = results[0]?.text;
            if (results.length !== 1 || !results[0].final || typeof text !== 'string' || !text.trim())
              throw new SpeechError();
            active = null;
            clearTimeout(expiry);
            expiry = setTimeout(clear, 4500);
            show(text.trim());
          }
        } catch {
          if (active === job) { attempt = gates.length; clear(); }
        }
      }
      function sample(speaking) {
        // 采音先于串行上传。停顿后立即使未返回的预览失效，不等主路云端返回。
        received++;
        if (speaking) quiet = 0;
        else if (++quiet === 7) { cutoff = received; reset(); }
        return received;
      }
      function append(index, pcm, speaking) {
        // 只取主路已按顺序接收的块，定稿或轮换时由主路精确重置。
        if (index <= cutoff || attempt >= gates.length || (!speaking && !frames.length)) return;
        frames.push(pcm);
        if (speaking) voiced++;
        const gate = gates[attempt];
        if (speaking && frames.length >= gate.start && voiced >= gate.minVoice) {
          attempt++;
          preview(frames.slice());
        } else if (frames.length === gate.end) attempt++;
        if (attempt === gates.length) frames.length = 0;
      }
      return {sample, append, reset};
    }

    async function capture(mode, { onResult, onClip, onPreview, onLevel, onError, onLimit, continuous, signal }) {
      let stream, context, source, worklet, session, timer, flushTimer, finishing, settle;
      let closed = false, stopped = false, seq = 0, pending = 0, segmentBase = 0, nextId = 0, queue = Promise.resolve();
      const controller = new AbortController();
      const clips = mode === 'deepseek' && onClip ? clipBuffer(onClip) : null;
      const preview = mode === 'deepseek' && continuous && typeof onPreview === 'function' ? prefixPreview(onPreview) : null;
      function request(action, pcm) {
        const index = action === 'audio' || action === 'finish' ? seq++ : undefined;
        return post(mode,action,session,index,pcm,controller.signal);
      }
      function fail(error) { close(error instanceof SpeechError ? error : new SpeechError()); }
      function stopAudio() {
        if (stopped) return;
        stopped = true;
        preview?.reset();
        clearTimeout(timer);
        clearTimeout(flushTimer);
        stream?.getTracks().forEach(track => track.stop());
        source?.disconnect();
        worklet?.disconnect();
        context?.close().catch(() => {});
        onLevel(0);
      }
      function close(error) {
        if (closed) return;
        closed = true;
        signal?.removeEventListener('abort', cancel);
        window.removeEventListener('pagehide', cancel);
        stopAudio();
        clips?.clear();
        controller.abort();
        if (error && session) request('cancel').catch(() => {});
        if (settle) settle(error);
        else if (error && error.name !== 'AbortError') onError(error.message);
      }
      function cancel() { close(abortError()); }
      function finish() {
        if (finishing) return finishing;
        if (closed) return Promise.reject(abortError());
        finishing = new Promise((resolve, reject) => {
          settle = error => error ? reject(error) : resolve();
          clearTimeout(timer);
          preview?.reset();
          flushTimer = setTimeout(() => close(new SpeechError('等待麦克风尾音超时')), 2000);
          worklet.port.postMessage('finish');
        });
        return finishing;
      }
      function deliver(results){
        for(const segment of results){
          const id=segmentBase+segment.id;
          nextId=Math.max(nextId,id+1);
          clips?.emit(segment,id);
          onResult({...segment,id});
        }
      }
      function received({ data: { pcm, final } }) {
        if (closed || stopped) return;
        let speaking = false, index;
        if (final) stopAudio();
        else {
          const samples = new Int16Array(pcm);
          let energy = 0;
          for (const x of samples) energy += x * x;
          const rms = Math.sqrt(energy / samples.length);
          onLevel(Math.min(1, rms / 4500));
          speaking = rms >= 160;
          index = preview?.sample(speaking);
        }
        if (++pending > 180) return close(new SpeechError('识别积压过多，已停录'));
        // 同一录音严格按采音顺序处理，尾段完成前 finish 不返回。
        queue = queue.then(async () => {
          if (closed) return;
          // 连续模式只轮换服务端的音频会话，浏览器仍采集，切换期间的音频留在有序队列中。
          if(continuous && seq>=800 && !final){
            preview?.reset();
            const tail=await request('finish');
            if(closed)return;
            deliver(tail.results);
            clips?.clear();
            session=null;
            seq=0;
            segmentBase=nextId;
            session=(await request('open')).session;
            if(closed){request('cancel').catch(()=>{});return;}
          }
          const { results } = await request(final ? 'finish' : 'audio', pcm);
          pending--;
          if (closed) return;
          clips?.append(pcm);
          if (preview && !stopped && !finishing) {
            if (results.some(row=>row.final)) preview.reset();
            else preview.append(index,pcm,speaking);
          }
          deliver(results);
          if (final) close(null);
        }).catch(fail);
      }
      signal?.addEventListener('abort', cancel, { once: true });
      window.addEventListener('pagehide', cancel, { once: true });
      try {
        context = new Audio({ sampleRate: 16000 });
        if (context.sampleRate !== 16000) throw new Error(failed);
        await context.resume();
        if (closed) throw abortError();
        await context.audioWorklet.addModule('/speech.js');
        if (closed) throw abortError();
        stream = await navigator.mediaDevices.getUserMedia({
          audio: { channelCount: 1, echoCancellation: true, noiseSuppression: true }, video: false,
        });
        if (closed) {
          stream.getTracks().forEach(track => track.stop());
          throw abortError();
        }
        // 先接入采音，首帧排在会话初始化之后。网络等待不会切掉录音开头。
        queue = request('open').then(info=>{
          session=info.session;
          if(closed)request('cancel').catch(()=>{});
        }).catch(fail);
        source = context.createMediaStreamSource(stream);
        worklet = new AudioWorkletNode(context, 'keymind-pcm');
        worklet.port.onmessage = received;
        worklet.onprocessorerror = () => close(new Error(failed));
        stream.getAudioTracks()[0].onended = () => close(new Error('麦克风已断开，请核对文字。'));
        source.connect(worklet);
        // 采音器不向输出缓冲写入任何信号。
        worklet.connect(context.destination);
        if(!continuous)timer=setTimeout(onLimit, 89000);
        return { finish, cancel };
      } catch (error) {
        const aborted = closed;
        cancel();
        if (aborted) throw abortError();
        throw new Error(error.name === 'NotAllowedError' ? '未获麦克风权限，可改用打字。' :
          error.name === 'NotFoundError' ? '未找到麦克风，请检查设备。' : '无法开始录音，请检查麦克风和识别服务。');
      }
    }

    async function start({ onResult, onClip, onPreview, onLevel = () => {}, onError = () => {}, onLimit, continuous=false, signal }) {
      const { mode } = selection || await info();
      if (signal?.aborted) throw abortError();
      if (mode === 'unavailable') throw new Error(unavailable.label);
      const handlers = { onResult, onClip, onPreview, onLevel, onError, onLimit, continuous, signal };
      return mode === 'browser' ? browserInput(handlers) : capture(mode, handlers);
    }
    window.KeyMindSpeech = Object.freeze({ info, start });
  })();
}
