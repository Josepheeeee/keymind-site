// 只读评审样本。所有勾选都留在对话中，明确确认后才交给对比页。
(() => {
  'use strict';
  const sessions = new Map();
  const questions = ['办公室桌子小，还要录数字。', '这两套键帽的外观和高度有什么不同？', '想按起来轻一点，也想看看行程。'];

  function explain(category, pair, other) {
    if (category === 0) {
      const [narrow, wide] = [...pair].sort((a,b) => a.width - b.width);
      const pad = pair.find(item => item.pad);
      return [
        narrow.name + ' 的机身窄 ' + (wide.width - narrow.width) + ' mm。' +
          (pad ? '经常录数字可看带独立数字区的' + pad.name + '。' : '两款都没有独立数字区。') +
          '两款整机声级均未核实。',
        other.width + ' mm 宽，' + (other.pad ? '有独立数字区，机身也更宽。' :
          other.spec[4] === '有线' ? '仅有线，没有独立数字区。' : '支持无线，没有独立数字区。')
      ];
    }
    if (category === 1) {
      return [
        pair.map(v => v.name + '是' + v.spec[0].split(' · ')[1] + '配色，' + v.spec[1]).join('。') +
          '。键位覆盖图待核实，不能只凭键数判断适配。',
        other.spec[0] + '，' + other.spec[1] + '，' + other.spec[2] + '。键位图待核实。'
      ];
    }
    const [light, heavy] = [...pair].sort((a,b) => a.force - b.force);
    return [
      light.name + ' 的触发压力比' + heavy.name + '小 ' + (heavy.force - light.force) +
        ' gf。触发行程越短不代表压力越小。声音和录制配置待核实。',
      other.spec[0] + '，' + other.spec[1] + '，触发行程 ' + other.spec[2] + '。按包装出售，单价仅供折算。'
    ];
  }

  // 只演示三条可复现的对话。商品由本地样本提供，未调用在线模型。
  window.openGuideDemo = ({category,slots,items,prior,direct,draw,apply}) => {
    if (document.getElementById('guideDemo')) return;
    const key = [direct?'pair':'start',category,...slots].join('/');
    const saved = sessions.get(key);
    const context = {only:saved?.only||false,closed:new Set(saved?.closed||[])};
    let selected = saved?.selected.slice() || [...slots];
    const dialog = document.createElement('dialog');
    dialog.id='guideDemo';
    dialog.setAttribute('aria-labelledby','guideTitle');
    dialog.innerHTML='<header><h2 id="guideTitle">AI 选购助手 <small>内部演示版</small></h2><button data-guide="close" aria-label="关闭助手">×</button></header>'+
      '<section class="gd-body"><p class="gd-note">固定对话示例 · 商品与报价为虚构数据，尚未接入真实 AI 和商品库</p>'+
      '<p class="gd-query">'+questions[category]+'</p>'+
      '<div class="gd-answer"></div><div class="gd-grid"></div></section><footer></footer>';
    const answer=dialog.querySelector('.gd-answer');
    const grid=dialog.querySelector('.gd-grid');
    const footer=dialog.querySelector('footer');
    const extra=()=>items.findIndex((_,i)=>!selected.includes(i));
    const match=()=>prior.every(v=>v&&selected.some(i=>items[i].name===v));
    function paint(){
      const [explanation,reason]=explain(category,selected.map(i=>items[i]),items[extra()]);
      const heading=direct?'你的两款':'先看这两款';
      answer.innerHTML='<small>同类样本 '+items.length+' 款 · 未限定预算 · '+heading+'</small>'+
        '<p>'+explanation+'</p><p class="gd-alt"><b>还可以看　'+items[extra()].name+'</b>　'+reason+'</p>';
      grid.innerHTML=draw(selected,context);
      grid.querySelectorAll('[data-replace]').forEach(b=>b.setAttribute('aria-haspopup','false'));
      footer.innerHTML='<div class="gd-other"><strong>备选　'+items[extra()].name+'</strong>'+
        '<button data-guide-replace="0">换到左边</button><button data-guide-replace="1">换到右边</button></div>'+
        (match()?'<button class="primary" data-guide="close">返回原页面</button>':'<button class="primary" data-guide="save">加入我的对比</button>');
    }
    function persist(){
      dialog.close();
      apply([...selected]);
    }
    dialog.addEventListener('click',e=>{
      const button=e.target.closest('button');
      if(!button)return;
      const d=button.dataset;
      if(d.want!==undefined)return;
      e.stopPropagation();
      if(d.guide==='close'){dialog.close();return}
      if(d.guide==='cancel'){paint();return}
      if(d.guide==='confirm'){persist();return}
      if(d.guide==='save'){
        const names=selected.map(i=>items[i].name);
        if(!prior.some(n=>n&&!names.includes(n))){
          const fixed=prior.findIndex(n=>n&&names.includes(n));
          if(fixed>=0&&names[fixed]!==prior[fixed])selected.reverse();
          persist();return;
        }
        footer.innerHTML='<span>原选择　'+prior.filter(Boolean).join(' ＋ ')+'<br>新选择　'+names.join(' ＋ ')+'</span>'+
          '<div><button data-guide="cancel">取消</button><button class="primary" data-guide="confirm">确认替换</button></div>';
        footer.querySelector('[data-guide="cancel"]').focus();return;
      }
      if(d.replace!==undefined){
        const side=Number(d.replace);
        footer.innerHTML='<span>将'+(side?'右':'左')+'侧的 '+items[selected[side]].name+' 换成 '+items[extra()].name+'？</span><div><button data-guide="cancel">取消</button><button class="primary" data-guide-replace="'+side+'">换入备选</button></div>';
        return;
      }
      if(d.guideReplace!==undefined){
        const other=extra();
        selected[Number(d.guideReplace)]=other;
        paint();dialog.scrollTop=0;
      }
    });
    dialog.addEventListener('change',e=>{
      if(e.target.id==='guideOnly'){
        const y=dialog.scrollTop;
        context.only=e.target.checked;paint();
        dialog.querySelector('#guideOnly').focus({preventScroll:true});
        dialog.scrollTop=y;
      }
    });
    dialog.addEventListener('toggle',e=>{
      const el=e.target;
      if(!el.isConnected||!el.classList.contains('groupBlock'))return;
      const id=category+'-'+el.dataset.group;
      if(el.open)context.closed.delete(id);else context.closed.add(id);
    },true);
    dialog.addEventListener('close',()=>{
      sessions.set(key,{selected:[...selected],only:context.only,closed:[...context.closed],y:dialog.scrollTop});
      dialog.remove();
    });
    paint();document.body.append(dialog);dialog.showModal();dialog.scrollTop=saved?.y||0;
  };
})();
