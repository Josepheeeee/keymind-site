// 仅由隔离 Chrome 注入。所有正式结果都回到原连续语音队列。
window.installMatrix = (mode,parts) => {
  const capture=KeyMindSpeech.start.bind(KeyMindSpeech);
  const original=window.fetch;
  const events=window.matrix={bridges:[],calls:[],hits:0,invalidated:0,changes:[],failures:[],rebased:0};
  const stamp=()=>performance.now();
  const snapshot=()=>KeyMindStore.snapshot();
  const previous=()=>KeyMindHistory.list()[0]?.messages.at(-1);
  let cache=null, active=true, serial=Promise.resolve(), index=0;
  function clear(){
    if(cache){
      events.invalidated++;
      cache.controller.abort();
      cache=null;
    }
  }
  function query(path,opts,early){
    const row={early,start:stamp()};
    events.calls.push(row);
    return original(path,opts).then(async response=>{
      row.status=response.status;
      const body=await response.json();
      row.end=stamp();
      row.kind=body.command||(body.question?'question':'filter');
      return {body,status:response.status};
    }).catch(error=>{row.status=error.name;row.end=stamp();return null;});
  }
  function prepare(text,id){
    // 不对待澄清、局部近音假设或已有词卡做提前请求。
    const last=previous();
    if(!active||index!==id||last?.clarify||KeyMindFlow.probe(text)||KeyMindFlow.localCard(text,KeyMindKnowledge))return;
    const mark=snapshot();
    const context=KeyMindFlow.context({...mark,context:KeyMindGuide.context()},mark.picks,mark.selected,last?.kind);
    const body=JSON.stringify({text,current:mark.criteria,clarify:'',spoken:true,context,
      hasSelected:!!mark.selected,comparing:mark.compare});
    clear();
    const controller=new AbortController();
    const result=query('/api/intent',{method:'POST',headers:{'Content-Type':'application/json',
      'X-KeyMind-Mode':'deepseek'},credentials:'omit',redirect:'error',body,
      signal:AbortSignal.any([controller.signal,AbortSignal.timeout(15000)])},true);
    cache={result,body,controller,revision:mark.revision,id};
  }
  window.fetch=async (path,opts)=>{
    if(path!=='/api/intent')return original(path,opts);
    if(cache&&cache.id===index-1&&cache.body===opts.body&&cache.revision===snapshot().revision){
      const job=cache; cache=null;
      const result=await job.result;
      if(!active||opts.signal.aborted)throw new DOMException('stale','AbortError');
      if(result?.status===200){
        events.hits++;
        return Response.json(result.body);
      }
    }
    clear();
    const result=await query(path,opts,false);
    if(!result)throw new Error('intent failed');
    return Response.json(result.body,{status:result.status});
  };
  // 单独的版本归因对照。仅记录连续语音提交时由本页更新造成的直接版本变更。
  const update=KeyMindStore.update, links=new Map();
  KeyMindStore.update=function(change){
    const before=snapshot();
    const ret=update.call(this,change);
    const after=snapshot();
    if(active&&change.criteria&&!change.command&&before.selected===after.selected&&
        JSON.stringify(before.picks)===JSON.stringify(after.picks)&&before.query===after.query)
      links.set(before.revision,after.revision);
    events.changes.push({at:stamp(),from:before.revision,to:after.revision,count:after.total,
                         selected:after.selected,picks:after.picks});
    return ret;
  };
  window.matrixAdvance=(mark,now,out)=>{
    if(!active||out.command||out.question||!out.actions?.length||mark.prompt||mark.context?.field||
        mark.compare||now.compare||mark.query!==now.query||links.get(mark.revision)!==now.revision)return false;
    events.rebased++;
    return true;
  };
  window.KeyMindSpeech={...KeyMindSpeech};
  KeyMindSpeech.start=async options=>{
    const route=(final,text,seg)=>{
      const id=index;
      if(final)index++;
      const at=stamp();
      const emit=accepted=>{
        if(!active||!accepted)return;
        if(final)options.onResult({...seg,text:accepted});
        else prepare(accepted,id);
      };
      if(mode==='A'){if(final)emit(text);return;}
      serial=serial.then(async()=>{
        if(!active)return;
        const answer=await window.upstream(final,text);
        events.bridges.push({id,final,elapsed:Math.round(stamp()-at),status:answer.status,
                             forwarded:!!answer.text,edited:!!answer.text&&answer.text!==text});
        if(final&&cache&&JSON.parse(cache.body).text!==answer.text)clear();
        emit(answer.text);
      }).catch(e=>events.failures.push(e.name));
    };
    const preview=text=>{options.onPreview?.(text);if(text)route(false,text);};
    const result=seg=>{if(seg.final)route(true,seg.text,seg);};
    const stop=()=>{active=false;clear();};
    options.signal.addEventListener('abort',stop,{once:true});
    if(!parts)return capture({...options,onPreview:preview,onResult:result});
    const start=events.start=stamp()+80;
    const schedule=(time,fn)=>setTimeout(()=>{if(active)fn();},Math.max(0,start+time-stamp()));
    parts.forEach((p,id)=>{
      // 用实测有声区间合成音量回调，不读取真实麦克风。
      for(let t=p.start;t<p.end;t+=100)schedule(t,()=>options.onLevel(.12));
      schedule(p.end,()=>options.onLevel(0));
      for(const [ms,text] of p.drafts)schedule(ms,()=>preview(text));
      schedule(p.final,()=>{preview('');result({id,text:p.text,final:true});});
    });
    return {cancel:stop,finish:async()=>stop()};
  };
};
