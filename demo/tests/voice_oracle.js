// 测试标签独立于引擎。每个动作窗口截止时，核全库编号、解释意图和条件字段。
const Session=require('../session');
const rows=require('../directory');
const cases=[
  [null, false, [[500,false],[500,true],[450,true]]],
  [450,true, [[450,false],[450,true]]],
  [500,true, [[500,true,'ask'],[500,false,'prefer']]],
  [470,false, [[470,true]]],
  [450,true, [[null,true],[450,true,'cancel']]],
  [500,true, [[500,true,'hold']]]
];
const set=list=>list.map(p=>p.id).sort().join(',');
const truth=new Map();
function score(sample){
  const [max,wire,steps]=cases[sample.task];
  const s=new Session(rows);
  s.patch({maxFen:max===null?null:max*100,wireless:wire?'must':null});
  s.prior=[];
  const round=s.begin(), trace=[], errors=[];
  let last='', t=0, n=0, cancelled=false;
  for(const [index,[amount,must,kind]] of steps.entries()){
    const stop=sample.ends[index];
    const key=[amount,must].join('/');
    if(!truth.has(key))truth.set(key,set(rows.filter(p=>(amount===null||p.price<=amount)&&(!must||p.wireless))));
    const expected=truth.get(key);
    const match=()=>{
      const c=s.current;
      return set(s.matches)===expected && c.maxFen===(amount===null?null:amount*100) &&
        c.minFen===null && c.numpad===null && c.wireless===(must?'must':null) &&
        c.preferences.join()===(kind==='prefer'?'wireless':'') &&
        (!!s.question)===(kind==='ask') && cancelled===(kind==='cancel');
    };
    const priorState=JSON.stringify(s.current);
    while(n<sample.events.length && sample.events[n].at<stop){
      const event=sample.events[n++];
      s.segment(round,event);
      if(s.control==='cancel'){s.cancel();cancelled=true;}
      const state=JSON.stringify(s.current);
      if(state!==last){last=state;t=event.at;}
    }
    const ok=match() && (kind!=='hold'||priorState===last||last==='');
    trace.push(Number(ok));
    if(!ok)errors.push({i:index+1,max:s.current.maxFen,wire:s.current.wireless,
      question:!!s.question,rows:s.matches.length,at:t});
  }
  return {trace,errors};
}
const items=JSON.parse(require('node:fs').readFileSync(0,'utf8'));
console.log(JSON.stringify(items.map(score)));
