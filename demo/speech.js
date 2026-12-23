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

    async function capture(mode, { onResult, onClip, onLevel, onError, onLimit, continuous, signal }) {
      let stream, context, source, worklet, session, timer, flushTimer, finishing, settle;
      let closed = false, stopped = false, seq = 0, pending = 0, segmentBase = 0, nextId = 0, queue = Promise.resolve();
      const controller = new AbortController();
      const clips = mode === 'deepseek' && onClip ? clipBuffer(onClip) : null;
      async function request(action, pcm = new ArrayBuffer(0)) {
        const headers = { 'Content-Type': 'application/octet-stream', 'X-KeyMind-Mode': mode };
        if (session) headers['X-KeyMind-Session'] = session;
        if (action === 'audio' || action === 'finish') headers['X-KeyMind-Sequence'] = String(seq++);
        const cancel = action === 'cancel';
        const res = await fetch(service + action, {
          method: 'POST', headers, body: pcm, cache: 'no-store', credentials: 'omit',
          keepalive: cancel, redirect: 'error',
          signal: cancel ? AbortSignal.timeout(2000) :
            AbortSignal.any([controller.signal, AbortSignal.timeout(20000)]),
        });
        if (!res.ok) throw new Error(failed);
        return res.json();
      }
      function stopAudio() {
        if (stopped) return;
        stopped = true;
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
          flushTimer = setTimeout(() => close(new Error(failed)), 2000);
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
        if (final) stopAudio();
        else {
          const samples = new Int16Array(pcm);
          let energy = 0;
          for (const x of samples) energy += x * x;
          onLevel(Math.min(1, Math.sqrt(energy / samples.length) / 4500));
        }
        if (++pending > 180) return close(new Error('识别积压过多，已停录，请改用打字。'));
        // 同一录音严格按采音顺序处理，尾段完成前 finish 不返回。
        queue = queue.then(async () => {
          if (closed) return;
          // 连续模式只轮换服务端的音频会话，浏览器仍采集，切换期间的音频留在有序队列中。
          if(continuous && seq>=800 && !final){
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
          deliver(results);
          if (final) close(null);
        }).catch(() => close(new Error(failed)));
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
        }).catch(()=>close(new Error(failed)));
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

    async function start({ onResult, onClip, onLevel = () => {}, onError = () => {}, onLimit, continuous=false, signal }) {
      const { mode } = selection || await info();
      if (signal?.aborted) throw abortError();
      if (mode === 'unavailable') throw new Error(unavailable.label);
      const handlers = { onResult, onClip, onLevel, onError, onLimit, continuous, signal };
      return mode === 'browser' ? browserInput(handlers) : capture(mode, handlers);
    }
    window.KeyMindSpeech = Object.freeze({ info, start });
  })();
}
