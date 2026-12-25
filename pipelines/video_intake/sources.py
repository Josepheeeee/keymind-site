"""公开试听页发现和缓存。只消费页面明示的播放器资源。"""
import hashlib
import html
import json
import os
import re
import sys
import time
from pathlib import Path
from urllib import parse, request, error

from .catalog import NoRedirect
from .core import save

BASE = Path(__file__).resolve().parents[2]/".local/intake"
ROOT = BASE/"采音"
FREE = "https://freesound.org"
SHOP = "https://www.mechstock.com.au/pages/mechanical-keyboard-switch-sound-tests"
HOSTS = {"www.mechstock.com.au", "freesound.org", "cdn.freesound.org"}


def prepare():
    scratch=BASE/"tmp"
    scratch.mkdir(parents=True,exist_ok=True)
    os.environ["TEMP"]=os.environ["TMP"]=str(scratch)
    sys.path.append(str(BASE/"deps"))


def read(path):
    return json.loads(path.read_text("utf8")) if path.exists() else {}


def fetch(url, audio=False):
    loc = parse.urlsplit(url)
    if loc.scheme != "https" or loc.netloc not in HOSTS:
        raise ValueError("非允许来源")
    if audio and not ((loc.netloc == "cdn.freesound.org" and
                       re.fullmatch(r"/previews/\d+/\d+_\d+-(hq|lq)\.mp3",loc.path))
                      or (loc.netloc=="www.mechstock.com.au" and
                          re.fullmatch(r"/cdn/shop/files/[\w.-]+\.mp3",loc.path))):
        raise ValueError("非公开试听路径")
    path = ROOT/("音轨" if audio else "页面")/(hashlib.sha256(url.encode()).hexdigest()+(".mp3" if audio else ".html"))
    path.parent.mkdir(parents=True,exist_ok=True)
    if path.exists():
        return path
    log = ROOT/"暂停.json"
    paused = read(log)
    if loc.netloc in paused:
        raise ValueError(paused[loc.netloc])
    time.sleep(1)
    limit = (12 if audio else 3)*1024**2
    try:
        with request.build_opener(NoRedirect).open(url,timeout=18) as res:
            data = res.read(limit+1)
            if len(data)>limit or not data or res.status!=200 or (
                    res.headers.get("Content-Length") and int(res.headers["Content-Length"])!=len(data)):
                raise ValueError("长度或响应异常")
            if audio and (res.headers.get_content_type() not in ("audio/mpeg","audio/mp3","application/octet-stream")
                          or not (data.startswith(b"ID3") or len(data)>1 and data[0]==255 and data[1]&224==224)):
                raise ValueError("不是 MP3")
            if not audio and re.search(rb'<title>[^<]*(captcha|just a moment|access denied|sign in|log in)',data,re.I):
                paused[loc.netloc]="验证或登录"
                save(log,paused)
                raise ValueError(paused[loc.netloc])
    except error.HTTPError as exc:
        if exc.code in (401,403,412,429):
            paused[loc.netloc]=str(exc)
            save(log,paused)
        raise
    tmp=path.with_suffix(".partial")
    tmp.write_bytes(data)
    tmp.replace(path)
    return path


def results(text):
    for block in text.split('data-mp3="')[1:]:
        mp3 = block.split('"')[0]
        title = re.search(r'data-title="([^"]*)"',block)
        license_name = re.search(r'title="License: ([^"]+)"',block)
        url = re.search(r'href="(/people/[^/"]+/sounds/(\d+)/)"',block)
        duration = re.search(r'data-duration="([\d.]+)"',block)
        desc = re.search(r'overflow-hidden v-spacing-1" title="([^"]*)"',block)
        if not desc:
            desc = re.search(r'max-h-60px[^>]*>(.*?)</div>',block,re.S)
        if (url and title and license_name and duration and 2<=float(duration[1])<=240
                and mp3.split("/")[-1].startswith(url[2]+"_")):
            yield url[2],dict(page=FREE+url[1], title=html.unescape(title[1]),url=mp3,
                              license=license_name[1],author=url[1].split("/")[2],
                              description=html.unescape(desc[1]).strip() if desc else "",seconds=float(duration[1]))


def discover(terms):
    path = ROOT/"搜索.json"
    data = read(path)
    for term in terms:
        url = FREE+"/search/?"+parse.urlencode({"q":term})
        try:
            found=dict(results(fetch(url).read_text("utf8")))
            data.update(found)
            save(path,data)
            print(term,len(found),len(data),flush=True)
        except (OSError,ValueError) as exc:
            print(term,str(exc),flush=True)
            if "freesound.org" in read(ROOT/"暂停.json"):
                break
    return data


def recording(page):
    text = fetch(page).read_text("utf8")
    def field(pattern):
        m=re.search(pattern,text)
        if not m:
            raise ValueError("录音证据不完整")
        return html.unescape(m[1])
    title=field(r'data-title="([^"]+)"')
    desc=field(r'twitter:description" content="([^"]*)"')
    license_url=field(r'href="(https?://creativecommons.org/[^"]+)"')
    preview=field(r'data-static-file-url="([^"]+-hq\.mp3)"')
    if page.split("/")[-2] != preview.split("/")[-1].split("_")[0]:
        raise ValueError("试听与录音 ID 不符")
    return dict(page=page,title=title,description=desc,license=license_url,
                author=page.split("/")[4],url=preview)


def shop():
    text=fetch(SHOP).read_text("utf8")
    for src in re.findall(r'data-src="(//www.mechstock.com.au/cdn/shop/files/[^"]+\.mp3[^"]*)"',text):
        name=src.split("/")[-1].split(".mp3")[0].replace("_"," ")
        yield dict(page=SHOP,author="MechStock",license="待核",title=name,
                   description="轴体试听，测试方式待核",url="https:"+html.unescape(src))

