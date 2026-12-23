// 离线草图。只用局部几何与半透明叠色，同一幅图可在列表和对比区重复出现。
function keycapArt(index) {
  const palettes = [
    ['#1e5548', '#fff3d8', '#accda4', '#f0964d', '#224e40'],
    ['#e56854', '#ffedcf', '#ffc757', '#fc9265', '#893936'],
    ['#243e65', '#f4f9ff', '#b8d8ed', '#79acca', '#193a60']
  ];
  const colors = palettes[index] || palettes[0];
  const motifs = [
    '<path d="M0-24 15-6H9L22 9H8L18 18H-18L-8 9H-22L-9-6H-15Z"/><rect x="-3" y="14" width="6" height="10"/>',
    '<path d="M-18 5a18 18 0 0 1 36 0Z"/><path d="M-22 11H22M-14 19H14M0-19V-24M-17-11l-4-4M17-11l4-4" stroke="currentColor" stroke-width="4" stroke-linecap="round"/>',
    '<path d="M-16 13a10 10 0 1 1 1-20 14 14 0 0 1 27-1 11 11 0 1 1 3 21Z"/><path d="M-9 21H10" stroke="currentColor" stroke-width="4" stroke-linecap="round"/>'
  ];
  const legends = [
    '<path d="M-12-16H-5V-2L7-16H16L2-1 17 16H8L-5 1V16H-12Z"/>',
    '<path d="M-11-16H12V-10H-4V-3H10V3H-4V10H12V16H-11Z"/>',
    '<path d="M-16-16H-8L0-3 8-16H16L4 3V16H-4V3Z"/>'
  ];
  const positions = [[174,42], [276,68], [124,96], [226,122]];
  const plane = 'matrix(.98 .25 -.48 .515 0 0)';
  const shadow = positions.map(([x,y]) =>
    `<g transform="translate(${x+3} ${y+35}) ${plane}" fill="#182433">
      <rect x="-56" y="-56" width="112" height="112" rx="17" opacity=".035"/>
      <rect x="-53" y="-53" width="106" height="106" rx="15" opacity=".055"/>
      <rect x="-49" y="-49" width="98" height="98" rx="13" opacity=".12"/>
    </g>`).join('');
  const caps = positions.map(([x,y], i) => {
    const ink = i === 0 ? '#fff9e9' : colors[4];
    const legend = i === 3 ? (motifs[index] || motifs[0]) : legends[i];
    return `<g transform="translate(${x} ${y})" fill="${colors[i]}">
      <g transform="translate(0 28) ${plane}">
        <rect x="-50" y="-50" width="100" height="100" rx="12"/>
        <rect x="-50" y="-50" width="100" height="100" rx="12" fill="#131e2b" opacity=".34"/>
      </g>
      <path d="M-59 11Q-65 12-64 18L-68 39Q-70 46-61 49L14 68Q23 70 29 64L67 24Q71 19 67 15L58-10Z"/>
      <path d="M-59 11Q-65 12-64 18L-68 39Q-70 46-61 49L14 68Q23 70 29 64L67 24Q71 19 67 15L58-10Z" fill="#101e31" opacity=".16"/>
      <path d="M19 27L20 68Q25 68 29 64L67 24Q71 19 67 15L58-10Z" fill="#101a29" opacity=".21"/>
      <path d="M15 30 16 67Q21 69 24 66L21 26Z" fill="#fff" opacity=".11"/>
      <path d="M-62 21-65 42Q-65 46-59 47L10 64" fill="none" stroke="#fff" opacity=".15" stroke-width="2"/>
      <g transform="${plane}">
        <rect x="-44" y="-44" width="88" height="88" rx="12" stroke="${colors[i]}" stroke-width="3"/>
        <rect x="-44" y="-44" width="88" height="88" rx="12" stroke="#fff" stroke-width="2" stroke-opacity=".41"/>
        <path d="M-41 26V-29Q-41-41-28-41H29Q38-41 40-34Q-12-40-31-20Q-38-12-41 26Z" fill="#fff" opacity=".21"/>
        <path d="M-36 32Q0 43 42 6V29Q42 41 30 41H-25Q-35 41-36 32" fill="#fff" opacity=".10"/>
        <g fill="${ink}" color="${ink}">${legend}</g>
      </g>
    </g>`;
  }).join('');
  return `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 400 200" aria-hidden="true">${shadow}${caps}</svg>`;
}

function switchArt(index) {
  const [light,mid,dark,deep] = [
    ['#91f0d4','#24b299','#16756b','#104c4b'],
    ['#e3ceff','#b595eb','#7961b4','#493e76'],
    ['#ffe499','#ffac32','#cb681d','#823c20']
  ][index] || ['#91f0d4','#24b299','#16756b','#104c4b'];
  const plane = 'matrix(.91 .36 -.66 .44 0 0)';
  const cross = 'M-6-20H6V-6H20V6H6V20H-6V6H-20V-6H-6Z';
  const pins = [[-49,117],[45,125]].map(([x,y]) =>
    `<g transform="translate(${x} ${y})">
      <path d="M-6 0H7V38L2 46H-3L-6 41Z" fill="#89502b"/>
      <path d="M-5 0H3V42L0 45H-3L-5 40Z" fill="#e8ad57"/>
      <path d="M-4 9H-1V42H-4Z" fill="#fff1ad"/>
      <path d="M-5 26 3 23V32L-5 36Z" fill="#ffdf94"/>
    </g>`).join('');
  const spring = [0,5,10,15,20].map(d =>
    `<ellipse cy="${d+64}" rx="19" ry="9" fill="none" stroke="#845d3a" stroke-width="3"/>
     <path d="M-19 ${d+64}a19 9 0 0 0 34 6" fill="none" stroke="#ffe2a0" stroke-width="2"/>`).join('');
  const latches = [-1,1].map(sign =>
    `<g transform="scale(${sign} 1) translate(43 83) skewY(-26)">
      <path d="M-14-8H14V22L10 30H-10L-14 24Z" fill="#d6ecf2" fill-opacity=".57" stroke="#7093a4"/>
      <path d="M-10-7H10V18H-10Z" fill="#466276" fill-opacity=".48"/>
      <path d="M-8-6H8V11H-8Z" fill="#eafaff" fill-opacity=".78"/>
      <path d="M-13-9H14M-10 25H10" stroke="#fff" stroke-width="2"/>
      <path d="M-7 13H8V17H-7Z" fill="${deep}"/>
    </g>`).join('');
  return `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 400 200" aria-hidden="true">
    <g transform="translate(200 10)" stroke-linejoin="round">
      <g fill="#243442">
        <ellipse cy="166" rx="85" ry="17" opacity=".035"/>
        <ellipse cy="166" rx="70" ry="13" opacity=".065"/>
        <ellipse cy="166" rx="49" ry="9" opacity=".09"/>
      </g>
      ${pins}
      <path d="M-14 126H14V159Q0 169-14 158Z" fill="${dark}"/>
      <path d="M0 134H14V159L0 163Z" fill="${deep}"/>
      <path d="M-76 86 77 82 70 120 10 151-69 120Z" fill="${mid}" stroke="${dark}"/>
      <path d="M11 115 77 82 70 120 10 151Z" fill="${dark}"/>
      <path d="M-69 120 10 151 70 120 65 126 10 156-65 126Z" fill="${deep}"/>
      <path d="M-57 114-28 125V118L-57 107ZM30 131 57 118V111L30 124Z" fill="${deep}" opacity=".78"/>
      <path d="M-92 66 92 67V85L14 127-92 85Z" fill="${dark}" stroke="${deep}"/>
      <path d="M-92 73 14 115V125L-92 83Z" fill="${mid}"/>
      <path d="M-90 76 14 117 90 78" fill="none" stroke="${light}" stroke-width="2"/>
      <g transform="translate(0 70) ${plane}">
        <rect x="-59" y="-59" width="118" height="118" rx="5" fill="${light}" stroke="${dark}" stroke-width="2"/>
        <rect x="-51" y="-51" width="102" height="102" rx="7" fill="${deep}"/>
        <rect x="-44" y="-44" width="88" height="88" rx="6" fill="${dark}"/>
      </g>
      <path d="M-74 62-17 31 75 59 14 96Z" fill="#edfaff" opacity=".36"/>
      <path d="M24 69V50L56 62V85M-59 69V51L-40 59V85" stroke="#b27936" fill="none" stroke-width="7"/>
      <path d="M24 69V49L56 61M-59 69V50L-40 58" stroke="#ffe69b" fill="none" stroke-width="3"/>
      ${spring}
      <path d="M-90 66-68 39 68 38 90 66V76L14 115-90 74Z" fill="#b6d6e0" fill-opacity=".48" stroke="#6d8a98" stroke-width="1.5"/>
      <path d="M-68 41 11 74 14 113-89 73Z" fill="white" opacity=".36"/>
      <path d="M11 74 67 43 89 71 14 112Z" fill="#64859c" opacity=".28"/>
      <path d="M-66 42-83 68 13 106 84 70 66 43M13 78V107" fill="none" stroke="#fff" opacity=".83" stroke-width="2.5"/>
      <path d="M-57 49-65 75-58 78-50 51M-12 66-16 94-7 98-5 70M51 51 63 80 68 77 58 47" fill="#fff" opacity=".47"/>
      ${latches}
      <g transform="translate(0 43) ${plane}">
        <rect x="-45" y="-45" width="90" height="90" rx="7" fill="#def1f6" fill-opacity=".86" stroke="#829fac" stroke-width="2"/>
        <rect x="-42" y="-42" width="84" height="84" rx="6" fill="none" stroke="white" stroke-width="2"/>
        <path d="M-32 32H32V38H-32ZM-29-37H29V-31H-29Z" fill="#8daeba"/>
        <rect x="-27" y="-27" width="54" height="54" rx="6" fill="#466473" stroke="#fff" stroke-width="3"/>
        <path d="M-38-21H-31V18H-38ZM31-21H38V18H31Z" fill="#fafcff" stroke="#8baebb"/>
      </g>
      <path d="M-32 29 32 28V43L6 58-32 43Z" fill="${dark}"/>
      <path d="M-32 29 6 43V58L-32 43Z" fill="${mid}"/>
      <g transform="translate(0 28) ${plane}">
        <rect x="-21" y="-21" width="42" height="42" rx="3" fill="${light}" stroke="${dark}"/>
        <path d="${cross}" fill="${deep}"/>
      </g>
      <g transform="translate(0 14)">
        <path d="M-22-5-14-11 21 3V18L14 23 7 20-8 25-19 21-19 9-22 8Z" fill="${dark}"/>
        <path d="M-22-5-9 0V14L-22 9ZM-19 7-8 11V25L-19 21ZM2 4 14 8V22L2 18Z" fill="${mid}"/>
        <path d="${cross}" transform="${plane}" fill="${light}" stroke="${dark}" stroke-width="1"/>
        <path d="M-22-5-9 0M-18 7-8 11M2 4 14 8" stroke="#fff" stroke-opacity=".7" stroke-width="1.5"/>
      </g>
    </g>
  </svg>`;
}

// 只读评审样本。所有勾选都留在对话中，明确确认后才交给对比页。
(() => {
  'use strict';
  const sessions = new Map();
  const questions = ['办公室桌子小，还要录数字。', '这两套键帽的外观和高度有什么不同？', '想按起来轻一点，也想看看行程。'];

  function explain(category, pair, other) {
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
    paint();document.getElementById('store').append(dialog);dialog.showModal();dialog.scrollTop=saved?.y||0;
  };
})();
