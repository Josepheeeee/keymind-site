"""仅接收底稿中的公开媒体直链，不跟踪跳转或推断同版。"""
import csv
import hashlib
import io
import re
import urllib.parse
import urllib.request

from . import media, rules


def table(folder, number):
    path, = folder.glob(number+"_*.csv")
    text = path.read_bytes().decode("utf-8-sig").replace("\r\r\n", "\n")
    return csv.DictReader(io.StringIO(text))


def links(folder, hosts=None):
    hosts = rules.load()["hosts"] if hosts is None else hosts
    products = {r["原表ID"]: r for r in table(folder, "01")}
    configs = {(r["原表ID"], r["versionId"]): r for r in table(folder, "02")}
    sources = {(r["原表ID"], r["来源ID"]) for r in table(folder, "07")}
    jobs = {}
    for number, field in [("25", "录音或视频链接"), ("05", "媒体链接")]:
        for r in table(folder, number):
            url = r[field].strip()
            parsed = urllib.parse.urlsplit(url)
            if (parsed.scheme != "https" or parsed.netloc not in hosts
                    or not re.search(r"\.(mp4|mp3|wav|m4a|webm|ogg)$", parsed.path, re.I)):
                continue
            key = "direct_"+hashlib.sha256(url.encode()).hexdigest()[:24]
            product_id = r["原表ID"]
            product = products[product_id]
            version = r.get("versionId", "")
            cfg = configs.get((product_id, version), {}) if version else {}
            source = r.get("来源ID", "")
            ref = {"原表ID": product_id, "型号": product["产品名称"], "品牌": product["品牌/工作室"],
                   "品类": product.get("所属大类", ""), "versionId": version, "configuration": cfg.get("配置", ""),
                   "记录类型": cfg.get("记录类型", "待核"), "来源ID": source,
                   "来源已匹配": (product_id, source) in sources, "表": number, "类型": r["类型"]}
            job = jobs.setdefault(key, {"url": url, "refs": [],
                                        "video": parsed.path.lower().endswith((".mp4", ".webm"))})
            if ref not in job["refs"]:
                job["refs"].append(ref)
    return dict(sorted(jobs.items(), key=lambda item: item[1]["video"]))


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def download(job, folder, video=False):
    dest = folder/("source.mp4" if video else "audio.bin")
    if dest.exists():
        return
    tmp = folder/"download.partial"
    try:
        retrieve(job, tmp)
        if video:
            media.video_duration(tmp)
        elif job["video"]:
            audio = folder/"demux.mka"
            try:
                media.run("-i", tmp, "-map", "0:a:0", "-c:a", "copy", audio)
            except ValueError:
                raise ValueError("未能提取音轨")
            audio.replace(tmp)
        check = folder/"check.wav"
        try:
            media.decode(tmp, check)
        finally:
            check.unlink(missing_ok=True)
        tmp.replace(dest)
    finally:
        tmp.unlink(missing_ok=True)
        (folder/"demux.mka").unlink(missing_ok=True)


def retrieve(job, tmp):
    opener = urllib.request.build_opener(NoRedirect())
    limit = 80*1024**2
    with opener.open(job["url"], timeout=20) as response, tmp.open("wb") as f:
        size = int(response.headers.get("Content-Length", 0))
        if response.status != 200 or size > limit:
            raise ValueError("响应异常或超出 80 MiB")
        while chunk := response.read(262144):
            if f.tell()+len(chunk) > limit:
                raise ValueError("超出 80 MiB")
            f.write(chunk)
    if size and tmp.stat().st_size != size:
        raise ValueError("下载不完整")
