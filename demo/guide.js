// 页面只给出可见的商品和当前参数。价格、知识来源和实际操作始终由站内代码核对。
(function(root){
  // 缺失协议证据时，禁止将要求降级为普通无线。
  function verify(text,output){
    const phrase=text.normalize('NFKC').toLowerCase();
    if(output.actions?.some(change=>change.wireless==='must')&&
       ['蓝牙','bluetooth','2.4g'].some(term=>phrase.includes(term))){
      return {question:'目前只能确认是否支持无线，不能核实蓝牙或 2.4G。只按无线筛选可以吗？'};
    }
    return output;
  }
  function compare(items,use='general'){
    if(items.length!==2)return '要比较哪两款？请先把它们加入对比。';
    if(!items.every(p=>Number.isSafeInteger(p?.priceFen)&&p.priceFen>0&&!p.priceExpired&&(p.priceUnit??'把')==='把'))
      return '还缺同一计价方式的价格，暂时算不出差价。';
    const [a,b]=[...items].sort((a,b)=>a.priceFen-b.priceFen);
    const diff=(b.priceFen-a.priceFen)/100;
    const cost=diff?b.name+' 比 '+a.name+' 贵 '+diff+' 元。':a.name+' 和 '+b.name+' 价格相同。';
    const pad=a.numpad!==b.numpad?(a.numpad?a:b):null;
    const link=a.wireless===b.wireless?(a.wireless?'两款都能无线连接。':'两款都只支持有线。'):
      '只有 '+(a.wireless?a:b).name+' 支持无线。';
    let advice='';
    if(pad){
      advice='只有 '+pad.name+' 带独立数字区。';
      if(use==='numbers')advice+='经常录数字，选它更方便。';
      else if(pad===b&&diff)advice+=use==='typing'?'你很少输数字，没必要为数字区多花钱。':'经常录数字才值得为这个功能加钱。';
    }else if(a.switchName!==b.switchName)advice=a.name+' 用'+a.switchName+'，'+b.name+' 用'+b.switchName+'。';
    return cost+advice+'\n'+link+'\n价格依据 · '+a.name+' '+a.priceFen/100+' 元，'+b.name+' '+b.priceFen/100+' 元，均为本页示例报价。';
  }
  function explain(context,knowledge){
    const {name,term,field}=context||{};
    if(!term)return '你想了解哪个参数？可以直接说名称，或先点一下参数。';
    const card=knowledge.answer(term)||knowledge.answer(field||'');
    if(!card)return '还没有“'+term+'”的可靠说明。可以再说一下想了解哪个参数吗？';
    const intro=term==='dB'?'':name?name+' 的'+(field||'参数')+'是'+term+'。':'';
    const feel=term==='静音线性轴'?'按下去比较顺，静音结构能减轻撞击声。':term==='静音段落轴'?'按下去能感觉到一段阻力，静音结构能减轻撞击声。':'';
    return intro+(feel?' '+feel+'没有整机实测，没法保证办公室里听不到。':card.summary)+'\n'+card.body+'\n资料来源 · '+card.source;
  }
  function changed(oldIds,now,target,label){
    if(oldIds.join()===now.join())return '';
    const i=target==='right'?1:0;
    const names=[...new Set([oldIds[i],now[i]].filter(Boolean).map(label))];
    return names.length===2?'商品位置变了。你要的是 '+names.join(' 还是 ')+'？':'商品列表变了，请再说一次型号。';
  }
  if(typeof module==='object'){module.exports={verify,compare,changed,explain};return;}
  let focus=null;
  function track(e){
    const el=e.target.closest('[data-term]');
    if(el)focus=el;
    else if(!e.target.closest('.guide-dock,.composer,.guide-answer,#conversations'))focus=null;
  }
  document.addEventListener('focusin',track);
  document.addEventListener('click',track,true);
  function context(){
    if(focus?.isConnected&&focus.getClientRects().length){
      const {term,field,model:name}=focus.dataset;
      return {term,field,name};
    }
    const current=document.querySelector('.lib-article h2');
    return current?.getClientRects().length?{term:current.textContent}:null;
  }
  function show(box,text,notice=''){
    const [first,...more]=(text||'').split('\n');
    box.hidden=!first&&!notice;
    box.querySelector('.conclusion').textContent=first;
    box.querySelector('.guidance').textContent=notice;
    const detail=box.querySelector('details');
    detail.hidden=!more.length;
    if(detail.lastElementChild.textContent!==more.join('\n')){
      detail.open=false;detail.lastElementChild.textContent=more.join('\n');
    }
  }
  root.KeyMindGuide={verify,compare,changed,explain,context,show};
})(globalThis);
