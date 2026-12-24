(() => {
// 键盘与助手共用同一目录，配件沿用交互原稿的虚构样本。
'use strict';
const cats=['键盘','键帽','轴体'];
const glyph=['board','caps','switch'];
const data=[KeyMindCatalog,
 [
 {name:'森野',wash:'#e4eee2',price:169,tag:'自然系',desc:'森系绿白 · 原厂高度',swatches:['#1a5643','#92b39a','#fff7e8','#eda65a'],spec:['自然系 · 绿白','原厂高度','PBT','热升华','145 键 · 基础套','6.25u / 7u','不含','键位图待核实']},
 {name:'日落',wash:'#ffecdf',price:139,tag:'暖色系',desc:'珊瑚橘 · MDA 高度',swatches:['#ce5642','#ff9b6c','#f9dc9a','#fff9ec'],spec:['暖色系 · 珊瑚橘','MDA 高度','PBT','热升华','129 键 · 基础套','6.25u','不含','键位图待核实']},
 {name:'雾蓝',wash:'#e5ecf5',price:209,tag:'冷色系',desc:'雾蓝白 · 原厂高度',swatches:['#193954','#6e99b6','#aacddc','#f3f5ee'],spec:['冷色系 · 雾蓝白','原厂高度','ABS','双色注塑','156 键 · 基础套','6.25u / 7u','不含','键位图待核实']}
 ],
 [
 {name:'薄荷轴',wash:'#def0e9',price:2.8,tag:'轻线性',desc:'线性 · 37 gf · 3.8 mm',force:37,act:1.8,travel:3.8,curve:[[0,23],[.5,27],[1.8,37],[3.8,52]],spec:['线性','37 gf','1.8 mm','3.8 mm','52 gf','五脚','¥28 / 10 颗','暂未核实']},
 {name:'紫藤轴',wash:'#ede7f6',price:3.2,tag:'有段落',desc:'段落 · 46 gf · 4.0 mm',force:46,act:2,travel:4,curve:[[0,26],[.4,37],[.9,55],[1.2,59],[1.5,52],[1.8,43],[2,46],[3,54],[4,62]],spec:['段落','46 gf','2.0 mm','4.0 mm','62 gf','五脚','¥32 / 10 颗','暂未核实']},
 {name:'琥珀轴',wash:'#faecd6',price:2.4,tag:'短行程',desc:'线性 · 42 gf · 3.4 mm',force:42,act:1.4,travel:3.4,curve:[[0,30],[1.4,42],[3.4,60]],spec:['线性','42 gf','1.4 mm','3.4 mm','60 gf','三脚','¥24 / 10 颗','暂未核实']}
 ]
];
const fields=[['配列','轴体','独立数字区','宽 × 深','连接方式','热插拔','键帽','配色','整机声级 dB'],['风格与配色','键帽高度','材质','字符工艺','套件内容','空格键规格','包含键盘','键位覆盖'],['手感','触发压力','触发行程','总行程','触底压力','针脚','包装价','录音配置']];
'use strict';
const $=id=>document.getElementById(id);
const icons={
 board:'<rect x="2" y="5" width="20" height="14" rx="3"/><path d="M6 9h.5m3 0h.5m3 0h.5m3 0h.5M6 12h.5m3 0h.5m3 0h.5m3 0h.5M9 15h6"/>',
 caps:'<path d="M5 4h14l3 13-3 3H5l-3-3L5 4Zm0 0 1 9h12l1-9M6 13l-4 4m16-4 4 4M10 9h4"/>',
 switch:'<path d="m12 3 7 4v5l3 2v3l-10 5-10-5v-3l3-2V7l7-4Zm7 4-7 4-7-4m7 4v6L5 13m7 4 7-4m-7 4v5M9 5l6 3"/>',
 left:'<path d="M20 12H4m6 6-6-6 6-6"/>',
 swap:'<path d="M3 7h17l-4-4M21 17H4l4 4"/>',
 sound:'<path d="M3 10v4M7 6v12M11 3v18m4-14v10m4-8v6m3-4v2"/>',
 check:'<path d="m4 12 5 5L20 6"/>',
 close:'<path d="M6 6l12 12M18 6 6 18"/>',
 arrow:'<path d="m6 9 6 6 6-6"/>'
};
function icon(name,size=17){
 return '<svg aria-hidden="true" width="'+size+'" height="'+size+'" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linejoin="round" stroke-linecap="round">'+icons[name]+'</svg>';
}
const host=$('store');
host.insertAdjacentHTML('afterbegin', `
<header class="review">
 <span class="caption">KeyMind · 内部体验</span>
 <span class="reviewTitle">机械键盘与配件知识库</span>
 <span class="footnote">示例数据 · 仅供内部评审</span>
</header>
<div class="shell">
 <aside>
  <div class="brand"><svg viewBox="0 0 36 36" aria-hidden="true"><rect width="36" height="36" fill="#006d5b" rx="10"/><path fill="#fff" d="M8 8h5v20H8zm8 7 7-7h6L19 18l10 10h-6l-7-7z"/><path fill="#98ecc9" d="M16 8h4l-4 4z"/></svg>KeyMind</div>
  <div class="aside-title">浏览分类</div>
  <nav aria-label="商品类型"></nav>
  <div class="aside-title tools-title">选购工具</div>
  <div class="store-tools">
    <button data-library="" id="toLibrary"><svg width="21" height="21" viewBox="0 0 24 24" stroke="currentColor" stroke-width="1.8" fill="none"><path d="M3 4q5-1 9 2 4-3 9-2v15q-5-1-9 2-4-3-9-2zM12 6v15"/></svg>知识库</button>
    <button data-chat><svg width="21" height="21" viewBox="0 0 24 24" stroke="currentColor" stroke-width="1.8" fill="none"><path d="M5 18a9 9 0 1 1 5 3l-6 1zM8 10v4m4-7v10m4-7v4"/></svg>导购助手</button>
  </div>
 </aside>
 <main id="main"></main>
</div>
<dialog id="picker" aria-labelledby="pickerTitle"></dialog>
<div id="notice" hidden role="status"></div>
<dialog id="detail" aria-labelledby="detailTitle"></dialog>
`);
const reply=document.createElement('section');
reply.className='guide-answer';reply.id='storeAnswer';reply.hidden=true;
reply.setAttribute('aria-live','polite');
reply.innerHTML=`
 <button type="button" class="dismiss" aria-label="收起答复">${icon('close',16)}</button>
 <div class="progress"><span class="heard"></span><span class="stage"></span></div>
 <strong>KeyMind</strong><div class="conclusion"></div><div class="guidance"></div>
 <details hidden><summary>解释与依据</summary><div></div></details>`;
const dock=document.createElement('form');
dock.className='guide-dock';
dock.innerHTML=`
 <div class="dock-input">
  <input aria-label="问 KeyMind" maxlength="250" placeholder="问参数、比价格，或说说你的要求">
  <button class="primary" type="submit">发送</button>
  <button type="button" id="talk" aria-describedby="storePrivacy">连续语音</button>
  <button type="button" id="endAsk" hidden>取消</button>
 </div>
 <div class="dock-meta"><small id="storePrivacy"></small><button type="button" class="journal">录音诊断</button></div>`;
// 偏好只在当前文档内同步。开关独立于提问表单，草稿不进入提交、选款或消息记录。
const controls=document.createElement('div');
controls.className='guide-controls';controls.hidden=true;
controls.innerHTML=`
 <label class="preview-option">
  <input type="checkbox" id="storePreview" autocomplete="off" aria-describedby="storePreviewCost">
  边说边看<span>额外计费</span>
 </label>`;
controls.prepend(dock);
const anchor=document.createElement('div');
anchor.className='guide-anchor';
anchor.innerHTML=`<div class="preview-line">
 <span id="storePreviewCost"></span>
 <div class="preview-draft" role="status" hidden><strong>转写草稿</strong><span id="storeDraft"></span></div>
</div>`;
anchor.querySelector('#storePreviewCost').textContent=$('assistantPreviewCost').textContent;
anchor.append(reply,controls);
const storePreview=controls.querySelector('#storePreview');
const assistantPreview=$('assistantPreview');
const storeDraft=anchor.querySelector('#storeDraft');
const assistantDraft=$('assistantDraft');
function preview(text=''){
 const current=host.hidden?assistantDraft:storeDraft;
 for(const draft of [storeDraft,assistantDraft]){
  const value=draft===current&&storePreview.checked?text:'';
  draft.textContent=value;
  draft.parentElement.hidden=!value;
  if(value)draft.scrollLeft=draft.scrollWidth;
 }
}
for(const toggle of [storePreview,assistantPreview]){
 toggle.checked=false;
 toggle.onchange=()=>{
  storePreview.checked=assistantPreview.checked=toggle.checked;
  preview();
 };
}
const input=dock.querySelector('input');
reply.querySelector('.dismiss').onclick=()=>{window.KeyMindChat?.dismiss();reply.hidden=true;};
dock.onsubmit=e=>{e.preventDefault();if(input.value.trim()){window.KeyMindChat.ask(input.value.trim());input.value='';}};
dock.querySelector('#talk').onclick=()=>window.KeyMindChat.talk();
dock.querySelector('#endAsk').onclick=()=>window.KeyMindChat.stop();
dock.querySelector('.journal').onclick=()=>window.KeyMindChat.journal();
// 依据展开或状态换行后，对比栏仍在输入区上方，最后一行商品可以滚动到完整可见。
new ResizeObserver(([entry])=>{
 if(entry.contentRect.height)host.style.setProperty('--guide-height',Math.ceil(entry.contentRect.height)+'px');
}).observe(anchor);
function mountDock(){
 const parent=state.detail===null?host:$('detail');
 if(anchor.parentElement!==parent)parent.append(anchor);
}
let selectedId=null, viewRevision=0, recording=false;
function term(v,i,text=v.spec[i]){
 return '<span tabindex="0" data-model="'+v.name+'" data-field="'+fields[state.cat][i]+'" data-term="'+(state.cat===0&&i===8?'dB':v.spec[i])+'">'+text+'</span>';
}
const state = {
 cat:0, selectedCat:null, slots:[null,null], only:false, closed:new Set(),
 view:'list', page:0, total:0, article:'', detail:null, listY:0, query:'', filter:'全部',
 criteria:KeyMindEngine.initial(), specs:false, returnTo:null
};

function modelAttributes(v){
 return ' data-model-id="'+(v.id||'')+'" data-selected="'+(!!v.id&&v.id===selectedId)+'"';
}

// 每次只比较同类的两款。两个槽位独立，移除左侧不会把右侧挪到左边。
function pair(){return state.slots.map(i=>i===null?null:data[state.selectedCat][i])}
function count(){return state.slots.filter(i=>i!==null).length}
function chosen(id){return state.selectedCat===state.cat&&state.slots.includes(id)}
function key(item){return data[state.cat].indexOf(item)}
function money(value){return '¥'+Number(value.toFixed(2))+(state.cat===2?' / 颗':'')}
function picture(item,tag=false){
 const drawing=state.cat===0?KeyMindArt.image(item):[null,keycapArt,switchArt][state.cat](key(item));
 return '<div class="art" role="img" aria-label="'+item.name+' 示意图" style="--wash:'+item.wash+'">'+drawing+(tag?'<span class="badge">'+item.tag+'</span>':'')+'</div>';
}
function colors(item){
 return '<div class="colors" aria-label="'+item.spec[0]+'">'+item.swatches.map(c=>'<i style="background:'+c+'"></i>').join('')+'</div>';
}
function sound(item){
 const product=state.cat===2?{id:'S'+key(item),name:item.name,switchName:item.spec[0]+'轴'}:item;
 return KeyMindAudition.button(product);
}
function price(item){return '<div class="price"><small>示例价 </small><em>¥</em>'+item.price+(state.cat===2?'<small> / 颗</small>':'')+'</div>'}
function chart(p=pair()){
 const x=n=>48+123*n,y=n=>174-n*2.05;
 let svg='<svg viewBox="0 0 568 216" role="img" aria-label="轴体下压曲线示意，横轴行程毫米，纵轴压力克力"><text x="3" y="35">gf</text>';
 for(const n of [0,20,40,60,80])svg+='<path d="M48 '+y(n)+'H540" stroke="#dce4e1" /><text x="36" text-anchor="end" y="'+(y(n)+5)+'">'+n+'</text>';
 for(const n of [0,1,2,3,4])svg+='<text text-anchor="middle" x="'+x(n)+'" y="196">'+n+'</text>';
 svg+='<text x="527" y="214">mm</text>';
 let legends='';
 p.forEach((item,n)=>{
  const color=n?'#8054bb':'#05816e';
  svg+='<polyline points="'+item.curve.map(v=>x(v[0])+','+y(v[1])).join(' ')+'" stroke-linejoin="round" stroke-linecap="round" fill="none" stroke="'+color+'" stroke-width="3.4"'+(n?' stroke-dasharray="7 5"':'')+'/>';
  const a=x(item.act),b=y(item.force);
  svg+='<path d="M'+a+' '+b+'V174" stroke="'+color+'" stroke-dasharray="4 4"/><circle cx="'+a+'" cy="'+b+'" r="5" fill="'+color+'" stroke="white" stroke-width="2"/>';
  legends+='<div class="legend"><b style="background:'+color+'"></b>'+item.name+' · '+item.force+' gf</div>';
 });
 return '<div class="chart"><div><h2>压力曲线</h2><p class="muted">横轴为按下的行程，纵轴为所需的力。圆点标出触发位置。</p>'+legends+'<p class="muted">下压示意 · 非实测</p></div>'+svg+'</svg></div>';
}
function diffSwitch(context){
 return '<label class="diffSwitch"><input id="'+(context===state?'only':'guideOnly')+'" type="checkbox" '+(context.only?'checked':'')+'>只看差异</label>';
}
// 同一对版本在所有分组里使用相同的左右顺序。
function groupDesign(p=pair(),context=state){
 const cat=state.cat;
 const groups=[
  [['外观与布局',[7,0,2,3]],['轴体与声音',[1,8]],['连接与配置',[4,5,6]]],
  [['配色与工艺',[0,2,3]],['高度与套件',[1,4,5,6,7]]],
  [['压力与行程',[0,1,2,3,4]],['声音与录制条件',[7]],['规格与包装',[5,6]]]
 ][cat];
 const highlights=[
  v=>[[v.layout,'配列'],[v.wireless?'支持':'不支持','无线'],[v.pad?'有':'无','独立数字区']],
  v=>[[v.spec[1].replace('高度',''),'高度'],[v.spec[2],'材质'],[v.spec[4].split(' · ')[0],'套件数量']],
  v=>[[v.spec[1],'触发压力'],[v.spec[2],'触发行程'],[v.spec[0],'手感']]
 ][cat];
 const both=fn=>p.map(fn).join('');
 function swatch(v){
  const palette=paletteFor(v);
  const desc=cat===1?v.spec[0]:cat===0?v.tag+' · '+term(v,1):v.tag+' · '+v.spec[5];
  return '<div class="shade">'+(palette?colors({spec:[v.tag],swatches:palette}):'')+'<span>'+desc+'</span></div>';
 }
 const header='<div class="spread modelLine">'+both((v,n)=>'<button'+modelAttributes(v)+' data-replace="'+n+'" aria-haspopup="dialog" aria-label="替换'+(n?'右':'左')+'侧商品，当前'+v.name+'">'+v.name+icon('arrow')+'</button>')+'</div>';
 const hero='<div class="spread heroPair">'+both(v=>picture(v))+both(swatch)+both(v=>price(v))+
  both(v=>cat===1?'<small>'+v.spec[4]+' · 不含键盘</small>':'<div>'+sound(v)+'</div>')+'</div>';
 const metrics=p.map(highlights);
 const snapshot='<div class="groupTitle"><h2>速览</h2>'+diffSwitch(context)+'</div><div class="spread snap">'+both((v,n)=>{
  const show=metrics[n].filter((r,i)=>!context.only||metrics[0][i][0]!==metrics[1][i][0]);
  return '<div class="trio" style="--n:'+show.length+'">'+show.map(([val,label])=>'<div><strong>'+val+'</strong><small>'+label+'</small></div>').join('')+'</div>';
 })+'</div>';
 const rows=groups.map(([title,indices],i)=>{
   let content='';
   for(const id of indices){
    const vals=p.map(v=>v.spec[id]);
    if(context.only&&vals[0]===vals[1]&&!vals.some(v=>v.includes('核实')))continue;
    content+='<div class="spread specPair"><h3>'+fields[cat][id]+'</h3>'+vals.map((val,n)=>'<p>'+term(p[n],id)+'</p>').join('')+'</div>';
   }
   if(!content)return '';
   return '<details class="groupBlock" data-group="'+i+'" '+(context.closed.has(cat+'-'+i)?'':'open')+'><summary>'+title+icon('arrow',23)+'</summary>'+content+'</details>';
 }).join('');
 return header+hero+snapshot+(cat===2?chart(p):'')+rows;
}
document.addEventListener('toggle',e=>{
 const el=e.target;
 if(!el.isConnected||!el.classList.contains('groupBlock')||el.closest('#guideDemo'))return;
 const key=state.cat+'-'+el.dataset.group;
 if(el.open)state.closed.delete(key);else state.closed.add(key);
},true);
let timer;
function note(msg){
 clearTimeout(timer);$('notice').hidden=false;$('notice').textContent=msg;
 timer=setTimeout(()=>$('notice').hidden=true,2300);
}
function picker(index,addIndex){
 const choose=addIndex!==undefined;
 const list=choose?pair():data[state.cat];
 $('picker').innerHTML='<div class="row titleRow"><h2 id="pickerTitle">'+(choose?'已经选了两款，替换哪一款？':'替换'+(index?'右':'左')+'侧'+cats[state.cat])+'</h2><button aria-label="取消" data-act="cancel">'+icon('close',21)+'</button></div><div class="picker">'+list.map((v,i)=>{
 const blocked=!choose&&pair().includes(v);
 return '<button class="option" data-select="'+(choose?i:index)+','+(choose?addIndex:i)+'" '+(blocked?'disabled':'')+'>'+(state.cat===0&&!choose?'<span class="code">'+(v.colorFamily||'颜色待核实')+'</span>':picture(v))+'<span><strong>'+v.name+'　'+money(v.price)+'</strong><small>'+(blocked?'已在对比中':v.desc)+'</small></span></button>';
 }).join('')+'</div>';
 if(!choose&&state.cat===0){
  const input=document.createElement('input');
  input.type='search'; input.placeholder='搜索编号或型号';input.className='picker-query';
  $('picker').querySelector('.picker').before(input);
  const options=[...$('picker').querySelectorAll('[data-select]')];
  input.oninput=()=>options.forEach((el,i)=>el.hidden=!matchItem(list[i],input.value));
 }
 $('picker').showModal();
}

// 键盘快筛和语音都读写同一个条件对象，只有配件使用互斥的分类标签。
const filters=[
 {'全部':null,'带数字区':['numpad',true],'无数字区':['numpad',false],'静音轴':['quiet',true],'无线':['wireless','must']},
 {'全部':()=>true,'自然系':v=>v.tag==='自然系','暖色系':v=>v.tag==='暖色系','冷色系':v=>v.tag==='冷色系'},
 {'全部':()=>true,'线性':v=>v.spec[0]==='线性','段落':v=>v.spec[0]==='段落','40 gf 以下':v=>v.force<40}
];
function filterPressed(label){
 if(state.cat!==0)return state.filter===label;
 const rule=filters[0][label];
 if(!rule)return ['numpad','quiet','wireless'].every(key=>state.criteria[key]===null);
 return state.criteria[rule[0]]===rule[1];
}
function toggleFilter(label){
 if(state.cat!==0){state.filter=label;return}
 const rule=filters[0][label];
 if(!rule)state.criteria={...state.criteria,numpad:null,quiet:null,wireless:null};
 else state.criteria={...state.criteria,[rule[0]]:filterPressed(label)?null:rule[1]};
}
function activeConditions(c){
 const labels=[];
 if(c.minFen!==null)labels.push(['minFen',c.minFen/100+' 元起']);
 if(c.maxFen!==null)labels.push(['maxFen',c.maxFen/100+' 元以内']);
 if(c.wireless)labels.push(['wireless',c.wireless==='must'?'无线':'仅有线']);
 if(c.numpad!==null)labels.push(['numpad',c.numpad?'带数字区':'无数字区']);
 if(c.quiet!==null)labels.push(['quiet',c.quiet?'静音轴':'非静音轴']);
 if(c.layout)labels.push(['layout',c.layout+' 配列']);
 if(c.colors?.length)labels.push(['colors',c.colors.join(' / ')]);
 const pref={price:'省钱',quiet:'安静',wireless:'无线'};
 if(c.preferences.length)labels.push(['preferences',c.preferences.map(key=>pref[key]).join('、')+'优先']);
 return labels;
}
function displayConditions(labels){
 if(!labels.length)return;
 const wrapper=document.createElement('div');
 wrapper.className='applied';
 wrapper.setAttribute('aria-label','当前筛选与排序');
 for(const [key,label] of labels){
  const button=document.createElement('button');
  button.dataset.release=key;
  button.setAttribute('aria-label','移除'+label);
  button.textContent=label;
  button.insertAdjacentHTML('beforeend',icon('close',12));
  wrapper.append(button);
 }
 $('results').querySelector('.resultsLine').prepend(wrapper);
}
const compactFields=[[0,2,3,4],[1,2,3,4],[1,2,3,5]];
const detailFields=[[0,1,4,2,8],[1,2,3,4,5,6,7],[0,1,2,3,4,5,6,7]];
function paletteFor(v){
 if(state.cat===0)return [v.color,'#f6f7f3','#273632'];
 if(state.cat===1)return v.swatches;
 return [['#2cb3a2','#d4eee9'],['#a18bc6','#e6d8ff'],['#e4a55e','#fbecd6']][key(v)];
}
function colorDots(v){return colors({spec:[v.tag],swatches:paletteFor(v)})}
function addButton(v){
 const active=chosen(key(v));
 return '<button class="primary '+(active?'inPair':'')+'" data-choose="'+key(v)+'" aria-pressed="'+active+'" aria-label="'+(active?'移出对比':'加入对比')+' '+v.name+'">'+(active?icon('check',15)+'已加入':'＋ 加入对比')+'</button>';
}
function itemCard(v){
 const id=key(v);
 const lines=compactFields[state.cat].map(i=>'<div><span>'+fields[state.cat][i]+'</span><b>'+term(v,i)+'</b></div>').join('');
 const extra=state.cat===1?'<span class="tag">'+v.spec[4]+'</span>':sound(v);
 return '<article class="item"'+modelAttributes(v)+'>'+
  '<button aria-haspopup="dialog" data-open="'+id+'" class="openItem" aria-label="查看'+v.name+'详情">'+picture(v)+'</button>'+colorDots(v)+
  '<h2>'+v.name+'</h2><p>'+(v.id?term(v,0)+' · '+term(v,1):v.desc)+'</p>'+price(v)+extra+
  (state.specs?'<div class="itemSpecs">'+lines+'</div>':'')+
  '<div class="cardActions">'+addButton(v)+'<button class="link" aria-haspopup="dialog" data-open="'+id+'">查看详情 ›</button></div></article>';
}
function detailMarkup(id){
 const v=data[state.cat][id];
 const title='<span>'+cats[state.cat]+'详情</span><button class="x" data-act="back" aria-label="关闭详情">'+icon('close',18)+'</button>';
 const photo='<div class="detailImage" style="--wash:'+v.wash+'">'+picture(v)+'</div>';
 const facts=detailFields[state.cat].map(i=>'<div><dt>'+fields[state.cat][i]+'</dt><dd>'+term(v,i)+'</dd></div>').join('');
 const summary=[state.cat===0?term(v,1):'',v.spec[0]+' · 套件',v.tag+' · '+v.spec[5]][state.cat];
 const soundLine=state.cat===1?'<div class="detailSound"><strong>套件范围</strong><span>仅含键帽，不含键盘</span></div>':
  '<div class="detailSound"><div><strong>'+(state.cat===0?'整机键音':'轴体键音')+'</strong><small>模拟键音 · 非同款实录</small></div>'+sound(v)+'</div>';
 return '<div class="closeDetail">'+title+'</div><div class="detailLayout">'+photo+
   '<div class="detailCopy"><div class="headInfo"><div><h2 class="detailTitle" id="detailTitle"'+modelAttributes(v)+'>'+v.name+'</h2>'+
   '<div class="shadeLine">'+colorDots(v)+summary+'</div></div><div class="buyLine">'+price(v)+addButton(v)+'</div></div>'+
   soundLine+'<dl class="facts">'+facts+'</dl>'+
   (state.cat===2?chart([v]):'')+'<p class="factFoot">插画、配置与价格均为评审示例</p></div></div>';
}
function shelf(){
 if(!count())return '';
 const entries=pair().map((v,i)=>v?'<button class="slot" data-remove="'+i+'" aria-label="移除'+v.name+'">'+v.name+icon('close',13)+'</button>':'<span class="slotEmpty">再选一款'+cats[state.selectedCat]+'</span>').join('');
 const next=count()===2?'<button class="primary" data-act="compare">对比这两款</button>':
  state.cat!==state.selectedCat?'<button class="primary" data-cat="'+state.selectedCat+'">继续选'+cats[state.selectedCat]+'</button>':'';
 return '<section class="shelf" aria-label="对比栏"><div class="row"><strong>'+cats[state.selectedCat]+' · 已选 '+count()+'/2</strong><div class="selections">'+entries+'</div></div><div class="row"><button class="subtle" data-act="clear">清空对比</button>'+next+'</div></section>';
}
function overview(){
 const cat=state.cat;
 const tabs=Object.keys(filters[cat]).map(f=>'<button data-filter="'+f+'" aria-pressed="'+filterPressed(f)+'">'+f+'</button>').join('');
 const display=['看外观','看参数'].map((label,i)=>'<button data-specs="'+i+'" aria-pressed="'+(state.specs===!!i)+'">'+label+'</button>').join('');
 return '<div class="catalogHead"><div class="catalogTitle"><h1>'+cats[cat]+'总览</h1>'+
 '<div class="row"><button class="primary" data-act="guide">让 AI 帮我选</button><label class="search"><svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><circle cx="10" cy="10" r="7"/><path d="m15 15 6 6"/></svg>'+
 '<input type="search" id="query" aria-label="搜索当前品类" placeholder="'+['搜索编号、型号、颜色或轴体','搜索配色、材质或高度','搜索轴体、手感或针脚'][cat]+'"></label></div></div>'+
 '<div class="filterRow"><div class="filterSet">'+tabs+'</div><div class="mode">'+display+'</div></div>'+
 (cat===0?'<div class="tones" role="group" aria-label="键盘色系，可多选">'+KeyMindColors.buttons(state.criteria.colors)+'</div>':'')+'</div>'+
 '<div id="results"></div>';
}
function norm(s){return s.toLowerCase().replace(/\s+/g,'')}
function matchItem(v,query){
 const q=norm(query);
 if(/^k\d+$/.test(q))return v.id?.toLowerCase()===q;
 const content=norm([v.id,v.name,v.desc,v.tag,v.colorFamily,...v.spec].join(' '));
 return query.trim().split(/\s+/).every(word=>content.includes(norm(word)));
}
function searchProducts({cat,criteria,filter,query}){
 const base=cat===0?KeyMindEngine.rank(data[0],criteria):data[cat].filter(filters[cat][filter]);
 return query?base.filter(v=>matchItem(v,query)):base;
}
const pageSize=9;
function renderResults(){
 viewRevision++;
 reply.hidden=true;
 const labels=state.cat===0?activeConditions(state.criteria):[];
 const list=searchProducts(state);
 state.total=list.length;
 const clear='<button class="link" data-act="reset">清除筛选</button>';
 const maxPage=Math.max(0,Math.ceil(list.length/pageSize)-1);
 state.page=Math.min(state.page,maxPage);
 const pager=maxPage?'<div class="page-row"><button data-step="-1" '+(!state.page?'disabled':'')+'>上一页</button><span>'+(state.page+1)+' / '+(maxPage+1)+'</span><button id="moreItems" data-step="1" '+(state.page===maxPage?'disabled':'')+'>下一页</button></div>':'';
 let markup=KeyMindLibrary.matches(state.query)+'<div class="resultsLine" role="status">共 '+list.length+' 款'+(list.length&&(labels.length||state.query||state.filter!=='全部')?clear:'')+pager+'</div><div class="overview">';
 markup+=list.slice(state.page*pageSize,(state.page+1)*pageSize).map(itemCard).join('');
 if(!list.length)markup+='<section class="zero"><h2>没有符合条件的'+cats[state.cat]+'</h2><p>试试其他关键词或筛选条件，已选商品会保留。</p>'+clear+'</section>';
 $('results').innerHTML=markup+'</div>'+shelf();
 displayConditions(labels);
}

function render(){
 viewRevision++;
 reply.hidden=true;
 const compare=state.view==='compare'&&count()===2;
 const open=state.detail!==null;
 host.classList.toggle('grouped',compare);
 $('toLibrary').setAttribute('aria-pressed',state.view==='library');
 host.querySelector('nav').innerHTML=cats.map((label,i)=>'<button data-cat="'+i+'" aria-pressed="'+(state.view!=='library'&&state.cat===i)+'">'+icon(glyph[i],21)+label+'</button>').join('');
 let content='';
 if(compare){
  content='<div class="top"><button class="link" data-act="overview">'+icon('left',15)+'看商品总览</button><small>点击型号可单独换款</small></div>'+
   '<div class="titleRow"><h1>'+cats[state.cat]+'对比</h1><div class="row"><button class="btn" data-act="swap">'+icon('swap',16)+'交换左右</button><button class="primary" data-act="guide">问选购助手</button></div></div>'+groupDesign();
 }
 else content=state.view==='library'?KeyMindLibrary.render():overview();
 $('main').innerHTML=content+'<p class="footer">仅供内部联调。插画、型号、报价和曲线为虚构示例，模拟键音只演示轴体差异，不代表整机实录。</p>';
 if(state.view==='library')KeyMindLibrary.mount(state.article);
 else if($('query')){$('query').value=state.query;renderResults()}
 if(open){
  $('detail').innerHTML='<div class="detailWrap">'+detailMarkup(state.detail)+'</div>';
  if(!$('detail').open){$('detail').showModal();$('detail').scrollTop=0}
 }else if($('detail').open){$('detail').close();$('detail').replaceChildren()}
 mountDock();
}
function setRoute(){
 if(state.view==='library'){history.replaceState(null,'','#library');return}
 const base='#D-'+state.cat;
 const hash=state.view==='compare'?base+'-pair-'+state.slots.join('-'):base+'-list'+(state.detail===null?'':'-drawer-'+state.detail);
 history.replaceState(null,'',hash);
}
function readRoute(){
 const hash=location.hash;
 if(hash==='#library'){state.view='library';state.detail=null;render();return}
 const parts=hash.match(/^#D-([012])(?:-(list|pair)(?:-(drawer|\d{1,4}))?(?:-(\d{1,4}))?)?$/);
 state.cat=parts?Number(parts[1]):0;
 state.returnTo=null;state.specs=false;
 state.view=parts?(parts[2]==='list'?'list':'compare'):'list';
 state.detail=state.view==='list'&&parts&&data[state.cat][parts[4]]?Number(parts[4]):null;
 state.page=0;state.filter='全部';state.criteria=KeyMindEngine.initial();state.query='';state.only=false;state.closed.clear();
 selectedId=null;
 if(state.view==='compare'){
  const matching=parts&&parts[2]==='pair'&&data[state.cat][parts[3]]&&data[state.cat][parts[4]]&&Number(parts[3])!==Number(parts[4]);
  state.slots=matching?[Number(parts[3]),Number(parts[4])]:[0,1];
  state.selectedCat=state.cat;
 }else{state.slots=[null,null];state.selectedCat=null}
 render();
}
function confirmNewCategory(id){
 $('picker').innerHTML='<h2 id="pickerTitle">改为对比'+cats[state.cat]+'？</h2><p class="confirmCopy">加入「'+data[state.cat][id].name+'」会清空已选的'+cats[state.selectedCat]+'。取消后会保留原来的选择。</p>'+
  '<div class="pickerActions"><button data-act="cancel" class="btn">取消</button><button class="primary" data-newcat="'+id+'">确认并加入</button></div>';
 $('picker').showModal();
}
function showDetail(id){
 state.listY=window.scrollY;
 state.detail=id;
}
function clearSelection(){state.slots=[null,null];state.selectedCat=null;state.only=false;state.closed.clear()}
function switchCategory(cat){
 state.page=0;
 if(cat!==state.cat){
  if(activeConditions(state.criteria).length||state.filter!=='全部'||state.query)note('已清除上个品类的筛选与搜索');
  state.cat=cat;state.filter='全部';state.criteria=KeyMindEngine.initial();state.query='';selectedId=null;
 }
 state.view='list';state.detail=null;state.returnTo=null;state.listY=0;
}
document.addEventListener('input',e=>{
 if(e.target.closest('.lib-search')){viewRevision++;reply.hidden=true;return;}
 if(e.target.id!=='query'||state.view==='library')return;
 state.page=0;
 state.query=e.target.value;state.detail=null;
 renderResults();setRoute();
});
host.addEventListener('click',e=>{
 const button=e.target.closest('button');if(!button||button.disabled)return;
 const d=button.dataset;
 if(anchor.contains(button))return;
 if(button.closest('.library')&&d.act!=='guide'){viewRevision++;reply.hidden=true;return;}
 if(!button.hasAttribute('data-listen'))KeyMindSound.stop();
 let scroll=null, focus=null;
 if(d.library!==undefined){
  state.view='library';state.article=d.library;state.detail=null;scroll=0;
 }else if(d.step){
  state.page=Math.max(0,state.page+Number(d.step));renderResults();window.scrollTo(0,0);return;
 }else if(d.cat!==undefined){
  switchCategory(Number(d.cat));scroll=0;
 }else if(d.color!==undefined){
  const colors=KeyMindColors.toggle(state.criteria.colors,d.color);
  state.criteria={...state.criteria,colors};
  state.page=0;state.detail=null;
  for(const option of host.querySelectorAll('[data-color]')){
   const color=option.dataset.color;
   option.setAttribute('aria-pressed',color?!!colors?.includes(color):!colors);
  }
  renderResults();return;
 }else if(d.release){
  const key=d.release;
  if(!activeConditions(state.criteria).some(([field])=>field===key))return;
  const change=key==='preferences'?{preferences:[],equalPriorityGroups:[]}:{[key]:null};
  state.criteria={...state.criteria,...change};
  state.page=0;state.detail=null;
 }else if(d.filter!==undefined){
  toggleFilter(d.filter);state.detail=null;state.page=0;
 }else if(d.specs!==undefined)state.specs=!!Number(d.specs);
 else if(d.open!==undefined){
  showDetail(Number(d.open));
 }else if(d.act==='back'){
  focus=state.detail;state.detail=null;scroll=state.listY;
 }else if(d.replace!==undefined){picker(Number(d.replace));return}
 else if(d.choose!==undefined){
  const id=Number(d.choose);
  if(count()&&state.selectedCat!==state.cat){confirmNewCategory(id);return}
  if(chosen(id))state.slots[state.slots.indexOf(id)]=null;
  else if(count()===2){picker(-1,id);return}
  else{state.selectedCat=state.cat;state.slots[state.slots.indexOf(null)]=id}
  if(!count())clearSelection();
  if(state.detail!==null){focus=state.detail;state.detail=null;scroll=state.listY}
 }else if(d.newcat!==undefined){
  $('picker').close();clearSelection();state.selectedCat=state.cat;state.slots[0]=Number(d.newcat);
  if(state.detail!==null){state.detail=null;scroll=state.listY}
 }else if(d.select){
  const [side,id]=d.select.split(',').map(Number);
  state.slots[side]=id;$('picker').close();
  if(state.detail!==null){state.detail=null;scroll=state.listY}
 }else if(d.act==='cancel'){$('picker').close();return}
 else if(d.remove!==undefined){state.slots[Number(d.remove)]=null;if(!count())clearSelection()}
 else if(d.act==='clear')clearSelection();
 else if(d.act==='reset'){state.criteria=KeyMindEngine.initial();state.page=0;state.filter='全部';state.query='';state.detail=null}
 else if(d.chat!==undefined||(d.act==='guide'&&(state.cat===0||state.view==='library'))){
  openKeyboardGuide();return;
 }
 else if(d.act==='guide'){
  if(typeof window.openGuideDemo!=='function'){note('选购助手暂时不可用，仍可手动比较');return}
  const direct=state.view==='compare';
  const prior=state.slots.map(id=>id===null?null:data[state.selectedCat][id].name);
  window.openGuideDemo({
   category:state.cat,slots:direct?[...state.slots]:[0,1],
   direct,prior,items:data[state.cat],
   draw:(ids,context)=>groupDesign(ids.map(id=>data[state.cat][id]),context),
   apply(ids){
    if(ids.length!==2||ids[0]===ids[1]||ids.some(id=>!data[state.cat][id]))return;
    state.selectedCat=state.cat;state.slots=[...ids];render();setRoute();
    if(direct)window.scrollTo(0,0);
    document.querySelector('[data-act="guide"]').focus({preventScroll:true});
    note('已更新对比选择');
   }
  });
  return;
 }
 else if(d.act==='swap')state.slots.reverse();
 else if(d.act==='compare'&&count()===2){
  state.returnTo={cat:state.cat,y:window.scrollY,query:state.query,criteria:state.criteria,filter:state.filter,page:state.page};
  state.view='compare';state.cat=state.selectedCat;state.detail=null;scroll=0;
 }else if(d.act==='overview'){
  state.view='list';
  if(state.returnTo){
   const r=state.returnTo;state.cat=r.cat;state.criteria=r.criteria;state.filter=r.filter;state.query=r.query;state.view=r.view||'list';state.page=r.page||0;scroll=r.y;state.returnTo=null;
  }else scroll=0;
 }else return;
 render();setRoute();
 if(scroll!==null)window.scrollTo(0,scroll);
 if(focus!==null)document.querySelector('[data-open="'+focus+'"]')?.focus({preventScroll:true});
});
$('detail').addEventListener('cancel',e=>{e.preventDefault();$('detail').querySelector('[data-act=back]').click()});
$('detail').addEventListener('click',e=>{if(e.target===$('detail'))$('detail').querySelector('[data-act=back]').click()});
document.addEventListener('change',e=>{
 if(e.target.id==='only'){state.only=e.target.checked;render();$('only').focus({preventScroll:true})}
});
$('picker').addEventListener('close',()=>{if(!$('picker').open)$('picker').replaceChildren()});
function openKeyboardGuide(){
 const y=window.scrollY;
 const direct=state.view==='compare'&&state.cat===0;
 const tab=state.view==='library'?'知识库':state.view==='compare'?'对比':'总览';
 const prior=pair().map(v=>v?.name||null);
 const picks=pair().map(v=>v?.id||null);
 window.KeyMindChat.open({
   direct, prior, picks, tab, criteria:!direct&&state.cat===0&&state.view==='list'?KeyMindStore.snapshot().criteria:null,
   done(ids){
     if(ids){
       const slots=ids.map(id=>data[0].findIndex(v=>v.id===id));
       if(slots.length!==2||new Set(slots).size!==2||slots.some(i=>i<0))return;
       if(!direct&&state.view!=='compare'){
         state.returnTo={cat:state.cat,y,query:state.query,criteria:state.criteria,filter:state.filter,view:state.view,page:state.page};
       }
       state.slots=slots;state.selectedCat=state.cat=0;
       state.view='compare';state.only=false;state.closed.clear();
       render();setRoute();
     }
     window.scrollTo(0,ids?0:y);
     host.querySelector('[data-act="guide"]')?.focus({preventScroll:true});
   }
 });
}
// 只按商品区实际可见的行定位。略过已滚出屏幕的标题和遮在对比栏、回答后的卡片。
function visibleRow(){
 const shelf=host.querySelector('.shelf');
 const limit=Math.min(innerHeight,shelf?.getBoundingClientRect().top??innerHeight,anchor.getBoundingClientRect().top);
 const rows=new Map();
 for(const card of host.querySelectorAll('.overview .item[data-model-id]')){
  const rect=card.getBoundingClientRect();
  const height=Math.min(limit,rect.bottom)-Math.max(0,rect.top);
  if(height<=0||rect.right<=0||rect.left>=innerWidth)continue;
  const title=card.querySelector('h2').getBoundingClientRect();
  const named=title.bottom>0&&title.top<limit;
  const row=rows.get(rect.top)||{items:[],height,named};
  row.items.push({left:rect.left,id:card.dataset.modelId});
  rows.set(rect.top,row);
 }
 // 多行时优先看得清型号的一行。若可见程度相同，没有唯一的“这边”。
 const [first,second]=[...rows.values()].sort((a,b)=>Number(b.named)-Number(a.named)||b.height-a.height);
 if(!first||(!first.named&&first.height<80))return [];
 if(second&&first.named===second.named&&Math.abs(first.height-second.height)<1)return [];
 return first.items.sort((a,b)=>a.left-b.left).map(item=>item.id);
}
function visibleProducts(picks){
 if(state.cat!==0||state.view==='library'||$('picker').open||host.hidden)return [];
 if(state.detail!==null)return [data[0][state.detail].id];
 if(state.view==='compare')return picks;
 return visibleRow();
}
function privacyLabel(live,temporary){
 const mode=live?'正在聆听 · 说“结束语音”可停止':'DeepSeek 云端 · 按用量计费';
 if(temporary)return mode+' · 临时对话，不保存对话和录音';
 const audio=recording?'录音在此浏览器保留 7 天':'不保存录音';
 const history=window.KeyMindHistory?.available?'对话保留 90 天':'对话仅保留到刷新';
 return [mode,history,audio].join(' · ');
}
// 用户移除一款后，保留另一款所在的槽位。只有明确交换时才改变两款顺序。
function applyPicks(picks,swap){
 const next=picks.map(id=>data[0].findIndex(v=>v.id===id));
 if(next.some(index=>index<0)||next.length>2||new Set(next).size!==next.length)return;
 const slots=state.selectedCat===0&&!swap?state.slots.map(index=>next.includes(index)?index:null):[null,null];
 for(const index of next)if(!slots.includes(index))slots[slots.indexOf(null)]=index;
 state.slots=slots;state.selectedCat=picks.length?0:null;
 if(state.view==='compare'&&picks.length<2)state.view='list';
}
// 浏览页面和独立助手使用同一个会话控制器。只在明确发出操作后同步界面。
window.KeyMindStore={
 note,preview,
 previewMatches(criteria){
  return searchProducts({cat:0,criteria,query:state.cat===0?state.query:''});
 },
 level(n){
  if(!input.disabled)return;
  const spoken=n>.045;
  dock.classList.toggle('hearing',spoken);
  if(spoken)input.placeholder='已收到声音，停顿后转写…';
 },
 snapshot(){
  const picks=state.selectedCat===0?pair().filter(Boolean).map(v=>v.id):[];
  const visibleIds=visibleProducts(picks);
  const ids=visibleIds.length>2?[visibleIds[0],visibleIds.at(-1)]:[...visibleIds];
  return {ids,visibleIds,picks,selected:selectedId,criteria:structuredClone(state.criteria),query:state.query,
   total:state.total,page:state.page,pages:Math.max(1,Math.ceil(state.total/pageSize)),
   revision:viewRevision,other:state.selectedCat>0,compare:state.view==='compare'};
 },
 enable(mic,recordingEnabled=false){
  recording=recordingEnabled;
  controls.hidden=false;dock.querySelector('#talk').hidden=!mic;
  storePreview.parentElement.hidden=!mic;
  dock.querySelector('small').textContent=privacyLabel(false,false);
  host.classList.add('guided');
 },
 status({text='',notice='',live=false,busy=false,temporary=false,stage='',transcript='',recordingEnabled=recording}){
  recording=recordingEnabled;
  KeyMindGuide.show(reply,text,notice);
  reply.querySelector('strong').hidden=!text;
  const heard=reply.querySelector('.heard');
  heard.textContent=transcript?(live?'听到':'你说')+'“'+transcript+'”':'';
  heard.title=transcript;
  reply.querySelector('.stage').textContent=stage;
  reply.querySelector('.progress').hidden=!transcript&&!stage;
  if(stage||transcript)reply.hidden=false;
  dock.querySelector('#talk').textContent=live?'结束语音':'连续语音';
  dock.querySelector('#endAsk').hidden=!live&&!busy;
  dock.querySelector('.journal').disabled=live||busy||temporary;
  storePreview.disabled=live||busy;
  dock.querySelector('small').textContent=privacyLabel(live,temporary);
  input.placeholder=live?'正在聆听…':'问参数、比价格，或说说你的要求';
  if(!live)dock.classList.remove('hearing');
  input.disabled=live||busy;dock.querySelector('[type=submit]').disabled=live||busy;
 },
 update({criteria,picks,selected,command}){
  if(selected!==undefined)selectedId=selected;
  if(criteria||command==='reset'){
   if(state.cat!==0||command==='reset')state.query='';
   state.criteria={...KeyMindEngine.initial(),...criteria};state.filter='全部';state.cat=0;
   state.view='list';state.page=0;state.detail=null;state.returnTo=null;
  }
  if(picks)applyPicks(picks,command==='swap');
  if((command==='compare'||command==='swap')&&count()===2){state.view='compare';state.cat=0;state.detail=null;}
  if(command==='back'||command==='next'){state.view='list';state.cat=0;state.detail=null;state.returnTo=null;}
  if(command==='next')state.page=(state.page+1)%Math.max(1,Math.ceil(state.total/pageSize));
  if(!picks&&!criteria&&(!command||command==='select')){
   if(selected!==undefined)for(const el of host.querySelectorAll('[data-model-id]'))el.dataset.selected=String(el.dataset.modelId===selectedId);
   return;
  }
  render();setRoute();
  if(criteria||['compare','back','next','reset'].includes(command))window.scrollTo(0,0);
 }
};
window.addEventListener('hashchange',()=>{window.KeyMindChat?.close();readRoute()});
readRoute();

})();
