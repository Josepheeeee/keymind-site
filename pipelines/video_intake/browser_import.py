"""收取指定下载目录的已完成导出，不调用网络或读取浏览器配置。"""
import argparse
import re
import shutil
import time
from pathlib import Path
from tempfile import NamedTemporaryFile

from . import media
from .core import BV, digest, parse, queue, save
from .__main__ import BASE, read, mapped_samples

AUDIO = {".wav",".mp3",".m4a",".aac",".flac",".ogg",".opus",".mka",".m4s"}
KEY = BV+r"_p[1-9]\d*"


def approved(base):
    """只扩展本地归档范围，不给线索分配销售版本。"""
    jobs = queue(mapped_samples(base), {})
    jobs.update(queue(read(base/"queue.json", []), read(base/"aliases.json", {})))
    result = {k.removeprefix("bili_"):v for k,v in jobs.items() if k.startswith("bili_")}
    for key in read(base/"浏览器分P.json", []):
        if re.fullmatch(KEY, key):
            result.setdefault(key, [])
    platform = base/"平台"
    sources = [(platform/"统一队列.json",False),(platform/"B站检索/待导出.json",True)]
    for path, filtered in sources:
        for raw, item in read(path,{}).items():
            key = raw.removeprefix("bili_")
            if not re.fullmatch(KEY,key) or (filtered and item.get("通过") is not True):
                continue
            refs = result.setdefault(key,[])
            for ref in item.get("refs",[]):
                candidate = dict(ref,versionId="",configuration="")
                if candidate not in refs:
                    refs.append(candidate)
    return result


def identity(stem, allowed):
    ids = re.findall(BV, stem)
    if len(ids) != 1 or not re.search(BV+r"(?![a-zA-Z0-9])", stem):
        raise ValueError("文件名需要唯一、完整的 BV 编号")
    # 先移除编号，避免将 BV 内部的 P 和数字误读为分 P。
    title = stem.replace(ids[0], "_")
    markers = re.findall(r"(?i)(?<![a-z0-9])p[ _-]?(\d+)(?![a-z0-9])|第\s*(\d+)\s*p", title)
    prefix = ids[0]+"_p"
    if len(markers) > 1:
        raise ValueError("存在多个分 P 标记")
    if markers:
        return prefix+str(int(markers[0][0] or markers[0][1]))
    matches = {key for key in allowed if key.startswith(prefix)}
    if matches != {prefix+"1"}:
        raise ValueError("白名单未唯一匹配首 P，请标注 _pN 或提供文件名映射")
    return prefix+"1"


def ingest(src, base, allowed, mapping):
    if src.is_symlink() or not src.is_file():
        raise ValueError("仅接受普通文件")
    key = mapping.get(src.name) or identity(src.stem, allowed)
    if not re.fullmatch(BV+r"_p[1-9]\d*",key) or key not in allowed:
        raise ValueError("不在本批队列或分 P 不匹配")
    if src.suffix.lower() not in AUDIO | {".mp4",".srt"} or "asr_aux" in src.name.lower():
        raise ValueError("仅接受浏览器音视频或原始字幕")
    video = src.suffix.lower()==".mp4"
    audio_only = src.suffix.lower() in AUDIO
    folder = base/"cache"/key
    target = folder/("source.mp4" if video else "audio.bin")
    if not video and not audio_only:
        target = base/"视频补采/字幕"/(key+".srt")
    if src.suffix.lower()==".srt" and key.endswith("_p1"):
        legacy = target.with_name(key.split("_")[0]+".srt")
        if legacy.exists() and not target.exists():
            target = legacy
    target.parent.mkdir(parents=True,exist_ok=True)
    stamp = src.stat()
    if not 0 < stamp.st_size <= 500*1024**2:
        raise ValueError("空文件或超过 500 MiB")
    if src.resolve()==target.resolve():
        return "已归档"
    with NamedTemporaryFile(dir=target.parent, suffix=src.suffix, delete=False) as f:
        tmp = Path(f.name)
    try:
        shutil.copyfile(src,tmp)
        checksum = digest(tmp)
        if digest(src)!=checksum or src.stat().st_mtime_ns != stamp.st_mtime_ns:
            raise ValueError("下载尚未完成")
        if target.exists() and digest(target)!=checksum:
            raise ValueError("与已有归档冲突，保留两个原件")
        if video or audio_only:
            duration = None
            if video:
                with tmp.open("rb") as f:
                    if f.read(8)[4:]!=b"ftyp":
                        raise ValueError("非 MP4 容器")
                duration = media.video_duration(tmp)
            elif (folder/"source.mp4").exists():
                duration = media.video_duration(folder/"source.mp4")
            check = tmp.with_suffix(".verify.wav")
            try:
                audio = media.decode(tmp,check)
                if duration is not None and abs(duration-audio)>1500:
                    raise ValueError("音画时长不符")
                if video and (folder/"audio.bin").exists():
                    cached = media.decode(folder/"audio.bin",check)
                    if abs(duration-cached)>1500:
                        raise ValueError("视频与已缓存音轨时长不符")
            finally:
                check.unlink(missing_ok=True)
        else:
            video_path = folder/"source.mp4"
            duration = media.video_duration(video_path) if video_path.exists() else None
            if (folder/"audio.bin").exists():
                check = tmp.with_suffix(".verify.wav")
                try:
                    duration = media.decode(folder/"audio.bin",check)
                finally:
                    check.unlink(missing_ok=True)
            parse(tmp.read_text("utf-8-sig"), duration)
        duplicate = target.exists()
        if not duplicate:
            tmp.rename(target)
        if digest(target)!=checksum or digest(src)!=checksum:
            raise ValueError("复核摘要不一致，保留原件")
        src.unlink()
        return "同内容去重" if duplicate else "已导入"
    finally:
        tmp.unlink(missing_ok=True)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--from-dir", type=Path, default=BASE/"浏览器导出")
    parser.add_argument("--process", action="store_true", help="归档后离线切片")
    args = parser.parse_args()
    inbox = args.from_dir
    if inbox == BASE/"浏览器导出":
        inbox.mkdir(parents=True,exist_ok=True)
    mapping = read(BASE/"浏览器映射.json",{})
    allowed = approved(BASE)
    registered = set(read(BASE/"浏览器已导入.json",[]))
    report = {}
    start = time.monotonic()
    for src in sorted(inbox.iterdir(),key=lambda p:p.suffix.lower()):
        if src.suffix.lower() not in AUDIO | {".mp4",".srt"} or not (src.name in mapping or
                any(k.split("_")[0] in src.stem for k in allowed)):
            continue
        try:
            report[src.name] = ingest(src,BASE,allowed,mapping)
            registered.add(mapping.get(src.name) or identity(src.stem, allowed))
            save(BASE/"浏览器已导入.json", sorted(registered))
        except (OSError,RuntimeError,ValueError) as exc:
            report[src.name] = str(exc)
    save(BASE/"浏览器导入.json",dict(seconds=round(time.monotonic()-start,3), files=report))
    print(report)
    if args.process and registered:
        from .__main__ import main as process
        process(["--browser"])


if __name__=="__main__":
    main()
