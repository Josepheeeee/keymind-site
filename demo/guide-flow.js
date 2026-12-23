// Globex 风格工具只读当前已确认的页面事实。不要把型号、整段历史或录音当作分类提示。
(function(root){
  'use strict';
  const names={fact:'核对商品参数',filter:'筛选商品',question:'需要确认',lookup:'查知识库',explain:'解释当前参数',
    recall:'回查本次对话',value:'核对差价',select:'选定商品',add:'加入对比',remove:'移出对比',
    compare:'比较商品',swap:'交换位置',clear:'清空对比',back:'回到候选',next:'换一批',
    finish:'语音结束',cancel:'取消',undo:'撤销筛选',reset:'重置筛选'};
  const valid=key=>Object.hasOwn(names,key);
  function context(mark,picks,selected,last){
    return {focus:mark.context?.field||'',visible:Math.min(2,mark.ids.length),picked:picks.length,
      selected:!!selected,last:valid(last)?last:''};
  }
  function intent(entry){
    if(entry?.knowledge)return 'lookup';
    const result=entry?.interpretation;
    if(result?.question)return 'question';
    if(valid(result?.command))return result.command;
    return result?.actions?.length||entry?.change?'filter':'';
  }
  function stage(kind,combined=false){
    return combined?'筛选商品 · 查知识库':valid(kind)?names[kind]:'';
  }
  function localCard(text,knowledge){
    const card=knowledge.answer(text);
    if(!card)return null;
    // “无线”“静音轴”单独出现时，可能是选购条件，交给带会话信息的模型判断。
    const term=text.normalize('NFKC').toLowerCase().replace(/[\s。，！？?!]/g,'');
    const exact=card.keywords.some(k=>k.toLowerCase().replace(/\s/g,'')===term);
    if(exact&&['wireless','numpad','silent','layout','budget','feel'].includes(card.id))return null;
    return card;
  }
  function recall(topic,{tags,picks,selected,comparing}){
    const pair=picks.length?'对比栏里有 '+picks.join(' 和 ')+'。':'对比栏还是空的。';
    if(topic==='selection'){
      const choice=selected?'当前选中的是 '+selected+'。':'这次还没单独选定商品。';
      return comparing&&picks.length===2?pair+choice:choice;
    }
    if(topic==='picks')return pair;
    if(topic==='budget'){
      const amount=tags.filter(([key])=>key==='minFen'||key==='maxFen').map(([,value])=>value);
      return amount.length?'你现在的预算是'+amount.join('、')+'。':'这次还没限定预算。';
    }
    return tags.length?'你现在的要求是'+tags.map(([,value])=>value).join('、')+'。':'目前没有筛选条件。';
  }
  function productFact(pair,target,topic,selected,focus){
    const item=target==='selected'?selected:target==='left'?pair[0]:target==='right'?pair[1]:
      pair.length===1?pair[0]:pair.find(p=>p.name===focus?.name);
    if(!item)return '你问的是哪一款？可以打开详情，或说一下位置。';
    const {numpad,wireless,layout,switchName,priceFen,priceExpired}=item;
    const facts={
      numpad:typeof numpad==='boolean'?(numpad?'有':'没有')+'独立数字区':null,
      wireless:typeof wireless==='boolean'?(wireless?'支持无线，具体协议还未核实':'只支持有线连接'):null,
      layout:layout&&'用的是 '+layout+' 配列',
      switch:switchName&&'用的是'+switchName,
      price:!priceExpired&&Number.isSafeInteger(priceFen)&&priceFen>0?'的示例报价为 '+priceFen/100+' 元':null,
    };
    return item.name+' '+(facts[topic]||'的这项参数还未核实')+'。\n依据 · 当前页面的商品详情，使用演示数据。';
  }
  // 双列模型协议把“第二款”与“右边”都编码为 right。三列总览需要区分序号和方位。
  function positions(mark,target,text){
    const row=mark.visibleIds||mark.ids;
    if(target==='named')return row;
    const q=text.normalize('NFKC').replace(/\s/g,'');
    if(row.length>2&&target==='right'&&(q.includes('第二')||q.includes('第2'))){
      return q.includes('右')?[]:row.slice(0,2);
    }
    return mark.ids;
  }
  const api={context,intent,stage,localCard,recall,productFact,positions};
  if(typeof module==='object')module.exports=api;
  else root.KeyMindFlow=api;
})(globalThis);
