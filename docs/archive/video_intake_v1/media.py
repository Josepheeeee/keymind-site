import os
import re
import shutil
import subprocess

from .core import inspect_wav


def ffmpeg():
    exe = os.getenv("FFMPEG") or shutil.which("ffmpeg")
    if not exe:
        try:
            from imageio_ffmpeg import get_ffmpeg_exe
            exe = get_ffmpeg_exe()
        except ImportError:
            raise RuntimeError("请安装独立依赖或设置 FFMPEG")
    return exe


def run(*args):
    r = subprocess.run([ffmpeg(), "-nostdin", "-v", "error", "-xerror", "-y", *args],
                       capture_output=True)
    if r.returncode:
        raise ValueError("FFmpeg 解码失败")
    return r.stdout


def decode(src, wav):
    tmp = wav.with_suffix(".part.wav")
    try:
        run("-i", src, "-map", "0:a:0", "-c:a", "pcm_s16le", tmp)
        duration = inspect_wav(tmp)
        tmp.replace(wav)
        return duration
    finally:
        tmp.unlink(missing_ok=True)


def video_duration(src):
    data = run("-i", src, "-map", "0:v:0", "-progress", "pipe:1", "-f", "null", "-")
    times = re.findall(rb"out_time_us=(\d+)", data)
    if not times or int(times[-1]) <= 0:
        raise ValueError("视频时长无效")
    return int(times[-1])//1000


def frame(src, pos, dest):
    run("-ss", str(pos/1000), "-i", src, "-frames:v", "1", "-abort_on", "empty_output", dest)
    return dest.name


# 仅字幕查询使用 CLI 的本机授权；其他主机不携带凭据，不跟随重定向。
CC_GUARD = r"""
    const request=globalThis.fetch;
    let view;
    globalThis.fetch=async(input,opts={})=>{
      const url=new URL(input),headers=new Headers(opts.headers);
      if(url.protocol!=='https:'||url.port||url.username||url.password)throw Error('URL');
      if(url.pathname==='/x/player/v2'&&url.hostname==='api.bilibili.com'){
        const cid=url.searchParams.get('cid');
        if(!view||view.bvid!==url.searchParams.get('bvid')||
           !view.pages.some(p=>String(p.cid)===cid&&String(p.page)===process.argv[5]))
          throw Error('MAPPING');
        url.pathname='/x/player/wbi/v2';
        url.search=new URLSearchParams({aid:view.aid,cid}).toString();
      }
      if(url.hostname!=='api.bilibili.com'){
        if(!url.hostname.endsWith('.hdslb.com'))throw Error('HOST');
        headers.delete('cookie');headers.delete('authorization');
      }
      const res=await request(url,{...opts,headers,redirect:'error'});
      if([401,403,412,429].includes(res.status))throw Error('HTTP '+res.status);
      if(url.pathname==='/x/web-interface/view'&&res.ok)view=(await res.clone().json()).data;
      if(url.pathname==='/x/player/wbi/v2'&&res.ok){
        const j=await res.clone().json();
        if([-352,-101].includes(j.code)||j.data?.need_login_subtitle)throw Error('LOGIN_NEEDED');
        if(j.code===0&&(j.data?.bvid!==view.bvid||j.data.aid!==view.aid||
            String(j.data.cid)!==url.searchParams.get('cid')))throw Error('MAPPING');
      }
      return res;
    };
    import(require('node:url').pathToFileURL(process.argv[1]).href);
    """


def cached_tracks(folder):
    """沿用原解码签名，媒体或解码文件变更才重新校验。"""
    from .core import digest, stage
    from .planning import read
    state_file=folder/"state.json"
    state=read(state_file,{})
    audio=folder/"audio.bin"
    video=folder/"source.mp4"
    if not audio.is_file():
        audio=video
    if not audio.is_file():
        raise ValueError("未入库音轨")
    wav=folder/"decoded.wav"
    info={}
    if video.is_file():
        info["videoHash"]=digest(video)
        info["video"]=stage(state,state_file,"video",[info["videoHash"],1],
                            lambda:video_duration(video))
    info["mediaHash"]=info["videoHash"] if audio==video else digest(audio)
    info["audio"]=stage(state,state_file,"audio",[info["mediaHash"],1],
                        lambda:decode(audio,wav),[wav])
    info["wavHash"]=state["audio"]["files"][str(wav)]
    if abs(info.get("video",info["audio"])-info["audio"])>1500:
        raise ValueError("音画不一致")
    return info
