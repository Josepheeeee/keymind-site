// 每个会话独立保存，此处只保留已提交文字和选购状态，录音由独立模块按更短期限管理。
(function(root){
  const prefix='keymind.dialogue.v1.';
  const lifetime=90*86400000;
  const cache=new Map();
  let available=true;
  function list(){
    try{
      const keys=Object.keys(localStorage).filter(key=>key.startsWith(prefix));
      for(const key of keys){
        try{
          const row=JSON.parse(localStorage.getItem(key));
          if(!available&&cache.has(row?.id)&&cache.get(row.id).updated>=row.updated)continue;
          if(!row||key!==prefix+row.id||!Number.isFinite(row.updated)||!Array.isArray(row.messages)||
            !row.messages.every(m=>typeof m.text==='string'&&typeof m.summary==='string'))continue;
          if(Date.now()-row.updated>lifetime){localStorage.removeItem(key);continue;}
          cache.set(row.id,row);
        }catch{continue;}
      }
      if(available)for(const id of cache.keys())if(!localStorage.getItem(prefix+id))cache.delete(id);
    }catch{available=false;}
    return [...cache.values()].sort((a,b)=>b.updated-a.updated);
  }
  function save(id,messages,criteria,picks,selected){
    id=id||crypto.randomUUID();
    const row={id,updated:Date.now(),criteria,picks:[...picks],selected,
      messages:messages.map(({text,answer,summary,clarify,showPair,kind})=>({text,answer,summary,clarify,showPair,kind}))};
    cache.set(id,row);
    try{localStorage.setItem(prefix+id,JSON.stringify(row));}
    catch{available=false;}
    return id;
  }
  function remove(id){
    try{localStorage.removeItem(prefix+id);}
    catch{available=false;return false;}
    cache.delete(id);
    return true;
  }
  function conditions(data){
    // 页面存储可能来自旧版本或被手动修改。只恢复可验证的筛选值。
    const c=KeyMindEngine.initial();
    for(const k of ['minFen','maxFen'])if(Number.isSafeInteger(data?.[k])&&data[k]>=0)c[k]=data[k];
    for(const k of ['numpad','quiet'])if(typeof data?.[k]==='boolean')c[k]=data[k];
    if(['must','wiredOnly'].includes(data?.wireless))c.wireless=data.wireless;
    if(KeyMindCatalog.some(p=>p.layout===data?.layout))c.layout=data.layout;
    if(Array.isArray(data?.colors)){
      const colors=KeyMindColors.names.filter(n=>data.colors.includes(n));
      if(colors.length)c.colors=colors;
    }
    if(Array.isArray(data?.preferences)){
      c.preferences=[...new Set(data.preferences.filter(v=>['quiet','price','wireless'].includes(v)))];
      if(data.equalPriorityGroups?.length&&c.preferences.length>1)c.equalPriorityGroups=[c.preferences];
    }
    return c;
  }
  list();
  root.KeyMindHistory={list,save,remove,conditions,get available(){return available;}};
})(globalThis);
