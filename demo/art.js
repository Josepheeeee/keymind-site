(function (root, factory) {
  if (typeof module === 'object' && module.exports) module.exports = factory();
  else if (typeof define === 'function' && define.amd) define([], factory);
  else root.KeyMindArt = factory();
})(typeof window !== 'undefined' ? window : globalThis, function makeKeyMindArt() {
  'use strict';

  // 仅供内部演示的虚构配色与配列。外壳、字母区、功能区、强调键、三组字色。
  const finishes = {
    甲: ['雾屿 75', 75, '#c1d0df', '#fffdf6', '#abc1dc', '#254679', '#31425d', '#213b60', '#ecf5ff'],
    乙: ['松岚 98', 98, '#90a599', '#fff9eb', '#a1b7a5', '#35574a', '#36483e', '#253e36', '#fff6dd'],
    丙: ['琥珀 68', 68, '#2b3037', '#41464e', '#262a30', '#ff9b20', '#f1eee7', '#f2ebdb', '#3d281e'],
    丁: ['霞光 98', 98, '#d8c6e4', '#fffafd', '#d7c6ed', '#f1a6b9', '#554869', '#45385f', '#682947'],
    戊: ['薄荷 75', 75, '#afd8d1', '#fffdf1', '#a1e3d9', '#178c83', '#24544d', '#174840', '#fbfff3']
  };
  let sequence = 0;
  const imageUrls = new Map();
  const maxImages = 40;
  const escapeAttr = text => String(text).replace(/[&"<>]/g,
    ch => ({'&':'&amp;', '"':'&quot;', '<':'&lt;', '>':'&gt;'}[ch]));
  const round = n => Math.round(n * 100) / 100;
  function shade(hex, amount) {
    const to = amount > 0 ? 255 : 0;
    return '#' + hex.slice(1).match(/../g).map(pair => {
      const n = parseInt(pair, 16);
      return Math.round(n + (to - n) * Math.abs(amount)).toString(16).padStart(2, '0');
    }).join('');
  }
  function rect(x, y, width, height, radius, fill, opacity = 1) {
    return `<rect x="${round(x)}" y="${round(y)}" width="${round(width)}" height="${round(height)}" rx="${radius}" fill="${fill}" opacity="${opacity}"/>`;
  }

  function keyboard(id) {
    const product=typeof id==='object'?id:null;
    if(product&&!finishes[product.id]){
      const base=product.color;
      const dark=Number.parseInt(base.slice(1,3),16)<94;
      const layout=product.numpad?98:['60%','65%'].includes(product.layout)?68:75;
      finishes[product.id]=[product.name, layout, base, shade(base,dark?-.24:.81),
        shade(base,dark?.48:.26),shade(base,-.55),dark?'#f7faf9':'#273c39','#25352f','#fffdf8'];
    }
    if(product)id=product.id;
    if (!Object.hasOwn(finishes, id)) return '';
    const [title, layout, shell, alpha, mod, accent, ink, modInk, accentInk] = finishes[id];
    const wide = layout === 98, mini = layout === 68;
    const prefix = `km-board-${++sequence}-`;
    const paint = name => `url(#${prefix}${name})`;
    const defs = [], parts = [];
    const width = 1048, step = mini ? 55 : 49, gap = mini ? 0 : 12;
    const height = (mini ? 5 : 6) * step + gap;
    const unit = width / (wide ? 19.5 : 16.25);
    const taper = .00015;
    const scale = y => 1 + taper * (y - height / 2);
    const base = mini ? 0 : 1;
    const rowY = row => row * step + (row > 0 ? gap : 0);
    const colors = [alpha, mod, accent];
    const inks = [ink, modInk, accentInk];

    function gradient(name, stops, horizontal = false) {
      const axis = horizontal ? 'x2="1" y2="0"' : 'x2="0" y2="1"';
      const markup = stops.map(([at, color, opacity = 1]) =>
        `<stop offset="${at}" stop-color="${color}" stop-opacity="${opacity}"/>`).join('');
      defs.push(`<linearGradient id="${prefix}${name}" ${axis}>${markup}</linearGradient>`);
    }
    // 不同高度的外壳截面共用同一透视，底边稍宽。
    function frame(inset, drop, fill, opacity = 1) {
      const top = -18 + inset, end = height + 19 - inset;
      const r = Math.max(8, 21 - inset * .6);
      const a = round((width / 2 + 20 - inset) * scale(top));
      const b = round((width / 2 + 20 - inset) * scale(end));
      return `<path transform="translate(0 ${drop})" fill="${fill}" opacity="${opacity}" d="M${-a + r} ${top}H${a - r}Q${a} ${top} ${a + 1} ${top + r}L${b - 1} ${end - r}Q${b} ${end} ${b - r} ${end}H${-b + r}Q${-b} ${end} ${-b + 1} ${end - r}L${-a - 1} ${top + r}Q${-a} ${top} ${-a + r} ${top}Z"/>`;
    }
    gradient('case', [[0, shade(shell, .38)], [.08, shell], [.66, shade(shell, -.04)], [1, shade(shell, .13)]]);
    gradient('wall', [[0, -.45], [.02, -.28], [.08, -.15], [.38, -.31], [.8, -.24], [.97, -.35], [1, -.52]].map(([x,s]) => [x, shade(shell, s)]), true);
    gradient('glint', [[0,'#ffffff',.06],[.12,'#ffffff',.38],[.4,'#ffffff',.03],[.8,'#ffffff',.11],[1,'#ffffff',.02]], true);
    gradient('steel', [[0,'#424852'],[.17,'#c9cfd1'],[.27,'#ffffff'],[.47,'#91979e'],[.7,'#e6e9eb'],[1,'#565e6b']], true);
    gradient('hub', [[0, shade(accent,.28)],[.52, accent],[1,shade(accent,-.22)]]);
    gradient('side', [[0, '#151827', .23], [.06, '#fff', .1], [.64, '#fff', 0], [.95, '#000', .04], [1, '#181c2c', .32]], true);
    gradient('shine', [[0, '#fff', mini ? .14 : .55], [.08, '#fff', .08], [.67, '#202432', .045], [.93, '#fff', .08], [1, '#fff', .18]]);
    colors.forEach((color,i) => {
      gradient('cap'+i, [[0, shade(color,.12)],[.68, color],[1, shade(color,-.04)]]);
      gradient('skirt'+i, [[0, shade(color,.3)],[.5, shade(color,-.15)],[.85,shade(color,-.26)],[1,shade(color,-.43)]]);
    });
    defs.push(`<filter id="${prefix}soft" x="-10%" y="-40%" width="120%" height="180%"><feGaussianBlur stdDeviation="12"/></filter>`);
    parts.push(`<g filter="${paint('soft')}">`, frame(3, 32, '#1b2435', .27), frame(21, 45, '#1b2435', .22), '</g>');
    parts.push(frame(6, 19, '#162034', .33), frame(2, 17, shade(shell,-.48)), frame(0, 14, paint('wall')),
      frame(0, 5, shade(shell,-.32)), frame(0, 2, paint('glint')), frame(0, 0, shade(shell,-.15)),
      frame(1, -1, shade(shell,.65)), frame(3, 0, paint('case')), frame(5, 0, paint('glint'), mini ? .2 : .45));
    // 正面金属嵌条。短配列将状态灯移到前沿。
    parts.push(rect(-42,height+22,84,3,1.5,shade(shell,-.52),.72),
      rect(-35,height+22,36,1.5,.7,shade(shell,.25),.75));
    if (mini) {
      parts.push(rect(447,height+21,62,5,2.5,'#151821'),rect(450,height+22,32,3,1.5,accent));
    }
    const dies = new Map();
    function die(span, tone, rows) {
      const name = `key-${span*100}-${tone}-${rows}`;
      if (dies.has(name)) return dies.get(name);
      const w = round(unit * span - 2.8), h = round(step * rows - 2.6);
      const top = 1.3, faceHeight = round(h - 11);
      const faceWidth = round(w - 7.3), x = 3.65;
      const mold = [
        rect(-1.9,-.5,w+3.8,h+4.9,7,'#111827',.53),
        rect(-.7,-.2,w+1.4,h+1.9,6.6,'#101318',.74),
        rect(0,0,w,h,6.6,paint('skirt'+tone)),
        rect(0,0,w,h,6.6,paint('side')),
        `<path d="M1 5L4 4V${h-13}L1 ${h-5}Z" fill="#fff" opacity=".14"/>`,
        `<path d="M${w-1} 5L${w-4} 4V${h-13}L${w-1} ${h-5}Z" fill="#152133" opacity=".17"/>`,
        rect(2.95,.4,faceWidth+1.4,faceHeight+2,5.8,shade(colors[tone],.46),mini ? .6 : .95),
        rect(x,top,faceWidth,faceHeight,5.3,paint('cap'+tone)),
        rect(x,top,faceWidth,faceHeight,5.3,paint('shine')),
        rect(6,h-4,w-12,.9,.45,shade(colors[tone],.22),.35)
      ];
      defs.push(`<g id="${prefix}${name}">${mold.join('')}</g>`);
      const shape = {name, x:w/2, y:top+faceHeight/2};
      dies.set(name, shape);
      return shape;
    }

    // 以键宽为单位放置。整排轻微向外展开，双高数字键跟随同一侧边。
    function place(x, row, span, markup) {
      const y = rowY(row), s = scale(y);
      const left = (x*unit - width/2 + 1.4) * s;
      const shear = ((x+span/2)*unit - width/2) * taper;
      parts.push(`<g transform="matrix(${s} 0 ${shear.toFixed(5)} 1 ${round(left)} ${y})">${markup}</g>`);
    }
    function key(x, row, legend, span = 1, tone = 0, rows = 1) {
      const d = die(span, tone, rows);
      const color = inks[tone];
      let mark = `<use href="#${prefix}${d.name}"/>`;
      if (legend === ' ') {
        mark += `<path transform="translate(${round(d.x)} ${round(d.y)})" d="M-13 0h26" stroke="${color}" stroke-width="2" stroke-linecap="round" opacity=".48"/>`;
      } else if (legend === 'KM') {
        mark += `<path transform="translate(${round(d.x)} ${round(d.y)})" d="M-9 -6V6M-3 -11V11M3 -6V6M9 -3V3" fill="none" stroke="${color}" stroke-width="3.4" stroke-linecap="round"/>`;
      } else {
        const size = legend.length === 1 ? 21 : legend.length === 2 ? 16 : legend.length >= 4 && span === 1 ? 13 : 15;
        mark += `<text x="${round(d.x)}" y="${round(d.y + size*.35)}" font-size="${size}" fill="${color}">${legend}</text>`;
        if (legend === 'F' || legend === 'J') mark += rect(d.x-6,d.y+11,12,1.7,.85,color,.43);
      }
      place(x,row,span,mark);
      return x+span;
    }
    function row(y, legends) {
      let x = 0;
      for (const k of legends) x = Array.isArray(k) ? key(x,y,...k) : key(x,y,k);
    }
    if (!mini) {
      key(0,0,'Esc',1,2);
      for (let i=0;i<12;i++) {
        const block = Math.floor(i/4);
        key(1.25+i+block*.25,0,'F'+(i+1),1,block===1 ? 1 : 0);
      }
      key(14,0,wide ? 'Del' : 'Ins',1,1);
    }
    row(base,[mini ? ['Esc',1,2] : '~',...'1234567890-=', ['Back',2,1]]);
    row(base+1,[['Tab',1.5,1],...'QWERTYUIOP[]',['\\',1.5,1]]);
    row(base+2,[['Caps',1.75,1],..."ASDFGHJKL;'",['Enter',2.25,2]]);
    row(base+3,[['Shift',2.25,1],...'ZXCVBNM,./',['Shift',wide ? 1 : 1.75,1]]);
    row(base+4,[['Ctrl',1.25,1],['KM',1.25,1],['Alt',1.25,1],[' ',6.25,id==='戊' || id==='丁' ? 1 : 0],
      ['Alt',1,1],['Fn',1,1],...(wide ? [] : [['Ctrl',1,1]])]);
    const arrow = wide ? 12.25 : 13.18;
    key(arrow+1,base+3,'↑',1,2);
    [...'←↓→'].forEach((label,i) => key(arrow+i,base+4,label,1,2));
    if (wide) {
      ['Home','End','PgUp','PgDn'].forEach((label,i)=>key(15.5+i,0,label,1,1));
      ['Num','/','×','−'].forEach((label,i)=>key(15.5+i,1,label,1,1));
      ['789','456','123'].forEach((digits,y)=>[...digits].forEach((digit,x)=>key(15.5+x,y+2,digit)));
      key(18.5,2,'+',1,1,2);
      key(18.5,4,'Enter',1,2,2);
      key(15.5,5,'0',2);
      key(17.5,5,'.');
    } else {
      ['Del','PgUp','PgDn'].forEach((label,i)=>key(15.25,base+i,label,1,1));
      if (mini) {
        key(15.25,base+3,'End',1,1);
      } else {
        const rings = [[27,3,'#12193277'],[25,2,paint('steel')],[24,0,'#242b32'],[23,-2,paint('steel')],[21,-3,paint('hub')]];
        const dial = rings.map(([radius,y,color])=>`<ellipse rx="${radius}" ry="${radius*.82}" cy="${y}" fill="${color}"/>`).join('');
        place(15.25,0,1,`<g transform="translate(${round(unit/2-1.4)} 23)">${dial}<ellipse cy="-3" rx="17.5" ry="14" fill="none" stroke="#fff" stroke-opacity=".22"/>${rect(-1.5,-20,3,9,1.5,'#fff')}</g>`);
      }
    }
    if (!mini) {
      const lights = ['#b0ffec','#fdf2c0','#b1bedb'].map((c,i)=>rect(7+i*11,5,5,4,2,c,i ? .67 : 1)).join('');
      place(wide ? 14.28 : 15.22, base+3, 1, `<g transform="translate(${round((unit-42)/2)} 16)">${rect(0,0,41,14,7,shade(shell,-.43))}${rect(1,1,39,11,5,'#202938')}${lights}</g>`);
    }
    const top = round((440-height)/2-13);
    return `<svg xmlns="http://www.w3.org/2000/svg" width="100%" viewBox="0 0 1188 440" role="img" aria-label="${escapeAttr(title)} 键盘配色示意"><defs>${defs.join('')}</defs><g transform="translate(594 ${top})" text-anchor="middle" font-family="Arial, sans-serif" font-weight="600">${parts.join('')}</g></svg>`;
  }

  // 同一目录中编号稳定。让列表、对比和对话复用同一图片，避免反复插入键帽节点。
  function image(product) {
    const id = product?.id ?? product;
    let url = imageUrls.get(id);
    if (url) {
      imageUrls.delete(id); // 再次访问移到队尾
    } else {
      const svg = keyboard(product);
      if (!svg) return '';
      url = 'data:image/svg+xml;charset=utf-8,' + encodeURIComponent(svg);
      if (imageUrls.size >= maxImages) imageUrls.delete(imageUrls.keys().next().value);
    }
    imageUrls.set(id, url);
    const alt = escapeAttr(finishes[id][0]) + ' 键盘配色示意';
    return `<img class="keyboard-image" width="1188" height="440" alt="${alt}" src="${url}">`;
  }
  return {keyboard, image};
});
