"""TEMP_TEST_ONLY: 测试阶段录音回听。上线前移除本模块和 api.py 注册入口。"""

import json
import re
import shutil
from collections import Counter
from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import FileResponse

from backend.infrastructure.voice_trace import TRACE_ID, redact


def _regular(path):
    return path.is_file() and path.resolve() == path and path.stat().st_nlink == 1


def _recording(folder):
    return (
        re.fullmatch(TRACE_ID, folder.name)
        and folder.is_dir()
        and folder.resolve() == folder
        and any((folder / name).is_file() for name in ("meta.json", "audio.wav"))
    )


def _folders(root):
    if root.is_dir() and root.resolve() == root:
        for folder in root.iterdir():
            if _recording(folder):
                yield folder


def _summary(folder, trace):
    path = folder / "meta.json"
    try:
        if not _regular(path):
            return
        meta = (
            trace.meta.copy() if trace else json.loads(path.read_text(encoding="utf8"))
        )
        if (
            not isinstance(meta, dict)
            or meta.get("traceId") != folder.name
            or meta["status"] not in ("completed", "cancelled", "error", "recording")
            or type(meta["durationMs"]) is not int
            or meta["durationMs"] < 0
            or not all(
                isinstance(meta[key], str)
                for key in ("provider", "model", "finalTranscript", "criteriaSummary")
            )
        ):
            return
        datetime.fromisoformat(meta["createdAt"])
        audio = folder / "audio.wav"
        return dict(
            traceId=folder.name,
            createdAt=meta["createdAt"],
            status=meta["status"],
            durationMs=meta["durationMs"],
            provider=redact(meta["provider"]),
            model=redact(meta["model"]),
            transcript=redact(meta["finalTranscript"]),
            criteriaSummary=redact(meta["criteriaSummary"]),
            hasAudio=meta["status"] != "recording"
            and _regular(audio)
            and audio.stat().st_size > 44,
        )
    except (KeyError, TypeError, ValueError, OSError):
        # 一条损坏的元信息不能阻断其他回听，也不把文件异常返回给浏览器。
        return


def install_voice_review(app, traces, valid_origin):
    def same_origin(request: Request):
        # 同源 <audio> 可以没有 Origin。拒绝无 Origin 的跨站媒体嵌入。
        site = request.headers.get("sec-fetch-site")
        if not valid_origin(request) or site not in (None, "same-origin", "none"):
            raise HTTPException(403)

    router = APIRouter(
        prefix="/api/v1/dev/voice-traces", dependencies=[Depends(same_origin)]
    )
    readers = Counter()

    def find(token):
        if not re.fullmatch(TRACE_ID, token):
            raise HTTPException(404)
        folder = traces.root / token
        if not _recording(folder):
            raise HTTPException(404)
        return folder

    def busy(token):
        trace = traces.active.get(token)
        return readers[token] or (trace and trace.meta["status"] == "recording")

    @router.get("")
    def recordings():
        # 旧录音可能较多，读取磁盘时不阻塞收音。
        with traces.lock:
            active = traces.active.copy()
        items = []
        for folder in _folders(traces.root):
            if row := _summary(folder, active.get(folder.name)):
                items.append(row)
        return {"items": sorted(items, key=lambda row: row["createdAt"], reverse=True)}

    def reserve_audio(traceId: str):
        with traces.lock:
            folder = find(traceId)
            trace = traces.active.get(traceId.lower())
            path = folder / "audio.wav"
            if trace and trace.meta["status"] == "recording":
                raise HTTPException(409)
            if not _regular(path) or path.stat().st_size <= 44:
                raise HTTPException(404)
            readers[traceId.lower()] += 1
        try:
            yield path
        finally:
            with traces.lock:
                token = traceId.lower()
                readers[token] -= 1
                if not readers[token]:
                    del readers[token]

    @router.get("/{traceId:path}/audio")
    def audio(path=Depends(reserve_audio)):
        return FileResponse(
            path,
            media_type="audio/wav",
            headers={
                "X-Content-Type-Options": "nosniff",
                "Cross-Origin-Resource-Policy": "same-origin",
            },
        )

    def remove(token=None):
        with traces.lock:
            folders = (
                [find(token)] if token is not None else list(_folders(traces.root))
            )
            # 先检查整批，遇到录制或播放中的文件不删除任何记录。
            keys = (
                [token.lower()]
                if token is not None
                else traces.active.keys() | readers.keys()
            )
            if any(busy(key) for key in keys):
                raise HTTPException(409)
            for folder in folders:
                try:
                    shutil.rmtree(folder)
                except OSError:
                    raise HTTPException(503) from None
                traces.active.pop(folder.name.lower(), None)
            if token is None:
                traces.active.clear()
            return {"deleted": len(folders)}

    @router.delete("/{traceId:path}")
    def delete_one(traceId: str):
        return remove(traceId)

    @router.delete("")
    def clear():
        return remove()

    app.include_router(router)
