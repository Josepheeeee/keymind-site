// 只注入测试页。模型替身按转写返回固定增量，结果必须经页面原有工具方可展示。
window.runScheduling = async mode => {
  const store = KeyMindStore;
  const wait = ms => new Promise(resolve => setTimeout(resolve, Math.max(0, ms)));
  const paint = () => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)));
  const criteria = {maxFen: 50000, wireless: 'must'};
  const model = {
    '预算五百': {patch:{maxFen:50000}},
    '预算五百，必须无线': {patch:criteria},
    'dB 什么意思': {card:'dB'},
    '我还要带数字区的': {patch:{numpad:true}},
    '我不买左边那把': {ask:'选择保持不变'},
    '选左边': {command:'select', target:'left'},
    '选右边': {command:'select', target:'right'},
    '加进去': {command:'add', target:'selected'},
    '改成四百五': {patch:{maxFen:45000}},
    '改成四百': {patch:{maxFen:40000}},
    '一百以内': {patch:{maxFen:10000}},
  };
  // 标准答案独立写明。仅标为 read 的片段允许做无副作用的预取。
  const traces = [
    {steps:[
      {say:'预算五百，必须无线', read:true, partial:'预算五百', pause:500, count:310},
      {say:'dB 什么意思', read:true, lag:1650, count:310, reply:'分贝'},
      {say:'我还要带数字区的', read:true, count:102},
    ]},
    {base:criteria, steps:[
      {say:'我不买左边那把', read:true, partial:'选左边', reply:'选择保持不变', selected:null, picks:[]},
      {say:'选左边', selected:'K01', picks:[]},
      {say:'加进去', selected:'K01', picks:['K01']},
      {say:'选右边', selected:'K03', picks:['K01']},
      {say:'加进去', selected:'K03', picks:['K01','K03']},
    ]},
    {swap:true, steps:[
      {say:'选右边', reply:'商品位置变了', selected:'K03', picks:['K02','K01']},
    ]},
    {base:criteria, steps:[
      {say:'改成四百五', read:true, lag:2600, field:'price', stale:true},
      {say:'改成四百', read:true, field:'price', count:177},
    ]},
    {base:criteria, cancel:true, steps:[{say:'一百以内', read:true, lag:1450, stale:true}]},
  ];
  let calls=0, discarded=0, lost=0, finals=0;
  const latencies=[], failures=[], events=[];
  const invoke=(text, lag) => {
    calls++;
    return wait(lag).then(()=>model[text]);
  };
  const label=id=>KeyMindCatalog.find(p=>p.id===id).name;
  store.enable(false);
  for (const trace of traces) {
    store.update({command:'reset',criteria:trace.base||{},picks:[],selected:null});
    if(trace.swap)store.update({picks:['K01','K02'],selected:'K03',command:'compare'});
    store.status({temporary:true});
    await paint();
    const active = new Map(), jobs=[];
    let queue=Promise.resolve(), cancelled=false;
    const start=performance.now()+(trace.steps[0].pause||0);
    const run=async(step,index)=>{
      await wait(start+index*1000-(step.pause||0)-performance.now());
      const mark=store.snapshot(), lag=step.lag||550;
      const early=mode==='C' && step.read;
      const draft=step.partial||step.say;
      const preview=early?invoke(draft, lag):null;
      if(preview) jobs.push(preview);
      // 句中停顿短于定稿门限，后半句沿用同一编号。计时从整句末尾开始。
      if(step.pause)await wait(step.pause);
      const end=performance.now();
      if(trace.swap)jobs.push(wait(320).then(()=>store.update({command:'swap',picks:[...mark.picks].reverse()})));
      if(trace.cancel)jobs.push(wait(1000).then(()=>{cancelled=true;}));
      await wait(700+180);
      finals++;
      if(step.field)active.set(step.field,index);
      const stale=()=>cancelled||(step.field&&active.get(step.field)!==index);
      // 取消是使消费方失效，故意让已发请求晚到，并把它计入调用数。
      if(early&&draft!==step.say)discarded++;
      const ready=mode!=='A'&&step.read?
        (early&&draft===step.say?preview:invoke(step.say,lag)):null;
      queue=queue.then(async()=>{
        const result=await (ready||invoke(step.say,lag));
        if(stale()){discarded++;if(!step.stale)lost++;return;}
        if(step.stale)failures.push('过期写入 '+step.say);
        const before=store.snapshot();
        let message='';
        if(result.patch){
          store.update({criteria:{...before.criteria,...result.patch}});
          message='筛选后有 '+store.snapshot().total+' 款';
        }else if(result.card){
          message=KeyMindKnowledge.answer(result.card).summary;
        }else if(result.ask){
          message=result.ask;
        }else{
          message=KeyMindGuide.changed(mark.ids,before.ids,result.target,label);
          if(!message){
            const change=KeyMindControl.apply({...before,pair:before.ids},result,label);
            store.update({picks:change.picks,selected:change.selected,command:result.command});
            message=change.notice;
          }
        }
        store.status({text:message,temporary:true,transcript:step.say});
        await paint();
        const now=store.snapshot();
        const reply=document.querySelector('#storeAnswer .conclusion').innerText;
        const count=document.querySelector('.resultsLine')?.innerText;
        const ok=(!step.count||count?.includes('共 '+step.count+' 款'))&&
          (!step.reply||reply.includes(step.reply))&&
          (!('selected' in step)||now.selected===step.selected)&&
          (!step.picks||now.picks.join()===step.picks.join())&&!!reply;
        const ms=Math.round(performance.now()-end);
        if(!ok)failures.push([step.say,reply,count,now.selected,now.picks]);
        else if(!step.stale)latencies.push(ms);
        events.push([step.say,ms,!!ok]);
      });
    };
    await Promise.all(trace.steps.map(run));
    await queue;
    await Promise.all(jobs);
    if(trace.cancel&&store.snapshot().total!==310)failures.push('取消后状态改变');
  }
  const sorted=[...latencies].sort((a,b)=>a-b);
  const p=q=>sorted[Math.ceil(sorted.length*q)-1];
  const expected=traces.flatMap(t=>t.steps).filter(s=>!s.stale).length;
  if(events.length>expected)failures.push('多余提交');
  lost=Math.max(lost,expected-events.length);
  return {mode,finals,calls,discarded,lost,errors:failures.length,correct:sorted.length,
    p50:p(.5),p95:p(.95),events,failures};
};
