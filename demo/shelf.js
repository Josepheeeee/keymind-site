// 实时候选只读商品目录。全量排序期间，先用同一套硬条件校验可展示的小批样本。
(() => {
  const $=id=>document.getElementById(id);
  const size=8;
  let prior, revision, changed, ordered, gain, offset, currentKey, lastPicks;
  function reset(){
    prior=new Set(KeyMindCatalog.map(item=>item.id));
    revision=-1;changed='';ordered=[];gain=new Set();offset=0;currentKey='';lastPicks=[];
    $('liveShelf').hidden=true;
  }
  // 小图按配色和配列绘制。高精度示意图只在双列与详情中加载。
  function thumbnail(p){
    const width=p.numpad?170:140;
    const w=width-8;
    const dark=parseInt(p.color.slice(1,3),16)<100;
    const key=dark?'#445260':'#fffef9';
    const svg=`<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 178 80">
      <defs><pattern id="a" width="8" height="8" patternUnits="userSpaceOnUse" x="4" y="4"><rect x=".3" y=".2" width="7" height="7" rx="1.1" fill="${key}"/><rect x="3" y="2" width="1.7" height="1" fill="${p.color}"/></pattern></defs>
      <g transform="translate(${(178-width)/2} 12)"><rect y="3" width="${width}" height="55" rx="5" fill="#253930" opacity=".45"/>
      <rect width="${width}" height="55" rx="5" fill="${p.color}"/><rect x="4" y="4" width="${w}" height="48" fill="url(#a)"/>
      <g fill="${p.color}"><rect x="4" y="36" width="20" height="7"/><rect x="100" y="28" width="15" height="7"/><rect x="4" y="4" width="7" height="7"/>
      <rect x="36" y="44" width="48" height="7" fill="${key}"/>${p.numpad?'<rect x="134" y="4" width="4" height="48"/>':''}</g></g></svg>`;
    return '<img alt="" class="keyboard-image" width="178" height="80" src="data:image/svg+xml;charset=utf-8,'+encodeURIComponent(svg)+'">';
  }
  function draw(page){
    offset=page;
    const list=$('liveList');
    const view=ordered.slice(page,page+size);
    const key=JSON.stringify([page,view.map(p=>[p.id,gain.has(p.id)]),ordered.length]);
    if(key!==currentKey){
      currentKey=key;
      const more=page+size<ordered.length;
      list.innerHTML=view.map(p=>`<article class="live-item" data-sku="${p.id}">
        <button data-detail="${p.id}">${thumbnail(p)}
          <span><strong>${p.name}</strong><small>${p.wireless?'支持无线':'仅有线'} · ${p.layout}</small>
          <b>¥${p.price}</b>${gain.has(p.id)?'<em>新入选</em>':''}</span></button>
        <button data-pick="${p.id}" title="手选对比"></button></article>`).join('')+
        (more||page?'<button id="nextLive">'+(more?'查看更多候选':'回到前八款')+'</button>':'');
      list.scrollTop=0;
      if($('nextLive'))$('nextLive').onclick=()=>draw(more?page+size:0);
    }
    list.querySelectorAll('[data-pick]').forEach(btn=>{
      const checked=lastPicks.includes(btn.dataset.pick);
      btn.setAttribute('aria-pressed',checked);
      btn.textContent=checked?'✓':'＋';
      btn.setAttribute('aria-label',(checked?'从手选中移除':'加入手选')+btn.dataset.pick);
    });
  }
  function preview(rows){
    gain=new Set(rows.filter(p=>!prior.has(p.id)).map(p=>p.id));
    ordered=gain.size?[...rows.filter(p=>gain.has(p.id)),...rows.filter(p=>!gain.has(p.id))]:rows;
  }
  function update(session,waiting,failed,visible){
    $('liveShelf').hidden=!visible;
    if(!visible){
      if(revision!==-1)reset();
      return;
    }
    const key=session.revision+'/'+(failed?'error':waiting?'waiting':'ready');
    if(changed===key&&lastPicks.join()===session.picks.join())return;
    const updateRows=changed!==key;
    lastPicks=[...session.picks];
    changed=key;
    if(updateRows){
      if(waiting){
        const subset=KeyMindCatalog.slice(0,64).filter(p=>KeyMindEngine.eligible(p,session.current));
        preview(subset.slice(0,size));
        $('liveTotal').textContent=failed?'待重试':'筛选中';
        $('liveSummary').textContent=failed?'全库筛选失败，请重试':ordered.length?'先看符合条件的样本，正在查全库':'正在检索全库，请继续说';
        if(failed)ordered=[];
      }else{
        const rows=session.matches;
        const oldCount=prior.size;
        preview(rows);
        const removed=oldCount-rows.length+gain.size;
        $('liveTotal').textContent=rows.length+' 款';
        $('liveSummary').textContent=!rows.length?'暂无符合条件的键盘':
          gain.size?'新增 '+gain.size+' 款 · 优先展示新入选':
          removed>0?'已筛去 '+removed+' 款 · 按当前要求展示':'已按当前要求更新';
        prior=new Set(rows.map(p=>p.id));
      }
    }
    draw(revision!==session.revision||updateRows?0:offset);
    revision=session.revision;
  }
  reset();
  window.KeyMindShelf={reset, update};
})();
