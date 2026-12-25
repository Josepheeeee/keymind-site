"""唯一联网入口。B 站先查轨，视频单独使用匿名环境。"""
import json
import os
import re
import shutil
import subprocess
import tempfile
import time
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import urlsplit

from . import align, bili_search, browser_import, catalog, core, media, planning, rules
from .planning import read, video_key
from .core import save

HOST = "www.bilibili.com"


class Pause(RuntimeError):
    pass


def blocked(base,key,host):
    held=read(base/"restricted.json",{})
    return (key in held or "bili_"+key in held or
            any(host in read(folder/"paused.json",{}) for folder in (base,base/"直链")) or
            any("暂停" in read(base/"采音/bdown"/f,{}).get(key,{})
                for f in ("字幕预查.json","逐句字幕.json")))


def restrict(base,key,host,reason):
    path=base/"restricted.json"
    save(path,{**read(path,{}),key:reason})
    if "429" in reason:
        path=base/"paused.json"
        save(path,{**read(path,{}),host:reason})


def environment(base,anonymous):
    env=os.environ.copy()
    env.pop("BILI_COOKIE",None)
    env.pop("NODE_OPTIONS",None)
    if anonymous:
        home=base/"tools/anon"
        home.mkdir(parents=True,exist_ok=True)
        if home.is_symlink() or (home/".bdown/cookie.txt").exists():
            raise Pause("匿名目录异常")
        env.update(USERPROFILE=str(home),HOME=str(home),FFMPEG_PATH=str(media.ffmpeg()))
    return env


def invoke(base,key,folder,channel):
    bv,p=key.split("_p")
    cli=base/"tools/bdown/node_modules/bilibilidown-cli/dist/bdown.js"
    if not cli.is_file() or not shutil.which("node"):
        raise RuntimeError("缺少本地 bdown 或 Node")
    video=channel=="video"
    cmd=["node"]+([] if video else ["-e",media.CC_GUARD])
    cmd+=[str(cli),"download",bv,"--page",p,"--with",channel,"-o",str(folder),"--json"]
    if video:
        cmd+=["--quality","16"]
    r=subprocess.run(cmd,cwd=folder,env=environment(base,video),
                     capture_output=True,timeout=360 if video else 55)
    err=r.stderr+(r.stdout if r.returncode else b"")
    code=re.search(rb"HTTP(?: Error)?\s*(401|403|412|429)\b",err)
    if code:
        raise Pause("HTTP "+code[1].decode())
    if re.search("LOGIN_NEEDED|AUTH_REQUIRED|登录|验证|风控|captcha|-352|sign.?in|login required",
                 err.decode("utf8","replace"),re.I):
        raise Pause("需登录或平台验证")
    if r.returncode:
        raise ValueError("bdown 请求失败")
    data=json.loads(r.stdout)
    page,=data["pages"]
    if data["status"]!="ok" or data["bvid"]!=bv or str(page["page"])!=p:
        raise ValueError("BV 或分 P 不一致")
    title=data["title"]
    if not title.strip() or re.search("https?://|cookie|token=",title,re.I):
        raise ValueError("标题异常")
    return dict(标题=title,时长秒=int(page["duration"])),page


def preview(base,key,folder):
    """不把预查原件计作已入库字幕。"""
    root=base/"采音/bdown"
    log=root/"字幕预查.json"
    records=read(log,{})
    previous=records.get(key,{})
    cached=root/"原始字幕"/key
    if previous.get("状态")=="待核型号" and re.fullmatch("[a-f0-9]{64}",previous.get("摘要","")):
        raw=cached/(previous["摘要"]+".json")
        if raw.is_file() and core.digest(raw)==previous["摘要"]:
            obj=read(raw,{})
            text,_=align.native(obj,None,previous["时长秒"]*1000)
            return previous,text
    meta,page=invoke(base,key,folder,"subtitle")
    records[key]=meta
    text=None
    if page["artifacts"]["subtitle"]:
        raw,=folder.glob("*.subtitle.json")
        srt,=folder.glob("*.srt")
        cached.mkdir(parents=True,exist_ok=True)
        for f in (raw,srt):
            path=cached/(core.digest(f)+f.suffix)
            if not path.exists():
                shutil.copyfile(f,path)
        try:
            text,cues=align.native(read(raw,{}),srt.read_text("utf-8-sig"),meta["时长秒"]*1000)
        except (ValueError,KeyError,TypeError):
            meta.update(状态="字幕异常待核",摘要=core.digest(raw))
            save(log,records)
            raise
        meta.update(状态="待核型号",句数=len(cues),摘要=core.digest(raw))
    else:
        meta.update(状态="未返回原字幕")
    save(log,records)
    return meta,text


def eligible(meta,cc,products,rule):
    title=meta["标题"]
    if meta["时长秒"]<60 or bili_search.JUNK.search(title):
        return False
    if cc or rule.get("segments"):
        return True
    if bili_search.DENSE.search(title) and re.search("键盘|轴体|种轴|款轴|把键盘|键帽",title):
        return True
    return bool(bili_search.SOUND_ONLY.search(title) and bili_search.unique_model(title,products))


def acquire_one(base,key,meta,text):
    sub=align.original(base,key)
    video=base/"cache"/key/"source.mp4"
    if video.exists() and sub.exists():
        return "缓存命中"
    root=base/"采音/bdown"
    root.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory(dir=root) as temp:
        folder=Path(temp)
        if not video.exists():
            if shutil.disk_usage(root).free<5*1024**3:
                raise Pause("磁盘空间不足")
            check,_=invoke(base,key,folder,"video")
            if any(meta[n]!=check[n] for n in ("标题","时长秒")):
                raise ValueError("预查与视频信息不一致")
            original,=folder.glob("*.mp4")
            if key.split("_p")[0] not in original.name or original.is_symlink():
                raise ValueError("产物来源不明")
            target=folder/(key+".mp4")
            if target!=original:
                original.rename(target)
            browser_import.ingest(target,base,{key},{})
        for file in ("浏览器分P.json","浏览器已导入.json"):
            save(base/file,sorted(set(read(base/file,[]))|{key}))
        if text and not sub.exists():
            target=folder/(key+".srt")
            target.write_text(text,"utf8")
            browser_import.ingest(target,base,{key},{})
    return "已入库"


def acquire(base,source,limit):
    keys=list(dict.fromkeys(video_key(s) for s in source.read_text("utf-8-sig").splitlines()
                            if s.strip() and not s.lstrip().startswith("#")))
    if not 1<=len(keys)<=50:
        raise ValueError("每批 1–50 条")
    products=planning.products(base)
    policy=rules.load(base/"rules.json")["videos"]
    root=base/'采音/bdown'
    root.mkdir(parents=True,exist_ok=True)
    ready=[]
    for key in keys:
        if blocked(base,key,HOST):
            print(key,"受限跳过")
            continue
        cached=(base/"cache"/key/"source.mp4").exists()
        if cached and align.original(base,key).exists():
            continue
        if limit<=0:
            break
        limit-=1
        try:
            with tempfile.TemporaryDirectory(dir=root) as folder:
                meta,text=preview(base,key,Path(folder))
            if cached and not text:
                print(key,"未返回原字幕，保留缓存")
            elif cached or eligible(meta,text,products,policy.get(key,{})):
                ready.append((key,meta,text))
            else:
                log=root/"字幕预查.json"
                save(log,{**read(log,{}),key:dict(meta,状态="预查不合格")})
                print(key,"预查未通过，未下载")
        except Pause as exc:
            restrict(base,key,HOST,str(exc))
            print(key,"暂停",str(exc))
            return
        except (OSError,ValueError,KeyError,TypeError,subprocess.TimeoutExpired) as exc:
            print(key,"预查失败",type(exc).__name__)
        time.sleep(2)
    def priority(item):
        _,meta,text=item
        return not text,not bili_search.DENSE.search(meta["标题"])
    for key,meta,text in sorted(ready,key=priority):
        try:
            print(key,acquire_one(base,key,meta,text),flush=True)
        except Pause as exc:
            restrict(base,key,HOST,str(exc))
            print(key,"暂停",str(exc))
            break
        except (OSError,ValueError,KeyError,TypeError,subprocess.TimeoutExpired) as exc:
            print(key,"未入库",type(exc).__name__)
        time.sleep(2)


def direct(base,limit):
    for key,job in catalog.links(base/"商品采集",rules.load(base/"rules.json")["hosts"]).items():
        host=urlsplit(job["url"]).hostname
        dest=base/"cache"/key
        if any((dest/n).exists() for n in ("source.mp4","audio.bin")) or blocked(base,key,host):
            continue
        if not limit:
            break
        dest.mkdir(parents=True,exist_ok=True)
        limit-=1
        try:
            catalog.download(job,dest)
        except (OSError,RuntimeError,ValueError) as exc:
            reason="HTTP "+str(exc.code) if isinstance(exc,HTTPError) else type(exc).__name__
            restrict(base,key,host,reason)
            print(key,reason)
