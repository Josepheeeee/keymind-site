// 对比草稿专用的配列示意。每个 SVG 都有自己的渐变、键帽和滤镜。
function keyboardArt(index) {
  const palettes = [
    // 外框、底边、内板、主键、修饰键、强调键、主字、修饰字、强调字
    ['#e6e9e2','#a2aea8','#777f79','#fffef7','#afc6ba','#14554b','#454c48','#2b473f','#fffce9'],
    ['#293d57','#0d1c30','#0a1724','#283c56','#8daac1','#f28b42','#edf4f9','#192e45','#39261d'],
    ['#ffdebc','#d59677','#af755e','#fff2dc','#ffb996','#ec684b','#774738','#6f392d','#fff9e9']
  ];
  const style = palettes[index] || palettes[0];
  const wide = index === 1, mini = index === 2;
  const id = 'keymind-art-' + (keyboardArt.sequence = (keyboardArt.sequence || 0) + 1) + '-';
  const unit = 944 / (wide ? 19.5 : 16.25);
  const step = mini ? 51 : 44;
  const gap = mini ? 0 : 10;
  const height = (mini ? 5 : 6) * step + gap + 31;
  const top = (360 - height) / 2 - 10;
  const defs = [], parts = [];
  const paint = key => 'url(#' + id + key + ')';
  function gradient(key, colors, horizontal = false) {
    defs.push('<linearGradient id="' + id + key + '" x2="' + (horizontal ? 1 : 0) + '" y2="' + (horizontal ? 0 : 1) + '">' +
      colors.map((color, i) => '<stop offset="' + i / (colors.length - 1) + '" stop-color="' + color + '"/>').join('') +
      '</linearGradient>');
  }
  function rect(x, y, w, h, r, fill, opacity = 1) {
    return `<rect x="${x}" y="${y}" width="${w}" height="${h}" rx="${r}" fill="${fill}" opacity="${opacity}"/>`;
  }
  gradient('lip', ['#0004','#fff3','#0001','#0001','#0002','#fff2','#0005'], true);
  gradient('bevel', ['#ffffffbb','#ffffff11','#0001','#0003','#0006']);
  gradient('cap', ['#1111','#ffffff0a','#ffffff1c','#ffffff04']);
  gradient('metal', ['#4c514f','#c9d3ce','#f6fbf9','#999f9d','#484d4a'], true);
  defs.push(`<filter id="${id}blur" x="-15%" y="-25%" width="130%" height="155%"><feGaussianBlur stdDeviation="9"/></filter>`);
  parts.push(`<g filter="${paint('blur')}">` +
    rect(7, 20, 963, height, 21, '#232923', .21) +
    rect(3, 14, 970, height, 20, '#232923', .19) + '</g>');
  parts.push(rect(0, 11, 976, height, 20, style[1]), rect(0, 11, 976, height, 20, paint('lip')),
    rect(0, 0, 976, height, 19, style[0]), rect(0, 0, 976, height, 19, paint('bevel'), .36),
    rect(2, 2, 972, height - 6, 18, style[0]),
    rect(13, 12, 950, height - 25, 9, style[2]));

  const moulds = new Map();
  function key(x, y, name, span = 1, tone = 0, rows = 1) {
    const code = [span, tone, rows].join('-');
    const w = +(span * unit - 3).toFixed(2), h = rows * step - 3;
    if (!moulds.has(code)) {
      const ref = id + 'm' + moulds.size;
      moulds.set(code, ref);
      const color = style[tone + 3];
      defs.push('<g id="' + ref + '">' +
        rect(-1, 2, w + 2, h + 1, 6, '#000', .38) +
        rect(0, 0, w, h, 6, color) + rect(0, 0, w, h, 6, paint('bevel')) +
        rect(3, 1, w - 6, h - 8, 5, '#fff', .48) +
        rect(3, 2, w - 6, h - 9, 5, color) + rect(3, 2, w - 6, h - 9, 5, paint('cap')) +
        '</g>');
    }
    const left = +(17.5 + x * unit).toFixed(2);
    const baseline = 11 + y * step + (y > 0 ? gap : 0);
    const size = name.length === 1 ? 16 : name.length === 2 ? 14 : name.length > 4 ? 10.5 : 12;
    parts.push(`<g transform="translate(${left} ${baseline})"><use href="#${moulds.get(code)}"/>`);
    if (name) {
      parts.push(`<text x="${w / 2}" y="${(h - 5) / 2 + size * .35}" font-size="${size}" fill="${style[tone + 6]}">${name}</text>`);
    } else {
      parts.push(rect(w / 2 - 20, h / 2, 40, 2.5, 1.25, style[6], .35));
    }
    if (name === 'F' || name === 'J') parts.push(rect(w / 2 - 6, h - 13, 12, 1.6, .8, style[6], .5));
    parts.push('</g>');
    return x + span;
  }
  function row(y, keys) {
    let x = 0;
    for (const item of keys) x = Array.isArray(item) ? key(x, y, ...item) : key(x, y, item);
  }
  const a = mini ? 0 : 1;
  if (!mini) {
    key(0, 0, 'Esc', 1, 2);
    for (let i = 0; i < 12; i++) {
      const cluster = Math.floor(i / 4);
      key((wide ? 1.25 : 1.5) + i + cluster * (wide ? .25 : .5), 0, 'F' + (i + 1), 1, cluster % 2);
    }
  }
  row(a, [mini ? ['Esc', 1, 2] : '~', ...'1234567890-=', ['⌫', 2, 1]]);
  row(a + 1, [['Tab', 1.5, 1], ...'QWERTYUIOP[]', ['\\', 1.5]]);
  row(a + 2, [['Caps', 1.75, 1], ..."ASDFGHJKL;'", ['Enter', 2.25, 2]]);
  row(a + 3, [['Shift', 2.25, 1], ...'ZXCVBNM,./', ['Shift', wide ? 1 : 1.75, 1]]);
  row(a + 4, [['Ctrl', 1.25, 1], ['Win', 1.25, 1], ['Alt', 1.25, 1], ['', 6.25],
    ['Alt', 1, 1], ['Fn', 1, 1], ...(wide ? [] : [['Ctrl', 1, 1]])]);
  const arrow = wide ? 12.25 : 13.125;
  key(arrow + 1, a + 3, '↑', 1, 1);
  [...'←↓→'].forEach((label, i) => key(arrow + i, a + 4, label, 1, 1));
  if (wide) {
    ['Ins','Del','Home','PgUp','PgDn'].forEach((k, i) => key(14.5 + i, 0, k, 1, 1));
    ['Num','/','×','−'].forEach((k, i) => key(15.5 + i, 1, k, 1, 1));
    ['789','456','123'].forEach((keys, y) => [...keys].forEach((k, x) => key(15.5 + x, y + 2, k)));
    key(18.5, 2, '+', 1, 1, 2);
    key(18.5, 4, 'Enter', 1, 2, 2);
    key(15.5, 5, '0', 2);
    key(17.5, 5, '.');
  } else {
    ['Del','PgUp','PgDn'].forEach((k, i) => key(15.25, 1 + i, k, 1, 1));
    parts.push(`<g transform="translate(${16 + 15.75 * unit} ${12 + step / 2})">`);
    for (const [r, cy, fill] of [[25, 2, '#0006'], [23, 1, paint('metal')], [23, -3, style[5]], [20, -3, paint('bevel')], [18, -3, style[5]]]) {
      parts.push(`<ellipse rx="${r}" ry="${r * .84}" cy="${cy}" fill="${fill}"/>`);
    }
    parts.push(rect(-1.4, -18, 2.8, 9, 1.4, '#fff'), '</g>');
  }
  if (mini) {
    parts.push(rect(30, 130, 5, 5, 2.5, '#fffbe0'));
  } else {
    parts.push(`<g transform="translate(${16 + (wide ? 14.32 : 15.15) * unit} ${12 + gap + (a + 3.5) * step})">`);
    parts.push(rect(0, -6, 43, 12, 6, '#0005'));
    for (let i = 0; i < 3; i++) parts.push(rect(6 + i * 13, -2.5, 5, 5, 2.5, i ? '#fffb' : '#86ffd3'));
    parts.push('</g>');
  }
  return `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1080 360" aria-hidden="true"><defs>${defs.join('')}</defs><g transform="translate(52 ${top})" text-anchor="middle" font-family="Arial, sans-serif" font-weight="600">${parts.join('')}</g></svg>`;
}
