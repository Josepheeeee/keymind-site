// 点击和语音试听共用一份播放器。按钮只代表合成示意，不作商品录音或声级证据。
(() => {
  const sound=KeyMindSound;
  const items=new Map(KeyMindCatalog.map(p=>[p.id,p]));
  const waves='<svg aria-hidden="true" viewBox="0 0 18 18" width="16" height="16" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round"><path d="M2 8v2m3.5-5v8M9 2v14m3.5-11v8M16 8v2"/></svg>';
  function label(current){
    return current?'停止试听':'模拟试听';
  }
  function button(p){
    items.set(p.id,p);
    const active=sound.activeId===p.id;
    const ok=sound.supported(p);
    const hint=ok?'按轴体类型合成，非商品实录':'未标明轴体，无法提供模拟键音';
    return `<button type="button" class="audio" data-listen="${p.id}" title="${hint}" aria-label="${p.name} ${ok?label(active):hint}" aria-pressed="${active}" ${ok?'':'disabled'}>${waves}<span>${ok?label(active):'轴体未知'}</span></button>`;
  }
  sound.onChange(()=>{
    document.querySelectorAll('[data-listen]:not([disabled])').forEach(el=>{
      const active=sound.activeId===el.dataset.listen;
      el.setAttribute('aria-pressed',active);
      el.setAttribute('aria-label',items.get(el.dataset.listen).name+' '+label(active));
      el.querySelector('span').textContent=label(active);
    });
  });
  // 只对语音中的完整指令消歧，保留原转写，不把普通对话中的单字替换掉。
  const voiceAliases=new Map([
    ['天天左看这款','听听左边这款'],['天天作遍这款','听听左边这款'],
    ['换又敢听听','换右边听听'],['播放又干的案件声音','播放右边的按键声']
  ]);
  function command(input, spoken=false){
    const raw=input.replace(/[\s，,。！!？?]/g,'');
    const text=spoken?voiceAliases.get(raw)||raw:raw;
    if(/^(?:停止|暂停|关闭|取消|别|不用)(?:播放|听|试听|播放键音|键音|声音|听了|播放声音)$/.test(text))return 'stop';
    if(!/(?:听听|听一下|听下|想听|听一听|试听|试一下声音|键音|按键声|播放|听左|听右|听.{0,8}声音)/.test(text))return null;
    if(/(?:不要|不想|不需要|别听|别播放|不用听)/.test(text))return null;
    const left=/左|第一款|第一个/.test(text);
    const right=/右|第二款|第二个/.test(text);
    return left===right?null:left?'left':'right';
  }
  function play(item){
    if(!item||!sound.supported(item))return;
    sound.play(item).catch(error=>{
      if(error.name==='AbortError')return;
      const message='无法播放模拟键音，请检查浏览器的播放权限。';
      const el=document.getElementById(document.getElementById('assistant').hidden?'notice':'toast');
      el.textContent=message;el.hidden=false;
      setTimeout(()=>{if(el.textContent===message)el.hidden=true;},3000);
    });
  }
  document.addEventListener('click',event=>{
    const btn=event.target.closest('[data-listen]');
    if(!btn||btn.disabled)return;
    if(sound.activeId===btn.dataset.listen)sound.stop();
    else play(items.get(btn.dataset.listen));
  },true);
  document.addEventListener('visibilitychange',()=>{if(document.hidden)sound.stop();});
  document.addEventListener('close',()=>sound.stop(),true);
  window.addEventListener('pagehide',()=>sound.stop());
  window.KeyMindAudition={command,button,play};
})();
