(() => {
  'use strict';
  const $ = id => document.getElementById(id);
  const products=KeyMindCatalog;
  let state=new KeyMindSession(products);
  const catalogById=new Map(products.map(p=>[p.id,p]));
  const get=id=>catalogById.get(id);
  let entry=null, dialogue=[], pendingPair=[], lastResults='', priorHistory=[];
  let conversationId=null, temporary=false, savedRows=[];
  let comparing=false, batch=0, commandReply='', continuous=false, speechQueue=Promise.resolve(), beforeVoice=null;
  let inline=false, operation=null, lastValue=false, voiceMark=null;
  let journal=null, beforeTurn, pendingDraft=null;
  function turnState(){
    const view=inline?KeyMindStore.snapshot():null;
    return {count:view?.total??state.matches.length,conditions:JSON.stringify([chips(view?.criteria??state.current),view?.query]),
      operation:JSON.stringify([selected,state.picks,comparing,view?.page??batch])};
  }
  const recordingEnabled=()=>!!(device.mode==='deepseek'&&!temporary&&KeyMindHistory.available&&window.KeyMindJournal?.enabled());
  function openJournal(){
    if(phase!=='idle'||temporary)return;
    KeyMindJournal.open({conversationId,temporary});
  }
  function snapshot(){
    const context=KeyMindGuide.context();
    if(inline)return {...KeyMindStore.snapshot(),context,prompt:pendingDraft};
    const ids=desk.hidden||search.current?[]:displayed().map(p=>p.id);
    return {ids,context,revision:state.revision,prompt:pendingDraft};
  }
  function syncStore(){
    const view=KeyMindStore.snapshot();
    state.set(view.criteria);state.base=state.current;
    state.picks=view.picks;comparing=view.compare;selected=get(view.selected)?view.selected:null;
  }
  function remember(){
    if(!temporary&&dialogue.length){
      conversationId=KeyMindHistory.save(conversationId,dialogue,state.current,state.picks,selected);
      for(const h of state.history)h.conversationId=conversationId;
    }
  }
  const agent=$('assistant');
  const desk=agent.querySelector('.desk');
  let audition=null, soundReply='';
  function playRequested(){
    if(!audition||search.current||failure)return;
    const side=audition;
    audition=null;
    if(side==='stop'){
      KeyMindSound.stop();soundReply='已停止试听。';return;
    }
    const product=displayed()[side==='left'?0:1];
    if(!product){soundReply='这一列没有符合要求的键盘。';return;}
    if(!KeyMindSound.supported(product)){soundReply=product.name+' 的轴体还没有核实，暂时不能试听。';return;}
    soundReply=product.name+' · '+product.switchName+'，为你播放模拟键音，非同款实录。';
    KeyMindAudition.play(product);
  }
  let deferredRound=null, slow=false, failure=false, lastSegment='', understanding=null;
  function stopUnderstanding(){
    understanding?.controller.abort();
    understanding=null;
  }
  const search=new KeyMindLiveSearch(products,(job,ids,status)=>{
    if(!state.active||state.round!==job.round||state.revision!==job.revision)return;
    if(status==='slow'){slow=true;render();return;}
    if(status==='error'){
      failure=true;
      render();
      return;
    }
    state.acceptResults(job.revision,ids.map(get));
    playRequested();
    updateColumns(lastSegment);
    if(deferredRound===job.round){
      deferredRound=null;commit(job.round);
    }else{render();scrollLatest();}
  });
  function invalidate(){
    stopUnderstanding();
    deferredRound=null;failure=slow=false;
    search.stop();
  }
  function refreshLive(text=''){
    lastSegment=text;
    if(!inline&&!continuous&&state.active&&state.rankedAt!==state.revision&&phase!=='editing'&&phase!=='quick'){
      if(search.current?.revision!==state.revision){
        slow=failure=false;
        KeyMindSound.stop();
        if($('dialog').open&&['all','detail','clarify'].includes(dialogView))$('dialog').close();
        search.start(state.round,state.revision,state.current);
      }
    }else if(!search.current&&!failure)updateColumns(text);
    playRequested();
    render();scrollLatest();
  }
  function updateColumns(text){
    const current=displayed().map(p=>p.id);
    if(/[左右]/.test(text)){
      const i=text.includes('右')?1:0;
      if(lastColumns[i]&&current[i]&&lastColumns[i]!==current[i])moved=[lastColumns[i],current[i]];
    }
    lastColumns=current;
  }
  function usingHandpicked(){
    return entry?.direct && !state.history.some(h=>chips(h.criteria).length) && !state.steps.length && !chips(state.current).length;
  }
  function displayed() {
    if(inline)return KeyMindStore.snapshot().ids.map(get);
    if(comparing&&state.picks.length===2)return state.picks.map(get);
    if(batch&&batch<state.matches.length)return state.matches.slice(batch,batch+2);
    if(usingHandpicked())
      return entry.picks.map(get).filter(Boolean);
    return KeyMindEngine.pair(state.matches,state.current);
  }
  function scrollLatest(){
    requestAnimationFrame(()=>{
      const thread=$('thread');
      const top=$('latest').getBoundingClientRect().top-thread.getBoundingClientRect().top;
      thread.scrollTop=$('latest').hidden?0:Math.max(0,thread.scrollTop+top-14);
    });
  }
  const esc=value=>String(value).replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
  const paths={
    mic:'M8 6a4 4 0 1 1 8 0v6a4 4 0 1 1-8 0z M5 10v2a7 7 0 0 0 14 0v-2 M12 19v3 M9 22h6',
    stop:'M6 6h12v12H6z', help:'M22 12a10 10 0 1 1-20 0 10 10 0 0 1 20 0 M9 9a3 3 0 1 1 4 3c-1 .5-1 1-1 2 M12 17h.01',
    keyboard:'M2 5h20v14H2z M5 9h.1m3.4 0h.1m3.4 0h.1m3.4 0h.1m3.4 0h.1 M5 12h.1m3.4 0h.1m3.4 0h.1m3.4 0h.1m3.4 0h.1 M8 15h8',
    play:'M6 3l14 9-14 9z',close:'M6 6l12 12 M6 18 18 6',check:'M4 12l5 5L20 6',
    clock:'M3 12a9 9 0 1 0 2.6-6.4L3 8 M3 3v5h5 M12 7v5l3 2',
    plus:'M12 5v14m-7-7h14',compare:'M3 5h7v14H3z M14 5h7v14h-7z',
    refresh:'M3 10a9 9 0 0 1 16-4l2 3 M21 4v5h-5 M21 14a9 9 0 0 1-16 4l-2-3 M3 20v-5h5',
    undo:'M9 5L3 11l6 6 M3 11h12a6 6 0 0 1 6 6v2',
    spark:'M10 4c1 6 2 7 8 8-6 1-7 2-8 8-1-6-2-7-8-8 6-1 7-2 8-8 M19 2v6m-3-3h6',
    send:'M3 3l19 9-19 9 3-9z M6 12h15', arrow:'M5 12h14m-5-5 5 5-5 5'
  };
  const icon=name=>`<svg viewBox="0 0 24 24" aria-hidden="true" stroke="currentColor" fill="${name==='stop'?'currentColor':'none'}" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="${paths[name]}"/></svg>`;
  document.querySelectorAll('[data-i]').forEach(el=>el.outerHTML=icon(el.dataset.i));
  for(const id of ['leftWave','rightWave']){
    $(id).innerHTML=[10,22,41,25,54,34,17,28,14,8,16,7].map((height,i)=>
      `<i style="height:${height}px;opacity:${.88-i*.064};--offset:-${i*.14}s"></i>`).join('');
  }
  const phrases=['500 元以内','必须无线','改到 450 元','取消无线要求','安静和便宜都要','要数字区','取消预算'];
  $('samples').innerHTML='<button id="toneToggle" aria-controls="palette" aria-expanded="false">选颜色</button>'+
    phrases.map((text,i)=>`<button data-example="${i}">${text}</button>`).join('');
  $('palette').innerHTML=KeyMindColors.buttons(null);
  const prefName={price:'省钱',quiet:'安静',wireless:'无线'};
  const channels={must:'必须无线',wiredOnly:'只要有线'};
  let phase='idle', device={mode:'unavailable',label:'正在检测语音服务…'}, token=0, recorder, controller, timer;
  let selected=null, lastText='', warning='', previousCards='', moved=null, startIds=[], lastColumns=[], typingBase='', toastTimer;
  let dialogView='';
  const modes={idle:'语音助手',starting:'等待授权',live:'正在聆听',stopping:'核对尾句',playing:'模拟回放',paused:'回放已暂停',editing:'文字输入'};
  const price=fen=>Number((fen/100).toFixed(2)).toString();
  const toast=text=>{
    if(inline){KeyMindStore.note(text);return;}
    clearTimeout(toastTimer);
    $('toast').textContent=text;
    $('toast').hidden=false;
    toastTimer=setTimeout(()=>$('toast').hidden=true,2700);
  };
  function chips(c) {
    const list=[];
    if(c.minFen!==null) list.push(['minFen','最低 '+price(c.minFen)+' 元']);
    if(c.maxFen!==null) list.push(['maxFen','最高 '+price(c.maxFen)+' 元']);
    if(c.wireless) list.push(['wireless',channels[c.wireless]]);
    if(c.numpad!==null) list.push(['numpad',c.numpad?'带数字区':'无数字区']);
    if(c.layout) list.push(['layout',c.layout+' 配列']);
    if(c.colors?.length) list.push(['colors',c.colors.join(' / ')]);
    if(c.quiet!==null) list.push(['quiet',c.quiet?'仅静音轴':'仅非静音轴']);
    for(const [i,p] of c.preferences.entries()){
      const equal=c.equalPriorityGroups.some(g=>g.includes(p));
      list.push(['pref-'+p,prefName[p]+(equal?' · 同等':(i?'优先 '+(i+1):'优先'))]);
    }
    return list;
  }
  function product(p,mini=false,detail=false) {
    const picked=state.picks.includes(p.id), chosen=p.id===selected;
    const art=`<button class="art" data-detail="${p.id}" aria-label="查看${p.name}详情" style="--tint:${p.tint}">${KeyMindArt.image(p)}
      ${mini?'':`<span class="art-label">${p.code}</span>`}</button>`;
    const plus=`<button class="plus ${picked?'on':''}" data-pick="${p.id}" aria-pressed="${picked}" aria-label="${picked?'从手选移除':'加入手选'}${p.name}" title="${picked?'从手选移除':'加入手选对比'}">${icon(picked?'check':'plus')}</button>`;
    if(mini) return `<article class="mini" data-id="${p.id}">${art}${plus}<button class="info" data-detail="${p.id}">${p.name}<span>¥${price(p.priceFen)}</span></button></article>`;
    return `<article class="product ${chosen?'selected':''}" data-id="${p.id}">${art}${plus}
      <div class="details">
        <div class="flex"><button class="name" data-detail="${p.id}">${p.name}</button><strong class="price"><small>¥</small>${price(p.priceFen)}</strong></div>
        <div class="subtitle"><span>${p.colorFamily} · <span tabindex="0" data-field="配列" data-model="${p.name}" data-term="${p.layout}">${p.layout}</span> · <span tabindex="0" data-field="轴体" data-model="${p.name}" data-term="${p.switchName}">${p.switchName}</span></span>${KeyMindAudition.button(p)}</div>
        <dl class="spec"><div><dt>连接方式</dt><dd>${p.wireless?'支持无线':'仅有线'}</dd></div>
        <div><dt>轴体标记</dt><dd>${p.quietLabel}</dd></div>
        <div><dt>数字区</dt><dd>${p.numpad?'配备':'无'}</dd></div></dl>
        ${detail?'<p class="subtitle">模拟参考价 · 整机声级暂未核实</p>':''}
        <button class="choose ${chosen?'chosen':''}" data-choose="${p.id}">${chosen?'已选定 '+icon('check'):'就选这款 '+icon('arrow')}</button>
      </div></article>`;
  }
  function insight(list){
    if(!list.length) return '';
    if(list.length===1) return '只有这一款符合当前要求。可以继续说“取消预算”或“取消无线要求”。';
    const [a,b]=list;
    const cheap=a.price<=b.price?a:b;
    const diff=Math.abs(a.price-b.price);
    const cost=diff?cheap.name+' 便宜 '+diff+' 元。':'两款价格相同。';
    const pad=a.numpad!==b.numpad?(a.numpad?a:b).name+' 带数字区。':'';
    const sound=a.quiet!==b.quiet&&[a,b].some(p=>p.quiet===true)?
      (a.quiet?a:b).name+' 标为静音轴。':'';
    return cost+(sound||pad||(a.layout===b.layout?'两款都是 '+a.layout+' 配列。':'两款分别是 '+a.layout+' 和 '+b.layout+' 配列。'));
  }
  function describe(list,tags){
    if(comparing&&state.picks.length===2)return insight(state.picks.map(get));
    if(!list.length)return '这些条件暂时找不到匹配的键盘。你可以只取消其中一项。';
    if(!tags.length&&entry?.direct&&!dialogue.length)return '';
    if(!tags.length)return '可以告诉我预算、无线要求或是否需要数字区。';
    if(state.current.quiet===true)return '这 '+list.length+' 款都标明使用静音轴。整机声音还没有实测。';
    if(state.current.preferences.includes('quiet'))return '我用静音轴标记做参考。整机声级还没有实测值，不能确定哪款更安静。';
    if(state.current.wireless===null&&/取消无线|取消无限|无线不是必须/.test(state.active?state.text:lastText)){
      const wired=list.filter(p=>!p.wireless);
      if(wired.length)return '已取消无线要求，其他条件保留。现在还可以看 '+wired.length+' 款有线键盘，例如 '+wired[0].name+'。';
    }
    if(device.assistant){
      return '有 '+list.length+' 款符合要求。'+tags.map(t=>t[1]).join('、')+'。';
    }
    if(state.current.wireless==='must'&&state.current.numpad===null)return '已保留支持无线的键盘。还需要独立数字区，还是更看重价格？';
    return '先看这两款。你可以接着说“必须无线”“安静和便宜都要”，或直接修改预算。';
  }
  function renderDialogue(tags,list){
    const live=state.active && !!state.text;
    const turn=dialogue.at(-1);
    const text=live?state.text:turn?.text||'';
    const prior=live?dialogue:dialogue.slice(0,-1);
    const activePair=usingHandpicked();
    const welcome=!continuous&&!text&&!tags.length&&!activePair&&!warning&&!commandReply;
    $('welcome').hidden=!welcome;
    $('latest').hidden=welcome;
    desk.hidden=welcome||(!tags.length&&!activePair&&!comparing&&!commandReply&&!batch&&
      ((!live&&!!turn?.answer&&!turn?.showPair)||(!state.steps.length&&!!(warning||state.pending||state.question))));
    const chatKey=prior.length+'|'+(prior.at(-1)?.text||'');
    if(chatKey!==lastResults){
      lastResults=chatKey;
      $('messages').innerHTML=prior.map(h=>`<article class="exchange"><div class="me">${esc(h.text)}</div><div class="past-answer"><strong>KeyMind</strong> ${esc(h.summary)}</div></article>`).join('');
    }
    $('utterance').textContent=text;
    $('thinking').textContent=warning||state.question?'':live?(phase==='paused'?'本轮预览已更新':'正在聆听'):activePair?'来自手选对比':'';
    const notice=warning||state.question||(!soundReply&&state.pending)||'';
    const reply=live?commandReply||soundReply||(!notice&&state.steps.length?describe(list,tags):turn?.summary||''):
      turn?.answer||turn?.summary||'';
    KeyMindGuide.show($('reply'),reply===notice?'':reply,notice);
  }
  function renderResults() {
    const tags=chips(state.current);
    const waiting=!!understanding||!!search.current||failure;
    if(understanding)$('liveShelf').hidden=true;
    else KeyMindShelf.update(state,waiting,failure,waiting||tags.length>0||!!entry?.direct||state.history.length>0);
    const status=$('searchStatus');
    status.hidden=!waiting;
    desk.setAttribute('aria-busy',String(!!search.current||!!understanding));
    $('cards').hidden=$('note').hidden=$('carry').hidden=waiting;
    if(waiting){
      renderDialogue(tags,[]);
      $('welcome').hidden=true;$('latest').hidden=desk.hidden=false;
      $('title').textContent='实时预览';
      $('reset').disabled=true;
      KeyMindGuide.show($('reply'),dialogue.at(-1)?.summary||'',warning||'正在理解你的要求…');
      $('count').textContent=failure?'待重试':'筛选中';
      $('filters').innerHTML=tagButtons(tags);
      if(understanding){
        $('count').textContent='理解中';
        $('thinking').textContent='DeepSeek Flash';
        status.textContent=phase==='live'?'正在理解这句话，可以继续说。':'正在核对筛选条件…';
        return;
      }
      $('thinking').textContent=failure?'本次检索未完成':deferredRound?'正在核对最后一句':'正在听你补充条件';
      status.innerHTML=failure?'没能完成本次筛选。<button id="retrySearch">重新筛选</button>':
        '正在'+(slow?'继续核对最新条件':'筛选 '+products.length+' 款键盘')+' · '+esc(tags.map(t=>t[1]).join('、')||'不限条件')+
        (slow&&!deferredRound?'。你可以继续说。':'');
      return;
    }
    const list=state.matches, pair=displayed();
    renderDialogue(tags,list);
    $('count').textContent=list.length+' 款';
    $('title').textContent=comparing?'手选对比':state.active&&state.text?'实时预览':dialogue.at(-1)?.clarify?'原筛选结果':'键盘候选';
    if(comparing)$('count').textContent='2 款';
    $('pickCount').textContent=state.picks.length+'/2';
    $('historyCount').textContent=String(priorHistory.length+state.history.length||'');
    $('carryNote').textContent=entry?.prior.some(Boolean)?'原手选 · '+entry.prior.filter(Boolean).join(' / '):'按条件筛选，手选独立保留';
    $('applyPair').hidden=pair.length!==2;
    $('applyPair').disabled=state.active;
    $('more').hidden=list.length<3;
    $('more').textContent='看全部 '+list.length+' 款';
    $('reset').disabled=!tags.length||state.active;
    const key=JSON.stringify([pair.map(x=>x.id),state.picks,selected,pair.length<2?tags:[]]);
    $('filters').innerHTML=tagButtons(tags);
    $('cards').dataset.revision=state.revision;
    if(key===previousCards) return;
    previousCards=key;
    const relax=tags.length?'<button data-relax>移除“'+esc(tags[0][1])+'”</button>':'';
    const old=[...$('cards').querySelectorAll('[data-id]')].map(el=>el.dataset.id);
    $('cards').innerHTML=pair.map(p=>product(p)).join('')||
      '<div class="empty"><h2>没有符合全部条件的键盘</h2><p>保留了你的要求，可以只取消其中一项。</p>'+relax+'</div>';
    $('cards').querySelectorAll('[data-id]').forEach((el,i)=>{
      if(old[i]!==el.dataset.id)el.dataset.enter='';
    });
    if(pair.length===1) $('cards').innerHTML+='<div class="empty"><h2>暂时只有一款</h2><p>试试放宽预算或连接要求。</p>'+relax+'</div>';
    $('note').innerHTML=pair.length?icon('spark')+'<span>'+esc(insight(pair))+'</span>':'';
  }
  function tagButtons(tags){
    return tags.length?tags.map(([k,v])=>`<button data-remove="${k}" aria-label="移除${v}">${v} ${icon('close')}</button>`).join(''):'不限条件';
  }
  function render() {
    const typing=phase==='editing', idle=phase==='idle', playing=phase==='playing';
    $('state').textContent=continuous&&phase==='live'?'连续聆听中 · 说“结束语音”可停止':modes[phase];
    $('handsFree').hidden=!idle||!device.assistant||device.mode==='unavailable';
    $('journal').hidden=!window.KeyMindJournal||device.mode!=='deepseek'||temporary;
    $('journal').disabled=!idle;
    $('assistantPreviewOption').hidden=device.mode!=='deepseek'||!device.assistant;
    $('assistantPreview').disabled=!idle;
    $('privacy').textContent=temporary?'本次不留记录':KeyMindHistory.available?'对话保存在当前浏览器 90 天，可在「对话历史」中删除或开启临时对话。':'浏览器存储不可用，记录只保留到刷新。';
    if(!temporary&&device.mode==='deepseek'){
      $('privacy').textContent+=recordingEnabled()?' 已发送的录音在此浏览器保留 7 天，可在「录音诊断」关闭或删除。':' 本机录音保存已关闭。';
    }
    $('toneToggle').textContent=state.current.colors?.length?'颜色 · '+state.current.colors.length:'选颜色';
    for(const b of $('palette').querySelectorAll('button')){
      b.setAttribute('aria-pressed',b.dataset.color?!!state.current.colors?.includes(b.dataset.color):!state.current.colors);
    }
    $('speechArea').hidden=typing;
    $('typing').hidden=!typing;
    $('type').disabled=!device.ready;
    $('type').innerHTML=typing?icon('mic')+'返回语音':icon('keyboard')+'改用打字';
    $('mode').textContent=playing||phase==='paused'?'预设文字回放 · 麦克风已关闭':device.label;
    $('play').hidden=!idle;
    $('turnActions').hidden=!state.active;
    $('undo').disabled=!state.canUndo||!!understanding;
    document.querySelector('.voice').classList.toggle('listening',phase==='live'||playing);
    $('mic').innerHTML=icon(idle?'mic':'stop');
    $('speak').textContent=idle?'点击说话':phase==='starting'?'等待授权…':phase==='stopping'?'正在收尾…':continuous?'结束语音':'说完了';
    $('mic').setAttribute('aria-label',$('speak').textContent);
    $('speak').disabled=$('mic').disabled=['starting','stopping'].includes(phase)||(idle&&device.mode==='unavailable');
    $('said').textContent=state.active?(state.text||'说出预算、连接方式或偏好…'):'说说你的预算、使用场景，或问个问题…';
    if(inline){
      const live=continuous&&phase!=='idle';
      const notice=warning||state.question||'';
      const text=commandReply||soundReply||dialogue.at(-1)?.summary||'';
      const last=dialogue.at(-1);
      const stage=understanding?'正在理解':phase==='starting'?'正在启动麦克风':phase==='stopping'?'正在处理尾句':
        commandReply&&state.active?KeyMindFlow.stage(KeyMindFlow.intent(state.entries.at(-1))):last?.stage||'';
      KeyMindStore.status({stage,transcript:state.text||last?.text||'',text:text===notice?'':text,notice,live,
        busy:!!understanding||phase==='stopping',temporary,recordingEnabled:recordingEnabled()});
      return;
    }
    renderResults();
  }
  function stopSource(){
    continuous=false;speechQueue=Promise.resolve();voiceMark=null;
    KeyMindStore.preview('');
    token++; clearTimeout(timer); controller?.abort();controller=null;
    recorder?.cancel();recorder=null;
  }
  function cancel(notify=true){
    const discarded=!!pendingDraft;
    pendingDraft=null;
    if(beforeVoice){state.picks=beforeVoice.picks;selected=beforeVoice.selected;comparing=beforeVoice.comparing;batch=beforeVoice.batch;}
    beforeVoice=null;commandReply='';journal=null;
    KeyMindSound.stop();audition=null;soundReply='';
    invalidate();stopSource();state.cancel();phase='idle';warning='';moved=null;
    $('text').value='';
    render();
    if(discarded&&inline)KeyMindStore.status({text:'已取消预览，筛选没变。',temporary});
    if(notify) toast('本轮已取消，已恢复之前的筛选');
  }
  function begin(kind,continuation=false){
    commandReply='';operation=null;
    if(kind!=='starting'&&!continuation)KeyMindSound.stop();
    audition=null;soundReply='';
    warning='';moved=null;
    startIds=displayed().map(p=>p.id);
    lastColumns=startIds;
    phase=kind;
    beforeTurn=turnState();
    return state.begin();
  }
  // 明确型号仍需命中目录，模型只能提出位置指代。
  function namedChoice(text,list){
    const normalized=text.replace(/[，。\s]/g,'').toLowerCase();
    const prefix=['选定','就选','我要','我选','选'].find(word=>normalized.startsWith(word));
    if(!prefix)return;
    const target=normalized.slice(prefix.length);
    return list.find(p=>[p.id,p.name].some(name=>target===name.replace(/\s/g,'').toLowerCase()));
  }
  function localCommand(text){
    const clean=text.replace(/[\s，,。！!]/g,'');
    return /^(?:取消本轮|取消这一轮|撤销上一步|撤回上一步|重新开始|恢复默认|清空条件|重置筛选条件)$/.test(clean) ||
      /^(?:就选|选定|选|我要|我选)(?:左边?|右边?|第一|第二)(?:这款|那款|款|个)?$/.test(clean) ||
      namedChoice(text,products);
  }
  function operate(action,mark,text='',namedId=null){
    const {command,target}=action, pair=KeyMindFlow.positions(mark,target,text);
    const now=snapshot();
    if(command==='finish'){
      if(recorder)stopSource();
      commandReply='语音已结束。';return;
    }
    const current=KeyMindFlow.positions(now,target,text);
    const changed=KeyMindGuide.changed(pair,current,target,id=>get(id).name);
    if((mark.revision!==now.revision&&!(command==='lookup'&&action.actions.length&&!inline))||changed&&['select','remove','add','value','explain','fact'].includes(command)){
      commandReply=changed||'页面已经变化，请重新确认你指的商品。';return;
    }
    if(command==='fact'){
      commandReply=KeyMindFlow.productFact((target==='this'&&mark.visibleIds||pair).map(get),
        target,action.topic,get(selected),mark.context);
      return;
    }
    if(command==='recall'){
      commandReply=KeyMindFlow.recall(action.topic,{tags:chips(state.current),comparing,
        selected:get(selected)?.name,picks:state.picks.map(id=>get(id).name)});
      return;
    }
    if(command==='lookup'){
      const card=KeyMindKnowledge.cards.find(c=>c.id===action.topic);
      commandReply=card?[card.summary,card.body,'资料来源 · '+card.source].join('\n'):'没有找到可靠的解释。';
      if(action.actions?.length){batch=0;comparing=false;}
      return;
    }
    if(command==='explain'){
      commandReply=KeyMindGuide.explain(mark.context,KeyMindKnowledge);return;
    }
    if(mark.visibleIds?.length>2&&(target==='both'||(['value','compare'].includes(command)&&state.picks.length<2))){
      commandReply='这里有好几款。你想比哪两把？可以先把它们加入对比。';return;
    }
    if(command==='value'||command==='compare'&&state.picks.length<2){
      const ids=state.picks.length===2&&(!pair.length||mark.visibleIds?.length>2)?state.picks:pair;
      commandReply=KeyMindGuide.compare(ids.map(get),action.use);
      lastValue=ids.length===2;return;
    }
    if(inline&&mark.other&&['add','remove','clear','compare','swap'].includes(command)){
      commandReply='对比栏里还有配件。请先确认是否清空原来的选择。';return;
    }
    if(command==='cancel'){cancel();return;}
    if(command==='reset'){
      operation={command};state.patch(KeyMindEngine.initial());batch=0;comparing=false;commandReply='已清空筛选条件。';return;
    }
    if(command==='undo'){
      commandReply=state.undo()?'已撤销上一步。':'还没有可以撤销的条件。';return;
    }
    if(command==='next'){
      if(inline){
        if(now.pages<=1){commandReply='没有更多符合条件的键盘。';return;}
        operation={command};
        commandReply=now.page+1===now.pages?'已经看完，回到第一页。':'已换到第 '+(now.page+2)+' 页，筛选条件保持不变。';
        return;
      }
      comparing=false;operation={command};
      batch=batch+2<state.matches.length?batch+2:0;
      commandReply=state.matches.length<=2?'没有更多符合条件的键盘。':batch?'换了一批，筛选条件保持不变。':'已经看完，回到第一组。';
      return;
    }
    const result=KeyMindControl.apply({pair,picks:state.picks,selected,comparing,namedId},action,id=>get(id).name);
    if(result.picks)state.picks=result.picks;
    if(result.selected)selected=result.selected;
    if(result.comparing!==undefined)comparing=result.comparing;
    operation={picks:result.picks,command:result.selected&&command==='select'?'select':
      result.comparing!==undefined&&['back','swap','compare'].includes(command)?command:null};
    commandReply=result.notice;
    if(comparing&&state.picks.length===2&&['compare','swap'].includes(command)){
      commandReply=KeyMindGuide.compare(state.picks.map(get));lastValue=true;
    }
  }
  function describeDraft(draft){
    const criteria={...state.current,...draft.patch};
    const candidate=draft.candidate;
    if(candidate)criteria[candidate.field]=null;
    const matches=c=>inline?KeyMindStore.previewMatches(c):KeyMindEngine.rank(products,c);
    const tags=chips(criteria).map(([key,s])=>key==='wireless'&&criteria.wireless==='wiredOnly'?'纯有线':s).join('、');
    const list=matches(criteria);
    const lead=(tags||'当前条件')+(list.length?'，共 '+list.length+' 款。':'，暂时没有匹配的键盘。');
    if(!candidate)return lead+'要按这些条件筛选吗？';
    const {field,heard,term}=candidate;
    const label=field==='quiet'?'轴体':'数字区';
    const note=list.length?'其中 '+matches({...criteria,[field]:true}).length+' 款'+(field==='quiet'?'标了静音轴':'带独立数字区')+'。':'';
    const names=list.length?'\n'+(list.length>6?'前 6 款':'初选')+' · '+list.slice(0,6).map(p=>p.name).join('、'):'';
    return lead+note+'你说的“'+heard+'”是指'+term+'吗？\n确认后才筛选。也可以说“不限定'+label+'”。'+names;
  }
  async function understand(round,segment,spoken){
    // 后一句先到时合并尚未解释的文字。已完成的条件通过 current 传递。
    const prior=understanding;
    const text=prior ? prior.text+'，'+segment.text : segment.text;
    const id=prior?.id??segment.id;
    const current=prior?.current??state.current;
    const last=dialogue.at(-1);
    const previous=state.entries.findLast(e=>e.final);
    const question=previous?.interpretation?.question;
    const followup=question&&!previous.interpretation.failed&&!previous.interpretation.dismissed&&!previous.interpretation.draft ? {text:previous.text,answer:question} :
      !previous&&last?.clarify ? last : null;
    // 追问会回滚整句，原话中的明确条件（如预算）尚未进入 current。
    const clarify=followup ?
      '上次用户要求尚未生效，请将两次输入合并后一次性提取所有条件。原话：'+followup.text.slice(0,760)+'。助手问：'+followup.answer : '';
    stopUnderstanding();
    const mark=segment.mark||snapshot();
    const context=KeyMindFlow.context(mark,state.picks,selected,KeyMindFlow.intent(previous)||last?.kind);
    const job=understanding={id,text,current,controller:new AbortController(),finish:prior?.finish};
    state.segment(round,{id,text,interpretation:{actions:[]}});
    if($('dialog').open&&['all','detail','clarify'].includes(dialogView))$('dialog').close();
    KeyMindSound.stop();
    render();scrollLatest();
    let interpretation;
    const probe=KeyMindFlow.probe(text);
    try{
      const response=await fetch('/api/intent',{
        method:'POST',headers:{'Content-Type':'application/json','X-KeyMind-Mode':'deepseek'},
        body:JSON.stringify({text:probe?.text||text,current,clarify:probe?'':clarify,spoken,context,hasSelected:!!selected,comparing:lastValue||comparing}),credentials:'omit',redirect:'error',
        signal:AbortSignal.any([job.controller.signal,AbortSignal.timeout(15000)])
      });
      if(!response.ok)throw Error();
      interpretation=KeyMindFlow.verifyWired(text,KeyMindGuide.verify(text,await response.json()));
      if(!interpretation?.question&&!Array.isArray(interpretation?.actions))throw Error();
      if(probe){
        interpretation=KeyMindFlow.probeResult(probe,interpretation,current,mark.revision);
        if(interpretation.draft){
          // 单次开麦可能先收到预算再收到疑词。保存同一轮已经核实的增量，避免追问回滚时丢失。
          const delta=Object.fromEntries(Object.entries(current).filter(([k,v])=>v!==state.base[k]));
          interpretation.draft.patch={...delta,...interpretation.draft.patch};
          interpretation.question=describeDraft(interpretation.draft);
        }
      }
      if(interpretation.question){
        interpretation.question=interpretation.question.replace(/\b(numpad|wireless|layout|quiet|preferences)\b/gi,
          key=>({numpad:'数字区',wireless:'无线',layout:'配列',quiet:'静音轴',preferences:'排序偏好'})[key.toLowerCase()]);
      }
    }catch{
      interpretation={question:'DeepSeek 未能确认要求，已保留原条件。请重新输入或使用快捷条件。',failed:true};
    }
    if(understanding!==job||!state.active||state.round!==round)return;
    understanding=null;
    if(inline&&mark.revision!==snapshot().revision&&(!interpretation.command||interpretation.command==='lookup'))
      interpretation={question:'页面已经变化，原来的要求没有应用。请再说一次。',failed:true};
    state.segment(round,{id,text,final:true,interpretation});
    if(interpretation.command){
      operate(interpretation,mark,text);
      if(!state.active)return;
      if(interpretation.command==='finish'&&spoken){commit(round);return;}
    }else if(interpretation.actions?.length){batch=0;comparing=false;lastValue=false;}
    refreshLive(text);
    if(job.finish)commit(round);
  }
  function receive(round,segment,spoken=false,freeText=false){
    if(!state.active||round!==state.round)return;
    warning='';commandReply='';
    const command=KeyMindAudition.command(segment.text,spoken);
    if(segment.text&&soundReply){KeyMindSound.stop();soundReply='';}
    if(command==='stop'){KeyMindSound.stop();}
    if(segment.final)audition=command;
    const clean=segment.text.replace(/[。，！!\s]/g,'');
    if(device.assistant&&segment.final&&(spoken||freeText)){
      const draft=pendingDraft;
      pendingDraft=null;
      let confirmation=KeyMindFlow.confirmDraft(segment.text,draft,snapshot().revision,spoken);
      if(confirmation?.actions&&spoken&&segment.mark?.prompt!==draft){
        confirmation={question:'刚才的预览还没显示，筛选没变。请看一下再确认。',draft};
      }
      if(confirmation?.actions&&performance.now()>draft.expires){
        confirmation={question:'这次预览已过期，原来的筛选没变。',dismissed:true};
      }
      if(confirmation){
        state.segment(round,{...segment,interpretation:confirmation});
        if(confirmation.actions){batch=0;comparing=false;lastValue=false;}
        refreshLive(segment.text);
        return;
      }
      const finish=spoken&&['结束语音','停止录音','结束录音','关麦','说完了'].includes(clean);
      const add=['加','加上','加一下'].includes(clean);
      const named=(inline||continuous)&&namedChoice(segment.text,products);
      if(finish||add||named){
        const interpretation=finish?{command:'finish'}:named?{command:'select',target:'named'}:{command:'add',target:'selected'};
        state.segment(round,{...segment,interpretation});
        operate(interpretation,segment.mark||snapshot(),segment.text,named?.id);
        if(finish)commit(round);else refreshLive(segment.text);
        return;
      }
    }
    const knowledge=command?null:device.assistant&&(spoken||freeText)?
      KeyMindFlow.localCard(segment.text,KeyMindKnowledge):KeyMindKnowledge.answer(segment.text);
    if(device.assistant&&(spoken||freeText)&&segment.final&&!command&&!knowledge&&
      (inline||spoken||!localCommand(segment.text))){
      return understand(round,segment,spoken);
    }
    state.segment(round,{...segment,knowledge});
    if(state.control==='cancel'){cancel();return;}
    if(state.control==='reset'){stopUnderstanding();state.patch(KeyMindEngine.initial());}
    refreshLive(segment.text);
  }
  function commit(round){
    if(!state.active||round!==state.round)return;
    if(understanding){
      understanding.finish=true;phase='stopping';render();return;
    }
    if(search.current||failure){
      deferredRound=round;phase='stopping';render();return;
    }
    const query=state.text, issue=state.question||state.pending, choice=state.question?null:state.choice;
    const list=state.matches;
    const fact=state.entries.at(-1)?.knowledge;
    const interpretation=state.entries.at(-1)?.interpretation;
    const named=!inline&&!continuous&&namedChoice(query,list);
    let chosen=named?.id, ask;
    if(named)state.choice=named.id;
    if(choice==='left'||choice==='right'){
      const side=choice==='left'?0:1;
      const oldId=startIds[side], now=displayed()[side]?.id;
      if(moved) ask=moved;
      else if(oldId&&now&&oldId!==now) ask=[oldId,now];
      else chosen=now;
    } else if(choice&&list.some(p=>p.id===choice))chosen=choice;
    if(ask||!chosen)state.choice=null;
    const entries=state.entries;
    const kind=KeyMindFlow.intent(entries.at(-1))||(chosen?'select':'');
    const combined=kind==='lookup'&&!!interpretation?.actions?.length;
    const stage=interpretation?.draft?'预览 · 等你确认':interpretation?.dismissed?'筛选未变':KeyMindFlow.stage(kind,combined);
    const submitted=state.finish(round);
    if(interpretation?.draft){
      pendingDraft=interpretation.draft;
      pendingDraft.expires??=performance.now()+120000;
      if(!inline)pendingDraft.revision=state.revision;
    }
    if(inline&&(submitted||operation)){
      KeyMindStore.update({...operation,criteria:submitted?state.current:null,selected});
      // 手选可能填入第一格空位。历史、下轮指代和录音复盘均以实际槽位为准。
      const view=KeyMindStore.snapshot();
      state.picks=view.picks;selected=view.selected;comparing=view.compare;
      operation=null;
    }
    if(chosen)selected=chosen;
    beforeVoice=null;
    phase='idle';lastText=query;warning=fact||named||soundReply||commandReply?'':issue||'';
    if(interpretation?.draft){commandReply=interpretation.question;warning='';}
    if(!submitted&&!warning&&!ask&&!choice&&!fact&&!named&&!soundReply&&!commandReply) warning=query?'当前条件没有变化。':'没有听到有效要求，可以再试一次。';
    if(choice&&!ask&&!chosen)warning='请说出当前候选中的具体型号。';
    if(query){
      const pair=displayed();
      if(submitted)state.history.at(-1).shown=pair.map(p=>p.id);
      const afterCount=inline?KeyMindStore.snapshot().total:state.matches.length;
      if(combined&&submitted)commandReply='筛选后有 '+afterCount+' 款。'+commandReply;
      const answer=commandReply||soundReply||(fact?[fact.summary,fact.body,'资料来源 · '+fact.source].join('\n'):warning);
      const summary=answer||(chosen?'已选中'+get(chosen).name+'。':
        inline&&submitted&&afterCount!==state.matches.length?'在当前搜索结果中，有 '+afterCount+' 款符合要求。':
          describe(state.matches,chips(state.current)));
      dialogue.push({text:query,answer,summary,kind,stage,showPair:!!commandReply&&!['lookup','explain','recall','fact'].includes(kind),
        clarify:!!interpretation?.question&&!interpretation.failed&&!interpretation.draft&&!interpretation.dismissed});
      remember();
      if(journal&&recordingEnabled()&&conversationId){
        // 先确认问答，再关联本地片段。存储异常不影响页面操作或继续录音。
        const after=turnState();
        const detail={conversationId,entries,summary,stage,beforeCount:beforeTurn.count,afterCount,round:dialogue.length,
          conditionsChanged:beforeTurn.conditions!==after.conditions,operationApplied:beforeTurn.operation!==after.operation,
          page:inline?'store':'assistant'};
        const journalForTurn=journal;
        Promise.resolve().then(()=>journalForTurn.commit(detail)).catch(()=>toast('录音未能保存，本轮操作已完成。'));
      }
    }
    if(!continuous)journal=null;
    render();scrollLatest();
    if(inline)return;
    if(ask)showDialog('clarify',ask);
    else if(chosen)choose(chosen);

  }
  function toText(message=''){
    // 手动改过的标签或撤销过的动作优先，后续文字只补充当前条件。
    const supplement=state.active && state.entries.some(e=>e.change||e.skip.size||e.back);
    const text=supplement?understanding?.text||'':state.active?state.text:'';
    invalidate();stopSource();journal=null;
    if(inline){
      state.cancel();phase='idle';warning=message;render();return;
    }
    if(!state.active)begin('editing');
    phase='editing';typingBase=supplement?'':text;warning=message;
    document.querySelector('label[for="text"]').textContent=supplement?'继续补充或修改当前条件':'输入你的选购要求';
    $('text').value=text;render();$('text').focus();scrollLatest();
  }
  let lastSpeechId=-1;
  // 一段识别失败不能撤销前面已经定稿、正在理解的那一句。
  async function speechFailed(key,message){
    if(key!==token)return;
    if(continuous){
      phase='stopping';render();
      await speechQueue;
    }
    if(key===token)toText(message);
  }
  function listenSegment(seg,key,round){
    if(!device.assistant)return receive(round,seg,true);
    // 同一段录音中的选款、指代和加对比必须按顺序执行，不能被后一句覆盖。
    if(!seg.final||seg.id<=lastSpeechId)return;
    lastSpeechId=seg.id;
    const mark=voiceMark||snapshot();voiceMark=null;
    speechQueue=speechQueue.then(async()=>{
      if(key!==token||!state.active)return;
      const r=state.round;
      if(inline&&continuous){syncStore();beforeTurn=turnState();}
      await receive(r,{...seg,mark},true);
      if(key!==token||!continuous||!state.active)return;
      const stopping=phase==='stopping';
      commit(r);
      if(state.active)return;
      begin(stopping?'stopping':'live',true);
      beforeVoice={picks:[...state.picks],selected,comparing,batch};
      render();
    }).catch(()=>{if(key===token)toText('语音操作未完成，请核对当前条件。');});
  }
  async function microphone(limit=false){
    if(phase!=='idle'){
      if(phase==='live'){
        const round=state.round, key=token;
        phase='stopping';render();
        try { await recorder.finish();await speechQueue; }
        catch(e){await speechFailed(key,e.message);return;}
        if(key!==token)return;
        if(limit===true){
          toText(state.text?'本轮录音已到时，文字已保留。请核对后发送，或下次使用连续语音。':'录音已到时，没听清你的要求。可以重新说或直接打字。');
          return;
        }
        const silent=continuous&&!state.text;
        recorder=null;controller=null;token++;continuous=false;
        if(silent){journal=null;state.cancel();beforeVoice=null;phase='idle';render();return;}
        commit(round);
      }else if(['playing','paused'].includes(phase)){
        stopSource();commit(state.round);
      }
      return;
    }
    lastSpeechId=-1;
    journal=recordingEnabled()?KeyMindJournal.begin({temporary,onError:message=>toast(message)}):null;
    const round=begin('starting'), key=++token;
    beforeVoice={picks:[...state.picks],selected,comparing,batch};
    speechQueue=Promise.resolve();
    controller=new AbortController();render();
    try{
      const previews=continuous&&device.assistant&&$(inline?'storePreview':'assistantPreview').checked;
      const capture=await KeyMindSpeech.start({
        signal:controller.signal,
        onPreview:previews?text=>{if(key===token)KeyMindStore.preview(text);}:undefined,
        onClip:journal?.onClip,continuous,onLimit:()=>{if(key===token)microphone(true);},
        onResult:seg=>{if(key===token)listenSegment(seg,key,round);},
        onLevel:n=>{
          if(key!==token)return;
          if(n>.045&&!voiceMark)voiceMark=snapshot();
          if(inline)KeyMindStore.level(n);
          $('mic').style.scale=String(1+Math.min(.1,n*.13));
        },
        onError:message=>speechFailed(key,message)
      });
      if(key!==token){capture.cancel();return;}
      recorder=capture;phase='live';render();
    }catch(error){if(key===token)toText(error.message);}
  }
  function example(text){
    const auto=phase==='idle';
    if(phase==='editing') {
      $('text').value+=($('text').value?'，':'')+text;$('text').focus();return;
    }
    if(phase==='playing'){clearTimeout(timer);phase='paused';}
    const round=auto?begin('quick'):state.round;
    const id=state.entries.reduce((n,e)=>Math.max(n,(e.id??-1)+1),0);
    receive(round,{id,text,final:true});
    if(auto)commit(round);
  }
  function replay(){
    const round=begin('playing'), key=++token;
    state.patch(KeyMindEngine.initial());
    let i=0;
    function step(){
      if(key!==token||phase!=='playing')return;
      receive(round,{id:i,text:phrases[i],final:true});
      if(++i<4) timer=setTimeout(step,1700);
      else {phase='paused';render();}
    }
    step();
  }
  function remove(k){
    comparing=false;batch=0;commandReply='';
    const chipsBefore=chips(state.current);
    if(phase==='playing'){clearTimeout(timer);phase='paused';}
    if(k.startsWith('pref-')){
      const name=k.slice(5);
      state.patch({preferences:state.current.preferences.filter(p=>p!==name),
        equalPriorityGroups:state.current.equalPriorityGroups.map(g=>g.filter(p=>p!==name)).filter(g=>g.length>1)});
    }else state.patch({[k]:null});
    warning='';
    if(!state.active){
      const name=chipsBefore.find(([key])=>key===k)?.[1]||'该条件';
      dialogue.push({text:'移除「'+name+'」',summary:'重新筛选后有 '+state.matches.length+' 款。'});
      remember();lastText='移除'+name;
    }
    refreshLive();
  }
  function choose(id){
    if(!get(id))return;
    if(state.active) {toast('请先说完或取消本轮，再选定商品');return;}
    selected=id;remember();render();
    showDialog('chosen',[id]);
  }
  function showDialog(view,ids=[]){
    dialogView=view;
    const rows=ids.map(get).filter(Boolean);
    let title='',body='';
    if(view==='replace'){
      title='要替换原来的手选吗？';
      body='<p>原手选　'+esc(entry.prior.filter(Boolean).join(' / '))+'</p><p>新对比　'+esc(rows.map(p=>p.name).join(' / '))+'</p>'+
        '<button class="primary" data-confirm-pair>确认替换并对比</button><button class="primary" data-done>保留原选择</button>';
    }else if(view==='all'){
      title='全部候选 · '+state.matches.length+' 款';
      body='<input id="within" placeholder="在当前结果中搜索编号或型号" aria-label="搜索候选"><div id="allRows"></div>';
    }else if(view==='help'){
      title='试用指南';
      body=`<h3>01　先说一个条件</h3><p>点“点击说话”，再说“五百元以内，必须无线”。${esc(device.label)}。这里使用全库虚构键盘和静音轴标签，不下单。</p>
        <h3>02　不必等一轮结束</h3><p>接着说“改到四百五十，取消无线要求”。仅有线的紫藤 98 会重新出现。可以说“撤销上一步”或点条件旁的 ×。</p>
        <h3>03　看两款的取舍</h3><p>说“五百元以内，必须无线，安静和便宜都要”，对照静音轴与低价选择。点击“说完了”确认筛选，点“＋”把想保留的两款加入手选对比。</p>
        <h3>04　试听两款的模拟键音</h3><p>说“听听左边这款”“换右边听听”或“停止试听”。这是按轴体类型合成的示意声音，不能当作同版实录或声级测量。</p>
        <h3>不用麦克风也能试</h3><p>“播放示例”会从不限条件开始逐句回放，点击“取消本轮”可还原。也可以输入文字。进入连续语音后，可说“选左边”“把它加到对比”“右边也加上”“对比一下”“结束语音”。普通对话在本机浏览器保留 90 天。</p>`;
    }else if(view==='conversations'){
      title='对话历史';
      savedRows=temporary?[]:KeyMindHistory.list();
      body='<p>记录在当前浏览器保存 90 天。共用电脑的其他使用者也可能看到，清除本站数据后无法找回。</p>'+
        '<button class="primary" data-private>'+(temporary?'退出临时对话':'开始临时对话')+'</button>'+
        (temporary?'<p>临时对话不会保存，也不会展示普通对话。</p>':savedRows.map((row,i)=>
          '<div class="saved-chat"><strong>'+esc(row.messages[0]?.text||'对话')+'</strong><small>'+esc(new Date(row.updated).toLocaleString('zh-CN'))+' · '+row.messages.length+' 轮</small>'+
          '<button data-resume="'+i+'">查看并继续</button><button data-delete="'+i+'">删除</button></div>').join('')||'<p>暂无对话。只要有问答，没选商品也会保存。</p>');
    }else if(view==='delete'){
      title='删除这条对话？';
      body='<p>将删除本机保存的这条对话、关联录音及筛选条件，无法恢复。手选商品不会改变。</p>'+
        '<button class="primary" data-erase="'+ids[0]+'">确认删除</button> <button data-keep>取消</button>';
    }else if(view==='history'){
      title='选购记录';
      const entries=temporary?[...state.history]:[...priorHistory,...state.history];
      body=entries.length?entries.reverse().map((h,index)=>
        `<div class="history-row"><small>第 ${entries.length-index} 轮 · ${h.ids.length} 款符合要求</small><p>${esc(h.text)}</p>${esc(chips(h.criteria).map(a=>a[1]).join(' · ')||'不限条件')}<br>${(h.shown||h.ids.slice(0,2)).map(id=>get(id).name).join(' / ')||'暂无匹配'}</div>`).join(''):'<p>确认一轮筛选后，就能在这里回看。模拟回放和语音预览在确认前不会写入记录。</p>';
      if(selected)body=`<p>已选定 <strong>${get(selected).name}</strong></p>`+body;
    }else if(view==='clarify'){
      title='你指的是哪一款？';
      body='<p>说话时商品位置变了。暂时保留原选择，请点选具体型号或说出型号。</p>'+
        rows.map(p=>`<button class="primary" data-choose="${p.id}">${p.name} · ¥${price(p.priceFen)}</button>`).join('');
    }else if(view==='chosen'){
      title='已选定 '+rows[0].name;
      body=`<p>¥${price(rows[0].priceFen)} · ${rows[0].layout} 配列 · ${rows[0].switchName}。仅记录本页选择，不会产生订单。</p>
        <button class="primary" data-done>继续选购</button>`;
    }else{
      const list=view==='compare'?state.picks.map(get):rows;
      title=view==='compare'?'手选对比 · '+list.length+'/2':'键盘详情';
      body=(view==='compare'?'<p>手选独立保留，筛选变化不会替换这里的键盘。点击勾号可移除。</p>':'')+
        (list.length?`<div class="${list.length===2?'pair':'single'}">${list.map(p=>product(p,false,true)).join('')}</div>`:'<p>点击任意键盘右上角的 ＋ 加入对比。</p>')+
        (list.length===2?`<div class="note">${esc(insight(list))}</div>`:'')+
        (!search.current&&!failure&&list.some(p=>!state.matches.includes(p))?'<p>手选含当前筛选范围外的键盘。</p>':'');
      if(list.length===2&&view==='compare') body+='<button class="primary" data-use-picks>用手选两款打开对比</button>';
      if(list.length<2&&view==='compare') body+='<button data-done class="primary">继续添加键盘</button>';
    }
    $('dialogTitle').textContent=title;
    $('dialogBody').innerHTML=body;
    if(view==='all'){
      const draw=()=>{
        const q=$('within').value.trim().toLowerCase();
        const matches=state.matches.filter(p=>/^k\d+$/.test(q)?p.id.toLowerCase()===q:
          (p.id+p.name+p.switchName+p.layout).toLowerCase().includes(q));
        $('allRows').innerHTML=matches.map(p=>`<button data-detail="${p.id}"><b>${p.name}</b><span>${p.switchName}　¥${p.price}</span></button>`).join('')||'没有符合此关键词的候选';
      };
      $('within').oninput=draw;draw();
    }
    if(!$('dialog').open)$('dialog').showModal();
  }
  agent.addEventListener('click',event=>{
    const button=event.target.closest('button');
    if(!button||button.disabled)return;
    const d=button.dataset;
    if(button.id==='toneToggle'){
      $('palette').hidden=!$('palette').hidden;
      button.setAttribute('aria-expanded',String(!$('palette').hidden));return;
    }
    if(d.color!==undefined){
      const colors=KeyMindColors.toggle(state.current.colors,d.color);
      batch=0;comparing=false;commandReply=warning='';
      state.patch({colors});
      if(!state.active){
        dialogue.push({text:colors?'只看'+colors.join('、'):'颜色不限',summary:describe(state.matches,chips(state.current))});
        remember();
      }
      refreshLive();return;
    }
    if(d.private!==undefined){
      $('dialog').close();entry.direct=false;fresh();temporary=!temporary;render();scrollLatest();return;
    }
    if(d.delete!==undefined){showDialog('delete',[d.delete]);return;}
    if(d.keep!==undefined){showDialog('conversations');return;}
    if(d.erase!==undefined){
      const row=savedRows[Number(d.erase)];
      if(!KeyMindHistory.remove(row.id)){toast('当前浏览器禁止删除，请检查存储权限。');return;}
      if(conversationId===row.id){fresh();render();}
      if(window.KeyMindJournal)KeyMindJournal.remove(row.id).then(ok=>{
        if(!ok)toast('对话已删除，但录音未清除。请打开录音诊断重试。');
      });
      priorHistory=priorHistory.filter(h=>h.conversationId!==row.id);
      showDialog('conversations');return;
    }
    if(d.resume!==undefined){
      const row=savedRows[Number(d.resume)];
      $('dialog').close();entry.direct=false;fresh();
      conversationId=row.id;
      dialogue=row.messages.map(m=>({...m,answer:typeof m.answer==='string'?m.answer:'',clarify:m.clarify===true}));
      state.set(KeyMindHistory.conditions(row.criteria));state.base=state.current;
      state.picks=Array.isArray(row.picks)?[...new Set(row.picks.filter(id=>get(id)))].slice(0,2):[];
      selected=get(row.selected)?row.selected:null;
      lastText=dialogue.at(-1)?.text||'';
      render();scrollLatest();return;
    }
    if(button.id==='retrySearch'){failure=false;refreshLive(lastSegment);return;}
    if(d.ask){example(d.ask);return;}
    if(d.confirmPair!==undefined){exitChat(pendingPair);return;}
    if(d.usePicks!==undefined){applyPair(state.picks);return;}
    if(d.pick) {
      if(!state.picks.includes(d.pick)&&state.picks.length===2){showDialog('compare');return;}
      state.toggle(d.pick);if(!state.active)remember();render();
      if($('dialog').open)showDialog(dialogView,[d.pick]);
    }else if(d.choose) {
      if(state.active&&$('dialog').open)$('dialog').close();
      choose(d.choose);
    }else if(d.detail)showDialog('detail',[d.detail]);
    else if(d.example!==undefined)example(phrases[d.example]);
    else if(d.remove)remove(d.remove);
    else if(d.done!==undefined)$('dialog').close();
    else if(d.relax!==undefined){
      const key=chips(state.current)[0]?.[0];
      if(key)remove(key);
    }
  });
  $('mic').onclick=$('speak').onclick=()=>microphone();
  $('handsFree').onclick=()=>{continuous=true;microphone();};
  $('play').onclick=replay;
  $('undo').onclick=()=>{
    if(phase==='playing'){clearTimeout(timer);phase='paused';}
    state.undo();warning='';refreshLive();
  };
  $('cancel').onclick=()=>cancel();
  $('reset').onclick=()=>{
    comparing=false;batch=0;commandReply='';
    state.reset();KeyMindShelf.reset();lastText='';warning='';
    dialogue.push({text:'重置筛选',summary:'已清空筛选，手选保留。',answer:'已清空筛选，手选保留。你可以继续说新的要求。'});
    remember();render();scrollLatest();
  };
  $('type').onclick=()=>phase==='editing'?cancel(false):toText();
  $('typing').onsubmit=e=>{
    e.preventDefault();
    const text=$('text').value.trim();
    if(!text){$('text').focus();return;}
    if(typingBase) {
      state.cancel();
      state.begin();
      moved=null;
    }
    const nextId=state.entries.reduce((n,e)=>Math.max(n,(e.id??-1)+1),0);
    receive(state.round,{id:nextId,text,final:true},false,true);
    if(!state.active)return;
    $('text').value='';typingBase='';
    commit(state.round);
  };
  $('text').onkeydown=e=>{
    if(e.key==='Enter'&&!e.shiftKey&&!e.isComposing){e.preventDefault();$('typing').requestSubmit();}
  };
  for(const id of ['compare','history','help','conversations'])$(id).onclick=()=>showDialog(id);
  $('close').onclick=()=>$('dialog').close();
  $('dialog').onclick=e=>{if(e.target===$('dialog'))$('dialog').close();};
  document.addEventListener('keydown',e=>{
    if(e.key==='Escape'&&!$('dialog').open&&!agent.hidden){
      if(state.active)cancel();else exitChat();
    }
  });
  function applyPair(ids){
    if(state.active||ids.length!==2)return;
    pendingPair=[...ids];
    if(entry.prior.some((name,i)=>name&&!pendingPair.includes(entry.picks[i]))){
      showDialog('replace',ids);return;
    }
    const fixed=entry.picks.findIndex(id=>id&&ids.includes(id));
    if(fixed>=0&&entry.picks[fixed]!==pendingPair[fixed])pendingPair.reverse();
    exitChat(pendingPair);
  }
  function exitChat(ids){
    if(!entry)return;
    KeyMindSound.stop();
    invalidate();stopSource();state.cancel();
    if($('dialog').open)$('dialog').close();
    $('text').value='';phase='idle';agent.hidden=true;$('store').hidden=false;
    if(device.assistant)KeyMindStore.status({text:'',notice:'',live:false,busy:false,temporary,recordingEnabled:recordingEnabled()});
    journal=null;
    const done=entry.done;entry=null;
    done(ids);
  }
  function fresh(){
    pendingDraft=null;
    invalidate();stopSource();
    KeyMindSound.stop();audition=null;soundReply='';
    KeyMindShelf.reset();
    if(!temporary)priorHistory.push(...state.history);
    lastValue=false;operation=null;journal=null;
    beforeVoice=null;commandReply='';batch=0;comparing=false;conversationId=null;
    $('palette').hidden=true;$('toneToggle').setAttribute('aria-expanded','false');
    state=new KeyMindSession(products);state.picks=entry.picks.filter(Boolean);
    previousCards=lastResults=lastText=warning=typingBase='';selected=null;moved=null;
    try{search.warm();}catch{search.stop();}
    phase='idle';dialogue=[];$('text').value='';$('toast').hidden=true;
  }
  function prepareInline(){
    if(!agent.hidden||phase!=='idle'||!device.assistant)return false;
    if(!inline){
      inline=true;entry={picks:[],prior:[],direct:false};fresh();
    }
    syncStore();return true;
  }
  $('journal').onclick=openJournal;
  window.addEventListener('keymind-journal-change',()=>{
    if(device.assistant)KeyMindStore.enable(device.mode!=='unavailable',recordingEnabled());
    render();
  });
  window.KeyMindChat={
    journal:openJournal,
    dismiss(){pendingDraft=null;},
    ask(text){
      if(!prepareInline())return;
      const round=begin('quick');
      receive(round,{id:0,text,final:true},false,true);
      commit(round);
    },
    talk(){
      if(inline&&phase==='live'){microphone();return;}
      if(prepareInline()){continuous=true;microphone();}
    },
    stop(){if(inline)cancel(false);},
    open(info){
      if(inline){
        cancel(false);
        KeyMindStore.status({text:'',notice:'',live:false,busy:false,temporary,recordingEnabled:recordingEnabled()});
      }
      inline=false;entry=info;fresh();
      if(entry.criteria&&!temporary)state.patch(entry.criteria);
      $('store').hidden=true;agent.hidden=false;
      $('backStore').querySelector('span').textContent='返回'+entry.tab;
      render();scrollLatest();
    },
    close:()=>{if(inline){cancel(false);inline=false;entry=null;}else exitChat();}
  };
  $('more').onclick=()=>showDialog('all');
  $('applyPair').onclick=()=>applyPair(displayed().map(p=>p.id));
  $('backStore').onclick=()=>exitChat();
  $('newChat').onclick=()=>{entry.direct=false;fresh();render();};
  window.addEventListener('pagehide',()=>{if(state.active)cancel(false);});
  render();
  KeyMindSpeech.info().then(info=>{
    device={...info,ready:true};
    if(device.assistant){
      KeyMindStore.enable(device.mode!=='unavailable',recordingEnabled());
      window.KeyMindJournal?.prune().catch(()=>{});
    }
    render();
  });
})();
