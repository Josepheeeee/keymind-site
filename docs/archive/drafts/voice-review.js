'use strict';
const {VoiceDraft, readCommand, products, matches} = VoicePreview;
const $ = id => document.getElementById(id);
const draft = new VoiceDraft();
const picks = [];
const phrases = [...$('phrases').querySelectorAll('button')];
let timer, slot = 0, typing = false, pending = false, lastRevision = -1;
let quote = '说说你的预算和要求';
let hint = '点麦克风回放，或在下方挑一句试试。';
// 每款只建一次示意图。改条件只调整现有行，避免实时预览时重复解析 SVG。
const rows = new Map(products.map(p => {
  const li = document.createElement('li');
  li.dataset.id = p.id;
  li.innerHTML = '<div class="art">'+keyboardArt(p.art)+'</div><div><strong>键盘 '+p.id+'</strong><small>'+
    (p.wireless?'支持无线':'仅有线')+'</small></div><b>¥'+p.price+'</b>';
  li.append(button('',() => togglePick(p.id)));
  return [p.id, li];
}));
const heights = [6,13,24,15,29,9,19,41,32,12,23,46,67,40,17,23,46,34,12,27,54,82,58,36,20];
for (const wave of document.querySelectorAll('.wave')) {
  heights.forEach((h,i) => {
    const bar = document.createElement('i');
    bar.style.cssText = '--h:'+h+'px;--o:'+(0.22+i/32)+';--d:-'+(i%7)*.12+'s';
    wave.append(bar);
  });
}
function button(label, action, aria) {
  const b = document.createElement('button');
  b.textContent = label;
  b.onclick = action;
  if (aria) b.setAttribute('aria-label', aria);
  return b;
}
function pause() {
  clearTimeout(timer);
  document.body.classList.remove('playing');
}
function highlight(index) {
  phrases.forEach((b,i) => b.setAttribute('aria-current', i===index ? 'step':'false'));
}
function describe() {
  const {price, wireless} = draft.current;
  return [price === null ? '' : price+' 元以内', wireless === 'must' ? '必须无线' : wireless === 'prefer' ? '无线优先' : ''].filter(Boolean).join('，');
}
function togglePick(id) {
  const at = picks.indexOf(id);
  if (at >= 0) picks.splice(at,1);
  else if (picks.length < 2) picks.push(id);
  refreshPicks();
}
function refreshPicks() {
  $('picks').replaceChildren(...picks.map(id => button(id, () => togglePick(id), '移除对比 '+id)));
  if (!picks.length) $('picks').textContent = '尚未选择';
  $('pickCount').textContent = picks.length+' / 2';
  for (const b of document.querySelectorAll('#list button')) {
    const id = b.closest('li').dataset.id, chosen = picks.includes(id);
    b.setAttribute('aria-pressed',chosen);
    b.setAttribute('aria-label',(chosen?'移除':'加入')+'对比 '+id);
    b.disabled = !chosen && picks.length === 2;
    b.textContent = chosen?'已选':'＋ 对比';
  }
}
function refreshResults() {
  const hits = matches(draft.current);
  $('count').textContent = hits.length+' / '+products.length+' 款';
  $('list').replaceChildren(...hits.map(p=>rows.get(p.id)));
  $('list').classList.toggle('dense',hits.length > 2);
  if (!hits.length) $('list').innerHTML = '<li class="empty">没有符合条件的键盘。可移除一项限制再看。</li>';
  refreshPicks();
}
function adjust(patch, message) {
  pause();
  highlight(-1);
  draft.change(patch);
  pending = false;
  hint = message;
  if (typing) $('text').value = describe();
  render();
}
function editBudget() {
  pause();
  const value = document.createElement('input');
  value.type = 'number';
  value.min = '0';
  value.max = '99999';
  value.placeholder = '最高价';
  value.setAttribute('aria-label','最高价（元）');
  const apply = button('应用', () => {
    if (!value.value || !value.validity.valid) {
      $('hint').textContent = '请输入 0 到 99999 的整数，原结果保留。';
      return;
    }
    adjust({price:value.valueAsNumber},'已手动调整预算。');
  });
  value.onkeydown = e => {
    if (e.key === 'Enter') apply.click();
    if (e.key === 'Escape') { e.stopPropagation(); render(); }
  };
  $('chips').replaceChildren(value, apply, button('返回',render));
  value.focus();
}
function render() {
  const {price, wireless} = draft.current;
  const active = draft.active;
  $('status').textContent = typing?'文字草稿':active?'正在听 · 模拟':'语音选购';
  $('micLabel').textContent = active?'说完了':'点击说话';
  $('mic').setAttribute('aria-label',active?'说完了':'点击说话，回放模拟语音');
  $('summary').textContent = '正式提交 '+draft.commits+' 次';
  $('quote').textContent = quote;
  $('hint').textContent = hint;
  $('resultsTitle').textContent = active?'实时预览':'键盘候选';
  $('cancel').hidden = !active;
  $('undo').disabled = !draft.canUndo;
  $('speaking').hidden = typing;
  $('typing').hidden = !typing;
  $('type').hidden = typing;
  phrases.forEach(b => b.disabled = typing);
  const budget = price === null ? button('＋ 预算',editBudget) :
    button('≤ '+price+' 元',()=>adjust({price:null}, '已取消预算，连接条件保留。'),'取消预算');
  budget.className = price === null ? 'add':'clear';
  const link = wireless ? button(wireless === 'must'?'必须无线':'无线优先',
    ()=>adjust({wireless:null},'已移除无线条件，预算保持不变。'),'取消无线要求') :
    button('＋ 无线',()=>adjust({wireless:'must'}, '只看支持无线的键盘。'));
  link.className = wireless?'clear':'add';
  $('chips').replaceChildren(budget,link);
  if (draft.revision !== lastRevision) {
    refreshResults();
    lastRevision = draft.revision;
  }
}
function hear(index) {
  const text = phrases[index].textContent;
  const patch = readCommand(text);
  const old = draft.current, rev = draft.revision;
  draft.fragment(draft.start(), ++slot, 1, patch);
  pending = !patch;
  quote = '“'+text+'”';
  highlight(index);
  hint = pending?'金额还没说完整，保留原结果。':
    rev === draft.revision?'有效条件没有变化，保留当前候选。':
    patch.wireless === null ? (old.price === 450 ? '保留 450 元上限，仅有线的戊重新进入候选。':'已移除无线要求，其他条件不变。'):
    patch.price === null ? '已取消预算，连接条件不变。':
    patch.price !== undefined ? '只改预算，按最新上限重查全部键盘。':
    '必须支持无线，排除仅有线的键盘。';
  render();
}
phrases.forEach((b,i) => b.onclick = () => { pause(); hear(i); });
function finish() {
  pause();
  if (pending) {
    $('hint').textContent = '这句话还没说完整，可补充条件、改用打字或取消。';
    return;
  }
  const accepted = draft.finish(draft.turn);
  typing = false;
  quote = describe() || '当前不限条件';
  hint = accepted?'已模拟提交一次。可继续补充或移除已有条件。':'没有可提交的内容。';
  highlight(-1);
  render();
}
$('mic').onclick = $('micLabel').onclick = () => {
  if (draft.active) { finish(); return; }
  document.body.classList.add('playing');
  function play(i) {
    hear(i);
    if (i < 4) timer = setTimeout(()=>play(i+1),1900);
    else pause();
  }
  play(0);
};
$('type').onclick = () => {
  pause();
  draft.start();
  typing = true;
  $('text').value = pending ? quote.slice(1,-1) : describe();
  hint = '保留当前筛选，发送时应用编辑。要去掉条件，请明确说取消哪一项。';
  render();
  $('text').focus();
  $('text').select();
};
$('typing').onsubmit = e => {
  e.preventDefault();
  const patch = readCommand($('text').value);
  if (!patch) {
    $('hint').textContent = '演示只识别完整示例。可试“450 元以内，必须无线”。未提交。';
    return;
  }
  pending = false;
  draft.change(patch);
  finish();
};
$('undo').onclick = () => {
  pause();
  highlight(-1);
  draft.undo();
  pending = false;
  hint = '已撤销最近一次有效修改，手选对比保持不变。';
  if (typing) $('text').value = describe();
  else quote = describe() || '当前不限条件';
  render();
};
function leave(reset) {
  pause();
  draft.cancel();
  if (reset) {
    draft.change({price:null,wireless:null});
    draft.close(draft.current);
  }
  pending = typing = false;
  highlight(-1);
  quote = describe() || '说说你的预算和要求';
  hint = reset?'已恢复默认筛选，手选对比保留。':'已取消本轮，恢复开始前的条件和候选。';
  render();
  $('mic').focus();
}
$('cancel').onclick = () => leave(false);
$('reset').onclick = () => leave(true);
document.addEventListener('keydown', e => { if (e.key === 'Escape' && draft.active) leave(false); });
render();
