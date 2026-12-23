// 仅从经核对的分集原链接生成固定平台的播放器。默认不发生媒体请求。
function videoReference(block,entry){
  function add(parent,tag,text='',cls=''){
    const node=document.createElement(tag);
    node.className=cls;
    node.textContent=text;
    parent.append(node);
    return node;
  }
  let original;
  try { original=new URL(entry.source); } catch {return false;}
  const code=original.pathname.match(/^\/video\/(BV[A-Za-z0-9]{10})\/?$/);
  const part=original.searchParams.get("p");
  if(original.username || original.password || original.origin!=="https://www.bilibili.com" || !code ||
     !/^[1-9]\d{0,3}$/.test(part||""))return false;
  const actions=add(block,'div','','watch');
  const play=add(actions,'button','▶ 站内试听 · 第 '+part+' 段','listen');
  play.type='button';
  play.setAttribute('aria-expanded','false');
  const link=add(actions,'a','打开 B 站原视频 ↗','source');
  link.href=original.href;
  link.rel='noopener noreferrer';
  link.target='_blank';
  const hint=add(block,'p','点击后才连接 B 站。仅作同型号参考，未核实为相同配色。','muted');
  const slot=add(block,'div');
  const close=()=>{
    slot.replaceChildren();
    slot.className='';
    play.textContent='▶ 站内试听 · 第 '+part+' 段';
    play.setAttribute('aria-expanded','false');
    hint.textContent='点击后才连接 B 站。仅作同型号参考，未核实为相同配色。';
  };
  play.onclick=()=>{
    if(slot.firstChild){close();return;}
    for(const other of document.querySelectorAll('.watch button[aria-expanded="true"]'))other.click();
    block.closest('article')?.querySelector('audio')?.pause();
    const url=new URL('https://player.bilibili.com/player.html');
    url.search=new URLSearchParams({bvid:code[1],p:part,autoplay:'0',muted:'0',danmaku:'0'});
    slot.className='player';
    const frame=add(slot,'iframe');
    frame.title='键盘打字音 · 参考视频第 '+part+' 段';
    frame.referrerPolicy='strict-origin-when-cross-origin';
    frame.allow='fullscreen; picture-in-picture';
    frame.allowFullscreen=true;
    frame.src=url.href;
    play.textContent='关闭试听';
    play.setAttribute('aria-expanded','true');
    hint.textContent='请在下方点播放，如静音可点扬声器。若播放受限或分集不对，请点查看来源，选第 '+part+' 段。';
  };
  return play;
}
