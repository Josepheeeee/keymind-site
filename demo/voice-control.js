// 只操作当前可见的商品编号。模型只能指定位置，不能提供商品事实或任意操作。
(function(root){
  function apply({pair,picks,selected,comparing=false,namedId},{command,target},label=id=>id){
    const names=items=>items.map(label).join('、');
    const two=picks.length===2;
    const needTwo={notice:'对比栏还差'+(2-picks.length)+'款。可以说“加左边的”或“两款都加入”。'};
    if(command==='compare')return two?{comparing:true,notice:'正在对比'+names(picks)+'。'}:needTwo;
    if(command==='back')return {comparing:false,notice:'已回到筛选结果。'};
    if(command==='swap')return two?{comparing:true,picks:[...picks].reverse(),notice:'已交换左右两款。'}:needTwo;
    if(command==='clear')return {picks:[],comparing:false,notice:'已清空对比栏。'};
    const id=target==='selected'?selected:target==='left'?pair[0]:target==='right'?pair[1]:
      target==='named'&&command==='select'&&pair.includes(namedId)?namedId:null;
    const ids=target==='both'?pair:id?[id]:[];
    if(!ids.length)return {notice:'还没确定是哪款。请说“左边”或“右边”，也可以先说预算。'};
    if(target==='both'&&pair.length!==2)return {notice:'目前没有两款可供操作。'};
    if(command==='select'&&id)return {selected:id,notice:'已选中'+label(id)+(picks.includes(id)?'，已在对比栏。':'。可以说“把它加入对比”。')};
    if(command==='add'){
      const next=[...new Set([...picks,...ids])];
      if(next.length>2)return {notice:'对比栏已满。请先说“对比一下”，再指定移除哪款。'};
      const change=next.length===picks.length?'已在对比栏。':'已加入对比。';
      return {picks:next,selected:id||selected,notice:names(ids)+' '+change+(next.length===2?'可以说“对比一下”。':'还可以再加一款。')};
    }
    if(command==='remove'){
      const next=picks.filter(key=>!ids.includes(key));
      if(next.length===picks.length)return {notice:names(ids)+'不在对比栏。'};
      return {picks:next,comparing:false,notice:'已从对比栏移除'+names(picks.filter(k=>!next.includes(k)))+'。'};
    }
    return {notice:'请指定要选哪一款。'};
  }
  if(typeof module==='object')module.exports={apply};
  else root.KeyMindControl={apply};
})(globalThis);
