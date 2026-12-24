// 商品事实只从 public/catalog.js 读取。页面需要的派生值不写回原目录。
(function(root, source) {
  const boards=source.map(item=>{
    const name=item.name.split(' ')[0];
    const tint=item.color+'38';
    const quietLabel=item.quiet===true?'静音轴':item.quiet===false?'非静音轴':'暂未核实';
    return Object.freeze({
      ...item, code:item.layout, priceFen:item.price*100, pad:item.numpad,
      tint, wash:tint, tag:name, quietLabel, desc:item.layout+' · '+item.switchName,
      spec:[item.layout,item.switchName,item.numpad?'有':'无','暂未核实',
        item.wireless?'支持无线':'仅有线','暂未核实','暂未核实',name,'暂未核实'],
    });
  });
  if (typeof module==='object') module.exports=Object.freeze(boards);
  else root.KeyMindCatalog=Object.freeze(boards);
})(globalThis,typeof module==='object'?require('../public/catalog.js'):catalog);

// 色板只是筛选控件的代表色，商品图仍使用各自的目录色值。
if(typeof window==='object'){
  const palette={白色:'#f8f8f4',黑色:'#33383e',灰色:'#a3abb5',蓝色:'#7baadd',绿色:'#75b898',紫色:'#b09bde',
    粉色:'#eeabc5',红色:'#d5676b',橙色:'#e4a462',金色:'#cfb472',棕色:'#ae795d'};
  window.KeyMindColors={
    names:Object.keys(palette),
    toggle(current,color){
      if(!color)return null;
      const next=new Set(current);
      if(next.has(color))next.delete(color);else next.add(color);
      return next.size?[...next]:null;
    },
    buttons(current){
      return ['',...Object.keys(palette)].map(color=>{
        const active=color?!!current?.includes(color):!current?.length;
        const dot=color?'<i aria-hidden="true" style="background:'+palette[color]+'"></i>':'';
        return '<button data-color="'+color+'" aria-pressed="'+active+'">'+dot+(color||'颜色不限')+'</button>';
      }).join('');
    }
  };
}
