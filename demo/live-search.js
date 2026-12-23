// 一次只让最新条件生效。取消查询与关闭麦克风互相独立。
(function(root){
  function spawn(){
    if(location.protocol!=='file:')return new Worker('rank-worker.js');
    // 双击打开时无法从 file:// 导入 worker，复用页面已加载的同一套函数。
    const source='('+installRanking.toString()+')(self,('+KeyMindEngine.factory.toString()+')())';
    const url=URL.createObjectURL(new Blob([source],{type:'text/javascript'}));
    try {return new Worker(url);} finally {URL.revokeObjectURL(url);}
  }
  class LiveSearch {
    constructor(products,notify,createWorker=spawn){
      this.products=products.map(({id,priceFen,numpad,wireless,quiet,layout,colorFamily,db})=>({id,priceFen,numpad,wireless,quiet,layout,colorFamily,db}));
      this.notify=notify;
      this.createWorker=createWorker;
      this.serial=0;
      this.current=null;
      this.worker=null;
    }
    warm(){
      if(this.worker)return;
      const worker=this.worker=this.createWorker();
      worker.onmessage=({data})=>{
        if(worker!==this.worker||data.id!==this.current?.id)return;
        if(data.error||!Array.isArray(data.ids)){this.fail();return;}
        const job=this.current;
        this.clear();
        this.notify(job,data.ids);
      };
      worker.onerror=event=>{
        event.preventDefault?.();
        if(worker===this.worker)this.fail();
      };
      worker.postMessage({type:'init',products:this.products});
    }
    start(round,revision,criteria){
      if(this.current?.round===round&&this.current.revision===revision)return;
      if(this.current)this.stop();
      const id=++this.serial;
      this.current={id,revision,round};
      try{
        this.warm();
        this.slow=setTimeout(()=>{
          if(this.current?.id===id)this.notify(this.current,null,'slow');
        },350);
        this.deadline=setTimeout(()=>{if(this.current?.id===id)this.fail();},5000);
        this.worker.postMessage({type:'search',id,criteria});
      }catch{this.fail();}
    }
    fail(){
      const job=this.current;
      this.stop();
      if(job)this.notify(job,null,'error');
    }
    clear(){
      clearTimeout(this.slow);clearTimeout(this.deadline);this.current=null;
    }
    stop(){
      this.clear();
      const old=this.worker;this.worker=null;
      old?.terminate();
    }
  }
  if(typeof module==='object')module.exports=LiveSearch;
  else root.KeyMindLiveSearch=LiveSearch;
})(globalThis);
