// 独立线程只接收商品和条件。采音、转写和界面都不在此执行。
function installRanking(scope, engine) {
  let products=[];
  scope.onmessage=({data})=>{
    if(data.type==='init'){ products=data.products;return; }
    if(data.type!=='search')return;
    const {id,criteria}=data;
    try {
      scope.postMessage({id,ids:engine.rank(products,criteria).map(item=>item.id)});
    } catch {
      scope.postMessage({id,error:true});
    }
  };
}
if(typeof importScripts==='function'){
  importScripts('engine.js');
  installRanking(self,self.KeyMindEngine);
}
