// 内部演示的虚构版本。参考金额使用人民币分，声级使用相同测量条件的样本值。
(function(root) {
  const products = [
    {id:'甲',name:'雾屿 75',code:'MIST', layout:'75%',color:'雾蓝白',priceFen:45900,db:36,wireless:true,numpad:false, switchName:'轻羽线性轴',tint:'#e9eff8'},
    {id:'乙',name:'松岚 98',code:'PINE', layout:'98%',color:'鼠尾草绿',priceFen:47900,db:37,wireless:true,numpad:true, switchName:'轻羽线性轴',tint:'#e9f0ea'},
    {id:'丙',name:'琥珀 68',code:'AMBER',layout:'65%',color:'炭黑橙',priceFen:29900,db:45,wireless:true,numpad:false, switchName:'轻羽线性轴',tint:'#f6eee4'},
    {id:'丁',name:'霞光 98',code:'DAWN', layout:'98%',color:'薰衣草紫',priceFen:52900,db:34,wireless:true,numpad:true, switchName:'轻羽线性轴',tint:'#f1ebf6'},
    {id:'戊',name:'薄荷 75',code:'MINT', layout:'75%',color:'薄荷青',priceFen:39900,db:39,wireless:false,numpad:false, switchName:'轻羽线性轴',tint:'#e4f3f1'}
  ].map(Object.freeze);
  if (typeof module === 'object') module.exports = products;
  else root.KeyMindCatalog = products;
})(globalThis);
