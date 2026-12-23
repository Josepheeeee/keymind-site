// 内部试用的本机录音复盘。仅接收已提交语音对应的片段，不申请麦克风、不发送请求。
(() => {
  'use strict';
  const storeName = 'keymind.voice.v1';
  const preference = storeName + '.enabled';
  const ttl = 7 * 86400000;
  const outcomes = {
    pending:'未核对', correct:'符合预期', split:'断句有误', asr:'转写有误',
    intent:'理解有误', action:'操作有误', answer:'答复有误', other:'其他问题',
  };
  const signals = {
    split:'长句接近强制切分上限', asr:'疑似同音转写', intent:'未能完成理解',
    blocked:'操作未执行或已完成过', unchanged:'筛选条件未变化',
  };
  const experiments = {
    split:'用相同的合成长句分别测试 10 秒和 15 秒切分，核对漏字、否定词和指令合并。',
    asr:'用相同的合成语音对比 400 和 700 毫秒停顿，分别核对关键词和整句保留率。',
    intent:'固定合成转写和页面条件，分别启用与关闭上下文解析，核对目标、否定和改口。',
    action:'固定合成指令，分别在位置不变和请求中换位时回放，核对选款、重复写入和拒绝执行。',
    answer:'固定商品、报价和用途，在相同问题下盲评两个回答是否直答、可懂且有依据。',
    unchanged:'固定初始条件，分别输入重复条件和明确改口，核对生效条件与候选，不只对比数量。',
    other:'先给异常片段补充原话和预期目标，再用合成样本逐步复现。',
  };
  // 只给人工回听提示，不反馈给解析器，不根据结果数量推断条件是否改变。
  function hints({text, durationMs}, p, {conditionsChanged,operationApplied}) {
    const flags = [];
    const phrase = text.normalize('NFKC').replace(/\s/g,'');
    if (durationMs >= 14900) flags.push('split');
    if (['迪比','低比','业加上'].some(s => phrase.includes(s)) ||
        (phrase.includes('无限') && !['无限制','预算无限','无限预算','无限量'].some(s => phrase.includes(s))))
      flags.push('asr');
    if (p.failed) flags.push('intent');
    if (p.actions?.length && conditionsChanged === false) flags.push('unchanged');
    if (['select','add','remove','clear','swap'].includes(p.command) && operationApplied === false)
      flags.push('blocked');
    return flags;
  }
  // 只输出固定标签和计数，完全排除音频、会话编号、时间和任何自由输入。
  function report(rows) {
    const lines = ['# KeyMind 语音复盘', '', '本次会话共 '+rows.length+' 段。未核对的片段不计为正确。',
      '', '## 人工核对', '', '| 核对结果 | 段数 |', '|---|---:|'];
    let top = '', most = 0;
    for (const [key,label] of Object.entries(outcomes)) {
      const count = rows.filter(row => row.outcome === key).length;
      lines.push('| '+label+' | '+count+' |');
      if (experiments[key] && count > most) { top = key; most = count; }
    }
    const manual = !!top;
    lines.push('', '## 自动提示', '', '同一段可有多项提示。重复要求、已有选择或主动澄清也可能触发，请回听核对。',
      '', '| 待复核线索 | 段数 |', '|---|---:|');
    for (const [key,label] of Object.entries(signals)) {
      const count = rows.filter(row => row.hints?.includes(key)).length;
      lines.push('| '+label+' | '+count+' |');
      if (!manual && count > most) { top = key; most = count; }
    }
    lines.push('', '## 建议实验', '');
    if (top) {
      const source = manual ? '人工核对中最多的是“'+outcomes[top] : '自动提示中最多的是“'+signals[top];
      lines.push(source+'”，共 '+most+' 段。'+experiments[top==='blocked'?'action':top]);
    } else lines.push('还没有足够的异常线索。可以先回听未核对的片段。');
    lines.push('', '仅覆盖本机保留的已提交片段。未提交录音、无转写请求、临时对话和已清除片段不计入。');
    return lines.join('\n');
  }
  if (typeof module === 'object') { module.exports = {hints,report}; return; }
  let generation = 0;
  function enabled() {
    try { return localStorage.getItem(preference) !== '0'; }
    catch { return false; }
  }
  function changed() {
    generation++;
    window.dispatchEvent(new Event('keymind-journal-change'));
  }
  window.addEventListener('storage', e => {
    if (e.key === preference || e.key === null) changed();
  });

  // 录音与普通聊天分库存放。事务按发起顺序执行，避免先删除再被较早的写入恢复。
  // 超时、中止或磁盘满时放弃本次操作，不重试、不改用其他存储。
  let queue = Promise.resolve();
  function transact(work) {
    const task = queue.then(() => new Promise((resolve, reject) => {
      let db, tx, done = false;
      const timer = setTimeout(fail, 4000);
      function fail() {
        if (done) return;
        done = true;
        clearTimeout(timer);
        try { tx?.abort(); } catch { /* 已完成 */ }
        db?.close();
        reject(new Error('本机录音存储不可用'));
      }
      try {
        const request = indexedDB.open(storeName, 1);
        request.onerror = request.onblocked = fail;
        request.onupgradeneeded = () => {
          const clips = request.result.createObjectStore('clips', {keyPath:'id',autoIncrement:true});
          clips.createIndex('at','at');
          clips.createIndex('conversationId','conversationId');
        };
        request.onsuccess = () => {
          db = request.result;
          if (done) return db.close();
          try {
            tx = db.transaction('clips','readwrite');
            tx.onabort = tx.onerror = fail;
            const clips = tx.objectStore('clips');
            const output = work(clips);
            tx.oncomplete = () => {
              if (done) return;
              done = true;
              clearTimeout(timer);
              db.close();
              resolve(output?.result ?? true);
            };
          } catch { fail(); }
        };
      } catch { fail(); }
    }));
    queue = task.catch(() => {});
    return task;
  }
  function erase(index, range) {
    index.openCursor(range).onsuccess = event => {
      const cursor = event.target.result;
      if (cursor) { cursor.delete(); cursor.continue(); }
    };
  }
  function expire(clips) { erase(clips.index('at'), IDBKeyRange.upperBound(Date.now() - ttl)); }
  function prune() { return transact(expire).catch(() => false); }
  async function remove(conversationId) {
    if (typeof conversationId !== 'string' || !conversationId) return false;
    return transact(clips => erase(clips.index('conversationId'),conversationId)).catch(() => false);
  }

  function intent(entry) {
    const p = entry.interpretation || {};
    if (p.failed) return '解析未完成';
    if (p.question) return '需要追问';
    if (entry.knowledge) return '查知识库';
    const labels = {minFen:'预算下限', maxFen:'预算上限', wireless:'连接方式', numpad:'数字区',
      colors:'颜色', layout:'配列', quiet:'静音轴', preferences:'排序偏好'};
    const values = {must:'必须无线',wiredOnly:'仅有线',price:'价格',quiet:'安静',wireless:'无线'};
    function describe(key,value) {
      if (value == null) return '不限';
      if (key.endsWith('Fen')) return value/100+' 元';
      if (typeof value === 'boolean') return value ? '是' : '否';
      if (Array.isArray(value)) return value.map(item=>values[item]||item).join('、')||'不限';
      return values[value] || value;
    }
    const parts = (p.actions || []).flatMap(action => Object.entries(action)
      .filter(([key]) => labels[key]).map(([key,value]) => labels[key]+' '+describe(key,value)));
    if (p.command) parts.push(window.KeyMindFlow?.stage(p.command));
    return [...new Set(parts.filter(Boolean))].join('、') || '其他';
  }
  function begin({temporary, onError} = {}) {
    if (temporary || !enabled()) return null;
    const version = generation, pending = new Map();
    const active = () => generation === version && enabled();
    function onClip({id, text, blob, durationMs}) {
      if (!active() || !Number.isSafeInteger(id) || pending.has(id) || !(blob instanceof Blob) ||
          blob.type !== 'audio/wav' || blob.size <= 44 || blob.size > 480044) return;
      pending.set(id,{at:Date.now(), text, blob, durationMs});
    }
    async function commit(detail) {
      const {conversationId, entries, round, stage, summary, beforeCount, afterCount, page} = detail;
      if (!active() || !conversationId) { pending.clear(); return false; }
      try {
        const rows = [];
        for (const entry of entries) {
          const clip = pending.get(entry.id);
          if (!entry.final || !clip) continue;
          pending.delete(entry.id);
          rows.push({...clip, conversationId, round, stage, page, summary, beforeCount, afterCount,
            intent:intent(entry), hints:hints(clip,entry.interpretation||{},detail), outcome:'pending'});
        }
        if (!rows.length) return false;
        await transact(clips => {
          if (!active()) return;
          expire(clips);
          for (const row of rows) clips.add(row);
        });
        return true;
      } catch {
        onError?.('本轮录音未保存，请检查浏览器存储权限和剩余空间。语音仍可使用。');
        return false;
      }
    }
    return {onClip, commit};
  }

  function download(rows) {
    const link = document.createElement('a');
    link.href = URL.createObjectURL(new Blob([report(rows)], {type:'text/markdown;charset=utf-8'}));
    link.download = 'KeyMind-语音复盘.md';
    link.click();
    setTimeout(() => URL.revokeObjectURL(link.href), 1000);
  }

  async function open({conversationId, temporary} = {}) {
    if (temporary || document.getElementById('voiceJournal')) return;
    const dialog = document.createElement('dialog');
    dialog.id = 'voiceJournal';
    dialog.setAttribute('aria-labelledby','journalTitle');
    dialog.innerHTML = `
      <div class="journal-head"><h2 id="journalTitle">录音诊断</h2><button id="journalClose" autofocus>关闭</button></div>
      <label class="journal-setting"><input type="checkbox" id="journalEnabled">在此浏览器保存已提交的语音</label>
      <p>录音和校对保留 7 天，打开页面或使用时清理到期记录。共用电脑的人可能听到录音。关闭后保留已有记录，临时对话始终不留。</p>
      <p id="journalStatus" role="status">正在读取…</p>
      <section hidden>
        <div class="journal-pickers">
          <label>会话<select id="journalSession"></select></label>
          <label>录音片段<select id="journalClip"></select></label>
        </div>
        <div class="journal-play">
          <strong id="journalRound"></strong>
          <audio controls preload="metadata" aria-label="回放原声"></audio>
          <p>语音转写<span id="journalTranscript"></span></p>
          <p>识别意图<span id="journalIntent"></span></p>
          <p>当轮结果<span id="journalResult"></span></p>
          <p>自动提示<span id="journalHints"></span></p>
        </div>
        <form autocomplete="off">
          <label>正确原话<input id="journalWords" maxlength="500" placeholder="回放后填写，可选"></label>
          <label>实际想做什么<input id="journalExpected" maxlength="500" placeholder="例如只问价格，不选款"></label>
          <div class="journal-check">
            <label>核对结果<select id="journalOutcome"></select></label>
            <button class="journal-save">保存核对</button>
            <button type="button" id="journalDownload">下载汇总报告</button>
          </div>
        </form>
        <p>报告含所选会话的分类计数和实验建议，不含录音、原话或个人标识。</p>
        <div class="journal-delete">
          <button id="journalRemove">清除此会话录音</button>
          <button id="journalClear">清空全部录音</button>
        </div>
      </section>`;
    const el = id => dialog.querySelector('#journal'+id);
    const audio = dialog.querySelector('audio'), panel = dialog.querySelector('section');
    const sessions = el('Session'), segments = el('Clip'), toggle = el('Enabled');
    const status = text => { el('Status').textContent = text; };
    const groups = new Map();
    let rows, current, url;
    for (const [key,label] of Object.entries(outcomes)) el('Outcome').add(new Option(label,key));
    function release() {
      audio.pause();
      if (url) URL.revokeObjectURL(url);
      url = null;
    }
    function showClip() {
      release();
      current = rows[segments.selectedIndex];
      if (!current) return;
      const {blob, round, text, intent, summary, stage, page, beforeCount, afterCount} = current;
      const counts = [beforeCount,afterCount].every(Number.isInteger) ? beforeCount+' → '+afterCount+' 款' : '';
      const where = page === 'store' ? '商品页' : '导购页';
      el('Round').textContent = [round && '第 '+round+' 轮', where, stage, counts].filter(Boolean).join(' · ');
      el('Transcript').textContent = text;
      el('Intent').textContent = intent;
      el('Result').textContent = summary;
      const labels = (current.hints||[]).map(k=>signals[k]).filter(Boolean);
      el('Hints').textContent = labels.length ? labels.join('、')+'，请回听核对。' : '暂无，仍需人工核对。';
      el('Words').value = current.words || '';
      el('Expected').value = current.expected || '';
      el('Outcome').value = current.outcome;
      url = URL.createObjectURL(blob);
      audio.src = url;
      status('');
    }
    function showSession() {
      rows = groups.get(sessions.value);
      segments.replaceChildren();
      rows.forEach((row,i) => {
        const time = new Date(row.at).toLocaleTimeString('zh-CN');
        segments.add(new Option('#'+(rows.length-i)+' · '+time+' · '+(row.durationMs/1000).toFixed(1)+' 秒',String(i)));
      });
      showClip();
    }
    async function load() {
      release();
      panel.hidden = true;
      sessions.replaceChildren();
      groups.clear();
      try {
        const all = await transact(clips => {
          expire(clips);
          return clips.index('at').getAll(IDBKeyRange.lowerBound(Date.now()-ttl,true));
        });
        if (!dialog.open) return;
        for (const row of all.reverse()) {
          if (!groups.has(row.conversationId)) groups.set(row.conversationId,[]);
          groups.get(row.conversationId).push(row);
        }
        if (!groups.size) return status('还没有可回放的录音。');
        for (const [id, list] of groups) {
          const time = new Date(list[0].at).toLocaleString('zh-CN');
          sessions.add(new Option((id===conversationId?'当前 · ':'')+time+' · '+list.length+' 段',id));
        }
        if (groups.has(conversationId)) sessions.value = conversationId;
        showSession();
        panel.hidden = false;
      } catch { status('无法读取本机录音，请检查浏览器存储权限。'); }
    }
    async function eraseSelected(all) {
      const scope = all ? '所有会话' : '所选会话';
      if (!confirm('确定清除'+scope+'的录音和校对？清除后无法恢复，对话文字仍会保留。')) return;
      release();
      const ok = all ? await transact(clips => clips.clear()).catch(() => false) : await remove(sessions.value);
      if (!ok) return status('清除失败，录音可能仍在本机。请检查浏览器存储权限后重试。');
      await load();
      status('已清除'+scope+'的录音和校对。'+el('Status').textContent);
    }
    dialog.querySelector('form').onsubmit = async event => {
      event.preventDefault();
      const row = current;
      const notes = {words:el('Words').value,expected:el('Expected').value,outcome:el('Outcome').value};
      try {
        await transact(clips => {
          const req = clips.get(row.id);
          req.onsuccess = () => {
            // 其他标签页已清除的录音不能被旧窗口保存核对时重新创建。
            if (!req.result || req.result.at <= Date.now()-ttl) return clips.transaction.abort();
            clips.put({...req.result,...notes});
          };
        });
        Object.assign(row, notes);
        if (current === row) status('核对结果已保存。');
      } catch { status('保存失败，请检查录音是否已过期、被删除或存储空间不足。'); }
    };
    toggle.checked = enabled();
    toggle.onchange = () => {
      try {
        localStorage.setItem(preference,toggle.checked?'1':'0');
        changed();
        status(toggle.checked?'已开启，下一次开麦后生效。':'已关闭，后续录音不再保存。');
      } catch {
        toggle.checked = enabled();
        status('设置未保存，请检查浏览器存储权限。');
      }
    };
    sessions.onchange = showSession;
    segments.onchange = showClip;
    el('Remove').onclick = () => eraseSelected(false);
    el('Clear').onclick = () => eraseSelected(true);
    el('Download').onclick = () => download(rows);
    el('Close').onclick = () => dialog.close();
    dialog.onkeydown = event => event.stopPropagation();
    dialog.onclose = () => {
      release();
      dialog.remove();
      window.removeEventListener('pagehide', hide);
    };
    function hide() { dialog.close(); }
    window.addEventListener('pagehide',hide);
    document.body.append(dialog);
    dialog.showModal();
    await load();
  }
  window.KeyMindJournal = Object.freeze({enabled, begin, prune, remove, open});
})();
