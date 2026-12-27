"""仅在显式开启时挂载的本机挑图与配色工作台。"""

import base64
import binascii
import re
from contextlib import contextmanager
from ipaddress import ip_address
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import FileResponse, HTMLResponse
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from backend.experimental_v3.media_appearance import refresh_appearance
from backend.experimental_v3.media_manifest import (
    clear_studio, edit_manifest, entry_key, load_manifest, media_dir, set_selected_photo, summary, touch,
    validate_media_name,
)
from backend.experimental_v3.media_pipeline import MAX_IMAGE_BYTES, store_photo
from backend.experimental_v3.schema import KEYBOARD_SCHEMA

API = "/api/v1/local/media-review"
SHA = r"^[a-f0-9]{64}$"
MAX_BASE64 = ((MAX_IMAGE_BYTES + 2) // 3) * 4
COLORS = {"case_color", "alpha_color", "mod_color", "accent_color", "legend_color", "studio_bg"}


class Edit(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    entryKey: str = Field(min_length=1, max_length=512)


class Select(Edit):
    sha256: str | None = Field(pattern=SHA)


class Reject(Edit):
    sha256: str = Field(pattern=SHA)
    rejected: bool


class Upload(Edit):
    filename: str = Field(min_length=1, max_length=255)
    dataBase64: str = Field(min_length=1, max_length=MAX_BASE64)


class Appearance(Edit):
    appearance3d: dict[str, str | int | bool] = Field(min_length=1)


class StudioPrefer(Edit):
    studioPrefer: Literal["auto", "real_topdown", "ai_topdown", "render_3d"]


def _body(model):
    """先校验本机请求，再限量读取 JSON。分块请求同样受限。"""
    async def read(request: Request):
        limit = 8192 + (MAX_BASE64 if model is Upload else 0)
        data = bytearray()
        async for chunk in request.stream():
            if len(data) + len(chunk) > limit:
                raise HTTPException(413, "提交内容过大")
            data.extend(chunk)
        try:
            return model.model_validate_json(data)
        except ValidationError:
            raise HTTPException(422, "提交的字段不完整或格式有误") from None

    return Depends(read)


def _validate_appearance(values):
    for field, value in values.items():
        if field in COLORS:
            if not isinstance(value, str) or not re.fullmatch(r"#[0-9a-fA-F]{6}", value):
                raise ValueError("颜色需使用六位十六进制格式，例如 #263e2b")
        elif field in ("has_knob", "has_screen", "manual_override"):
            if type(value) is not bool:
                raise ValueError("外观开关应为布尔值")
        elif field == "layout_pct":
            if type(value) is not int or not 60 <= value <= 100:
                raise ValueError("配列需为 60 到 100 之间的整数")
        elif field in ("case_material", "keycap_profile"):
            if value not in KEYBOARD_SCHEMA[field].enum_values:
                raise ValueError("外壳材质或键帽高度无效")
        else:
            raise ValueError("不支持的外观字段")


def _candidate(manifest, entry, sha):
    for candidate in entry["candidates"]:
        if candidate["sha256"] == sha:
            return candidate
    # 同型号候选在挑图时才复制，单个配色的剔除或恢复不会改变型号参考图。
    model = manifest["entries"].get(entry_key(entry["model_id"]))
    if model and model is not entry:
        for candidate in model["candidates"]:
            if candidate["sha256"] == sha:
                entry["candidates"].append(candidate.copy())
                return entry["candidates"][-1]
    raise HTTPException(404, "此型号没有该候选图")


def install_media_review(app, folder, valid_origin):
    root = media_dir(folder)

    def local_only(request: Request):
        host = request.headers.get("host", "")
        try:
            local = request.client and ip_address(request.client.host).is_loopback
        except ValueError:
            local = False
        if (
            not local
            or not re.fullmatch(r"(?:localhost|127\.0\.0\.1|\[::1\])(?::\d{1,5})?", host, re.I)
            or not valid_origin(request)
            or request.headers.get("origin") not in (None, request.scope["scheme"] + "://" + host)
            or request.headers.get("sec-fetch-site") not in (None, "same-origin", "none")
        ):
            raise HTTPException(403, "仅限本机同源访问")

    router = APIRouter(dependencies=[Depends(local_only)])

    @router.get("/local/media-review")
    def page():
        return HTMLResponse(PAGE, headers={
            "Content-Security-Policy": "default-src 'self'; img-src 'self' data:; style-src 'unsafe-inline'; "
            "script-src 'unsafe-inline'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'",
        })

    @router.get(API + "/entries")
    def entries():
        manifest = load_manifest(root)
        return {"entries": list(manifest["entries"].values()), "summary": summary(manifest)}

    def photo_path(name):
        path = root / "photos" / name
        try:
            if (validate_media_name(name) and name.endswith(".webp")
                    and path.resolve() == path and path.is_file() and path.stat().st_nlink == 1):
                return path
        except (OSError, RuntimeError, ValueError):
            pass
        raise HTTPException(404, "图片不存在")

    @router.get(API + "/photo/{name}")
    def photo(name: str):
        return FileResponse(photo_path(name), media_type="image/webp", headers={
            "X-Content-Type-Options": "nosniff", "Cross-Origin-Resource-Policy": "same-origin",
        })

    @contextmanager
    def editing(key):
        with edit_manifest(root) as manifest:
            entry = manifest["entries"].get(key)
            if entry is None:
                raise HTTPException(404, "条目不存在")
            previous = entry["appearance_3d"].copy()
            yield manifest, entry
            if previous != entry["appearance_3d"]:
                clear_studio(entry)
            touch(entry)

    def select_photo(entry, sha):
        if sha is not None:
            photo_path(sha + ".webp")
        set_selected_photo(entry, sha)
        entry.update(manual_selection=True, status="ok" if sha else "missing")
        refresh_appearance(entry, root)

    @router.post(API + "/select")
    def select(body: Select = _body(Select)):
        with editing(body.entryKey) as (manifest, entry):
            if body.sha256 and _candidate(manifest, entry, body.sha256)["rejected"]:
                raise ValueError("请先恢复已剔除的照片")
            select_photo(entry, body.sha256)
        return {"entry": entry, "summary": summary(manifest)}

    @router.post(API + "/reject")
    def reject(body: Reject = _body(Reject)):
        with editing(body.entryKey) as (manifest, entry):
            _candidate(manifest, entry, body.sha256)["rejected"] = body.rejected
            if body.rejected and body.sha256 == entry["selected_photo_sha"]:
                select_photo(entry, None)
        return {"entry": entry, "summary": summary(manifest)}

    @router.post(API + "/upload")
    def upload(body: Upload = _body(Upload)):
        try:
            data = base64.b64decode(body.dataBase64, validate=True)
        except (ValueError, binascii.Error):
            raise ValueError("图片编码无效") from None
        with editing(body.entryKey) as (manifest, entry):
            # 文件名仅供客户端展示，存储名始终由归一化后的内容生成。
            image = store_photo(data, root)
            sha = image["sha256"]
            for old in entry["candidates"]:
                if old["sha256"] == sha:
                    old["rejected"] = False
                    break
            else:
                entry["candidates"].append(image)
            select_photo(entry, sha)
        return {"entry": entry, "summary": summary(manifest)}

    @router.post(API + "/studio-prefer")
    def studio_prefer(body: StudioPrefer = _body(StudioPrefer)):
        with editing(body.entryKey) as (manifest, entry):
            if entry.get("studio_prefer", "auto") != body.studioPrefer:
                entry["studio_prefer"] = body.studioPrefer
                clear_studio(entry)
        return {"entry": entry, "summary": summary(manifest)}

    @router.post(API + "/appearance")
    def appearance(body: Appearance = _body(Appearance)):
        _validate_appearance(body.appearance3d)
        with editing(body.entryKey) as (manifest, entry):
            current = entry["appearance_3d"]
            # 材质、边框等单独调整应保留逐键取色。人工改键帽分区色时让新颜色生效。
            if any(key in body.appearance3d and body.appearance3d[key] != current[key]
                   for key in ("layout_pct", "alpha_color", "mod_color", "accent_color")):
                current["key_colors"] = {}
            current.update(body.appearance3d, manual_override=True)
        return {"entry": entry, "summary": summary(manifest)}

    app.include_router(router)


PAGE = r"""<!doctype html>
<html lang="zh-CN">
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<link rel="icon" href="data:,">
<title>挑图与配色工作台 · KeyMind</title>
<style>
:root { --pine:#263e2b; --line:#dedfd6; --muted:#606a5e; --soft:#ecf0e6; color:var(--pine);
  background:#faf9f5; font:14px/1.5 "PingFang SC","Microsoft YaHei",sans-serif }
* { box-sizing:border-box }
body { margin:auto; max-width:1580px; padding:0 3vw 28px }
button,input,select { min-width:0; color:inherit; font:inherit; background:white;
  border:1px solid var(--line); border-radius:10px; padding:9px 13px; accent-color:var(--pine) }
button,select,input[type=color],input[type=checkbox] { cursor:pointer }
button:hover:not(:disabled) { background:var(--soft); border-color:var(--pine) }
button:disabled { opacity:.5; cursor:default }
button.primary { background:var(--pine); border-color:var(--pine); color:white; font-weight:600 }
button.primary:hover:not(:disabled) { background:#365c3d }
button.plain { border:0; background:none; padding:6px 8px }
[hidden] { display:none !important }
h1,h2,p { margin:0 }
h1 { font-size:clamp(18px,2vw,24px); letter-spacing:.02em }
h2 { font-size:17px }
small,.muted { color:var(--muted); font-size:13px }
.row,header { display:flex; flex-wrap:wrap; gap:10px; align-items:center; justify-content:space-between }
header { padding:23px 0 }
header b { font:700 26px Georgia,serif; letter-spacing:-1px; margin-right:8px }
.tag { padding:4px 9px; color:var(--pine); background:var(--soft); border-radius:7px; font-size:12px }
.tag.warning { color:#803b07; background:#ffedcc; font-weight:700; border:1px solid #e9bc72 }
main { display:grid; grid-template-columns:260px minmax(0,1fr) 294px; align-items:start; gap:18px }
aside,article,form,#blank { background:white; border:1px solid var(--line); border-radius:20px;
  padding:20px; min-width:0; box-shadow:0 4px 18px #263e2b04 }
aside { display:flex; flex-direction:column; gap:12px; max-height:calc(100dvh - 115px); padding:16px }
#search { width:100%; background:#faf9f5 }
#filters { display:flex; gap:3px; background:#f2f2ed; padding:3px; border-radius:10px }
#filters button { flex:1; padding:6px 0; background:none; border:0; font-size:13px; border-radius:8px }
#filters [aria-pressed=true] { background:white; box-shadow:0 1px 4px #263e2b20; font-weight:bold }
#list { overflow:auto; min-height:130px }
#list button { display:grid; gap:3px; width:100%; text-align:left; padding:11px; border:0; overflow-wrap:anywhere }
#list [aria-current=true] { background:var(--soft); box-shadow:inset 3px 0 var(--pine) }
#list small { display:flex; gap:6px; align-items:baseline }
#list .tag { justify-self:start; padding:1px 6px }
#studioPrefer { width:auto; margin:0 }
#list i { margin-left:auto; font-style:normal; font-size:12px; white-space:nowrap; color:#946129 }
#list i.ok { color:#306b44 }
#blank { grid-column:2/-1; text-align:center; padding:12vh 18px }
article { display:grid; grid-template-columns:minmax(0,1fr); gap:14px; overflow-wrap:anywhere }
#title { font-size:21px }
#viewer { background:#f5f4ee; width:100%; aspect-ratio:1.68; min-height:210px; position:relative;
  display:grid; place-items:center; border-radius:15px; overflow:hidden }
#hero { position:absolute; width:100%; height:100%; object-fit:contain; background:white }
#viewer button { position:absolute; top:50%; transform:translateY(-50%); border-radius:50%;
  height:38px; width:38px; padding:0; font-size:24px; line-height:1; box-shadow:0 2px 6px #263e2b12 }
#prev { left:10px }
#next { right:10px }
#empty { text-align:center; color:var(--muted); padding:30px }
#empty svg { width:44px; display:block; margin:0 auto 10px; opacity:.75 }
#strip { display:flex; gap:8px; overflow:auto; padding:2px }
#strip button { position:relative; flex:none; width:80px; height:58px; padding:3px }
#strip img { width:100%; height:100%; object-fit:contain; border-radius:7px }
#strip [aria-current=true] { border-color:var(--pine); outline:1px solid var(--pine) }
#strip span { font-size:11px; position:absolute; right:1px; bottom:1px; border-radius:6px;
  padding:1px 5px; background:var(--pine); color:white }
#strip .removed { opacity:.5 }
#strip .removed span { background:#903d28 }
#reject { color:#903d28 }
#drop { display:grid; place-items:center; gap:2px; border:1px dashed #bec8b8; padding:14px; background:#faf9f5 }
#album.drag #drop { outline:2px solid var(--pine); background:var(--soft) }
form { display:grid; gap:16px }
#stage { padding:20px 12px; border-radius:12px }
#board { background:var(--case); padding:6px; border-radius:6px; box-shadow:0 3px 5px #263e2b29 }
#board div { display:flex; gap:2px; margin:2px 0 }
#board i { height:12px; background:var(--alpha); box-shadow:inset 0 -1px 1px #0003; border-radius:2px;
  flex:1; font:normal 8px/12px sans-serif; color:var(--legend); text-align:center }
#board .mod { background:var(--mod); flex:1.55 }
#board .accent { background:var(--accent) }
#board .knob { border-radius:50%; flex:none; width:12px }
#board .screen { flex:2; background:#243229 }
#swatches { display:grid; gap:9px }
#swatches label { display:flex; align-items:center; gap:10px; cursor:pointer }
#swatches input { width:36px; height:29px; padding:0; background:none; border:none }
#swatches input::-webkit-color-swatch-wrapper { padding:0 }
#swatches input::-webkit-color-swatch { border-radius:7px; border:1px solid #0002 }
#swatches code { margin-left:auto; color:var(--muted) }
#options { display:grid; grid-template-columns:1fr 1fr; gap:12px }
#options input[type=number],select { width:100%; margin-top:5px; padding:8px }
#options input[type=checkbox] { margin:0 7px 0 0; vertical-align:middle; width:16px; height:16px }
#notice { position:fixed; bottom:20px; left:50%; transform:translateX(-50%); text-align:center;
  background:var(--pine); color:white; padding:11px 20px; border-radius:12px; width:max-content; max-width:90vw }
#notice:empty { display:none }
@media(max-width:1080px) {
  main { grid-template-columns:230px minmax(0,1fr) }
  aside { grid-row:1 / span 2; position:sticky; top:12px }
  form { grid-column:2 }
}
@media(max-width:740px) {
  main { display:flex; flex-direction:column; gap:12px; align-items:stretch }
  header { padding:16px 3px; gap:6px }
  header b { font-size:22px; margin-right:0 }
  aside,article,form { padding:14px; border-radius:15px }
  aside { position:static; gap:8px }
  #list { height:124px; min-height:0 }
  #list button { padding:8px; gap:0 }
  #viewer button { width:32px; height:32px }
  #actions { gap:5px }
  #actions button { padding:8px 10px }
  #summary { font-size:12px }
}
</style>
<header>
  <div class="row"><b>KeyMind</b><h1>挑图与配色工作台</h1><span class="tag">仅本机</span></div>
  <span class="muted" id="summary"></span>
</header>
<main>
  <aside>
    <div class="row"><h2>型号与配色</h2><small id="count"></small></div>
    <input id="search" type="search" placeholder="搜索品牌、型号或配色" aria-label="搜索品牌、型号或配色">
    <div id="filters">
      <button value="all">全部</button><button value="missing">缺图</button>
      <button value="needs_review">待复核</button><button value="ok">已选</button>
    </div>
    <div id="list"></div>
  </aside>
  <div id="blank" class="muted">正在读取本机相册…</div>
  <article id="album" hidden>
    <div class="row"><div><small id="subtitle"></small><h2 id="title"></h2></div>
      <div class="row"><span class="tag" id="origin" hidden></span><span class="tag" id="badge"></span></div>
    </div>
    <div id="viewer">
      <img id="hero" alt="当前候选照片" hidden>
      <div id="empty">
        <svg viewBox="0 0 48 48" fill="none" stroke="currentColor" stroke-width="2" aria-hidden="true">
          <rect x="4" y="8" width="40" height="32" rx="5"/><circle cx="16" cy="19" r="4"/>
          <path d="M5 35l11-8 7 5 10-12 11 10"/>
        </svg>
        <p id="placeholder"></p>
      </div>
      <button id="prev" aria-label="上一张">‹</button><button id="next" aria-label="下一张">›</button>
    </div>
    <div class="row muted"><span id="source"></span><span id="position"></span></div>
    <div id="strip" aria-label="候选相册"></div>
    <div class="row">
      <label>封面偏好
        <select id="studioPrefer">
          <option value="auto">自动</option><option value="real_topdown">实拍优先</option>
          <option value="ai_topdown">AI 转正优先</option><option value="render_3d">仅 3D 影棚</option>
        </select>
      </label>
      <span class="tag" id="studioSource"></span>
    </div>
    <small>修改后需要离线重绘。工作台不会调用 AI。手动外观始终使用 3D 影棚。</small>
    <div class="row" id="actions">
      <button id="primary" class="primary">设为主图</button>
      <button id="reject">剔除</button>
      <button id="clear" class="plain">标为缺图</button>
    </div>
    <button id="drop"><strong>选择本地图片，或拖放到此处</strong><small>单张不超过 12 MB，上传后自动设为主图</small></button>
    <input id="file" type="file" accept="image/jpeg,image/png,image/webp,image/gif" hidden>
  </article>
  <form id="editor" hidden>
    <div class="row"><h2>3D 外观</h2><span id="mode" class="tag"></span></div>
    <div id="stage"><div id="board" role="img" aria-label="配色示意图"></div></div>
    <div id="swatches"></div>
    <div id="options">
      <label>配列（%）<input id="layout_pct" type="number" min="60" max="100" required></label>
      <label>外壳材质<select id="case_material">
        <option value="plastic">塑料</option><option value="aluminum">铝合金</option>
        <option value="pc">聚碳酸酯</option><option value="acrylic">亚克力</option><option value="wood">木质</option>
      </select></label>
      <label><input type="checkbox" id="has_knob">旋钮</label>
      <label><input type="checkbox" id="has_screen">小屏</label>
    </div>
    <div class="row"><small>保存后保留手动设置</small><button id="reset" type="button" class="plain">撤销修改</button></div>
    <button class="primary" id="save">保存外观</button>
  </form>
</main>
<div id="notice" role="status"></div>
<script>
"use strict";
const $ = id => document.getElementById(id);
const api = "/api/v1/local/media-review/";
const entries = new Map();
const models = new Map();
const tags = {missing:"缺图", needs_review:"待复核", ok:"已选"};
const studioTags = {real_topdown:"实拍正俯拍", ai_topdown:"AI 转正俯拍", render_3d:"3D 影棚"};
const colors = {case_color:"外壳",alpha_color:"主键区",mod_color:"功能区",accent_color:"强调色",legend_color:"字符"};
let current, photos, index, timer, dirty = false;
let statusFilter = "all", search = "";

function node(tag, text, cls = "") {
  const element = document.createElement(tag);
  element.textContent = text;
  element.className = cls;
  return element;
}

function notify(message) {
  clearTimeout(timer);
  $("notice").textContent = message;
  timer = setTimeout(() => $("notice").textContent = "", 3400);
}

function remember(entry) {
  entries.set(entry.entry_key, entry);
  if (entry.color_key === "__default__") models.set(entry.model_id, entry);
}

function stats(summary) {
  $("summary").textContent = "有主图 " + summary.with_photo + " / " + summary.total_entries +
    "　·　缺图 " + summary.missing_photo + "　·　手动外观 " + summary.manual_overrides;
}

function colorName(entry) {
  return entry.color_key === "__default__" ? "型号默认" : entry.color_key;
}

function discard() {
  return !dirty || confirm("外观修改尚未保存，确定放弃这些修改吗？");
}

function renderList(preferred, preferredPhoto) {
  for (const button of $("filters").children) {
    button.setAttribute("aria-pressed", button.value === statusFilter);
  }
  const matches = [...entries.values()].filter(e =>
    (statusFilter === "all" || e.status === statusFilter) &&
    [e.model_id, e.brand, e.model_name, colorName(e)].join(" ").toLowerCase().includes(search)
  );
  const next = matches.find(e => e.entry_key === preferred) || matches[0];
  $("count").textContent = matches.length + " 条";
  $("list").replaceChildren();
  for (const entry of matches) {
    const button = node("button", "");
    button.append(node("strong", entry.brand + " " + entry.model_name));
    const meta = node("small", colorName(entry));
    meta.append(node("i", tags[entry.status], entry.status));
    button.append(meta, node("span", studioTags[entry.studio_source] || "未生成", "tag"));
    button.setAttribute("aria-current", entry === next);
    button.onclick = () => {
      if (current === entry || !discard()) return;
      $("list").querySelector('[aria-current="true"]').setAttribute("aria-current", "false");
      button.setAttribute("aria-current", "true");
      showEntry(entry);
    };
    $("list").append(button);
  }
  $("blank").hidden = !!next;
  $("blank").textContent = entries.size ? "没有匹配的条目，请更换关键词或筛选条件。" : "相册为空，请先运行媒体管线的初始化命令。";
  $("album").hidden = $("editor").hidden = !next;
  if (next !== current) showEntry(next, preferredPhoto);
}

function showEntry(entry, preferredPhoto) {
  current = entry;
  dirty = false;
  if (!entry) return;
  $("title").textContent = entry.brand + " " + entry.model_name;
  $("subtitle").textContent = entry.model_id + "　·　" + colorName(entry);
  $("badge").textContent = tags[entry.status];
  const selected = entry.candidates.find(p => p.sha256 === entry.selected_photo_sha);
  const searched = selected?.origin === "web_search";
  $("origin").hidden = !searched && selected?.origin !== "local_import";
  $("origin").classList.toggle("warning", searched);
  $("origin").textContent = searched ? "搜索补源 · 待核对型号" : "本地导入";
  $("origin").title = selected?.search_query || "";
  $("studioSource").textContent = studioTags[entry.studio_source] || "未生成";
  $("studioPrefer").value = entry.studio_prefer || "auto";
  const available = new Map(entry.candidates.map(photo => [photo.sha256, photo]));
  for (const photo of models.get(entry.model_id)?.candidates || []) {
    if (!available.has(photo.sha256)) available.set(photo.sha256, photo);
  }
  photos = [...available.values()];
  $("strip").replaceChildren();
  photos.forEach((photo, i) => {
    const button = node("button", "", photo.rejected ? "removed" : "");
    const image = new Image();
    image.alt = "候选图 " + (i + 1);
    image.loading = "lazy";
    image.src = api + "photo/" + encodeURIComponent(photo.filename);
    button.append(image);
    if (photo.rejected) button.append(node("span", "已剔除"));
    else if (photo.sha256 === entry.selected_photo_sha) button.append(node("span", "主图"));
    button.onclick = () => showPhoto(i);
    $("strip").append(button);
  });
  showPhoto(Math.max(0, photos.findIndex(p => p.sha256 === (preferredPhoto || entry.selected_photo_sha))));
  resetEditor();
}

function showPhoto(i) {
  index = i;
  const photo = photos[i];
  const selected = photo && current.selected_photo_sha === photo.sha256;
  $("hero").hidden = $("strip").hidden = !photo;
  $("empty").hidden = !!photo;
  $("placeholder").textContent = "还没有候选图，可拖入本地照片";
  $("prev").hidden = $("next").hidden = photos.length < 2;
  const approved = selected && current.status === "ok";
  $("primary").disabled = !photo || photo.rejected || approved;
  $("primary").textContent = approved ? "已设为主图" : selected ? "确认主图" : "设为主图";
  $("reject").disabled = !photo;
  $("reject").textContent = photo?.rejected ? "恢复候选" : "剔除";
  $("clear").disabled = !current.selected_photo_sha;
  const shared = photo && !current.candidates.some(p => p.sha256 === photo.sha256);
  const hint = shared ? "型号参考图，请核对配色 · " : "";
  $("source").textContent = photo ? hint + photo.source_type + " · " + photo.width + " × " + photo.height : "暂无候选";
  if (photo?.search_query) $("source").textContent += " · 搜索词 " + photo.search_query;
  $("source").title = photo?.source_page_url || photo?.source_url || "";
  $("position").textContent = photo ? (i + 1) + " / " + photos.length : "";
  if (!photo) return;
  $("hero").src = api + "photo/" + encodeURIComponent(photo.filename);
  const buttons = $("strip").children;
  for (const button of buttons) button.setAttribute("aria-current", button === buttons[i]);
  $("strip").scrollLeft = buttons[i].offsetLeft - buttons[0].offsetLeft - $("strip").clientWidth / 2 + 40;
}

$("hero").onerror = () => {
  $("hero").hidden = true;
  $("empty").hidden = false;
  $("placeholder").textContent = "无法读取本地照片，请重新上传";
  $("primary").disabled = true;
};

for (const [id, text] of Object.entries(colors)) {
  const label = node("label", text);
  const input = document.createElement("input");
  input.type = "color";
  input.id = id;
  label.prepend(input);
  label.append(node("code", ""));
  $("swatches").append(label);
}

function resetEditor() {
  const appearance = current.appearance_3d;
  for (const id of [...Object.keys(colors), "layout_pct", "case_material"]) $(id).value = appearance[id];
  for (const id of ["has_knob", "has_screen"]) $(id).checked = appearance[id];
  $("mode").textContent = appearance.manual_override ? "手动设置" : "自动配色";
  dirty = false;
  preview();
}

function preview() {
  const board = $("board");
  $("stage").style.backgroundColor = current.appearance_3d.studio_bg;
  for (const id of Object.keys(colors)) {
    board.style.setProperty("--" + id.split("_")[0], $(id).value);
    $(id).nextElementSibling.textContent = $(id).value;
  }
  board.replaceChildren();
  const keys = $("layout_pct").valueAsNumber >= 96 ? 17 : 13;
  for (let row = 0; row < 5; row++) {
    const line = node("div", "");
    for (let col = 0; col < keys; col++) {
      const cls = row === 0 && !col || row === 2 && col === keys-1 ? "accent" :
        !col || col >= 12 || row === 4 ? "mod" : "";
      const key = node("i", row === 2 && col === 2 ? "S" : "", cls);
      if (row === 4 && col === 3) { key.style.flex = 5; col += 4; }
      line.append(key);
    }
    if (!row && $("has_screen").checked) line.append(node("i", "", "screen"));
    if (!row && $("has_knob").checked) line.append(node("i", "", "accent knob"));
    board.append(line);
  }
}

async function save(action, data, message) {
  const main = document.querySelector("main");
  if (main.inert || (action !== "appearance" && !discard())) return;
  main.inert = true;
  try {
    const response = await fetch(api + action, {
      method:"POST", headers:{"Content-Type":"application/json"},
      body:JSON.stringify({entryKey:current.entry_key, ...data})
    });
    const result = await response.json();
    if (!response.ok) throw new Error(result.detail || "保存失败");
    const entry = result.entry;
    remember(entry);
    stats(result.summary);
    renderList(entry.entry_key, action === "upload" ? entry.selected_photo_sha : photos[index]?.sha256);
    notify(message);
  } catch (err) {
    notify(err instanceof TypeError ? "本机服务连接失败" : err.message);
  } finally {
    main.inert = false;
  }
}

function upload(file) {
  if (!file) return;
  if (file.size > 12 * 1024 * 1024) return notify("图片不能超过 12 MB");
  const target = current;
  const reader = new FileReader();
  reader.onerror = () => notify("图片读取失败");
  reader.onload = () => {
    if (current !== target) return notify("条目已切换，请重新选择图片");
    save("upload", {filename:file.name, dataBase64:reader.result.split(",")[1]}, "照片已上传并设为主图");
  };
  reader.readAsDataURL(file);
}

$("search").oninput = () => {
  if (!discard()) return $("search").value = search;
  search = $("search").value.trim().toLowerCase();
  renderList();
};
for (const button of $("filters").children) button.onclick = () => {
  if (!discard()) return;
  statusFilter = button.value;
  renderList();
};
$("prev").onclick = () => showPhoto((index + photos.length - 1) % photos.length);
$("next").onclick = () => showPhoto((index + 1) % photos.length);
$("primary").onclick = () => save("select", {sha256:photos[index].sha256}, "已设为主图");
$("studioPrefer").onchange = async () => {
  await save("studio-prefer", {studioPrefer:$("studioPrefer").value}, "封面偏好已保存，请离线重绘");
  $("studioPrefer").value = current.studio_prefer || "auto";
};
$("clear").onclick = () => save("select", {sha256:null}, "已标为缺图");
$("reject").onclick = () => {
  const {sha256, rejected} = photos[index];
  save("reject", {sha256, rejected:!rejected}, rejected ? "已恢复候选" : "已剔除照片");
};
$("drop").onclick = () => $("file").click();
$("file").onchange = () => { upload($("file").files[0]); $("file").value = ""; };
$("album").ondragover = event => { event.preventDefault(); $("album").classList.add("drag"); };
$("album").ondragleave = () => $("album").classList.remove("drag");
$("album").ondrop = event => {
  event.preventDefault();
  $("album").classList.remove("drag");
  upload(event.dataTransfer.files[0]);
};
$("editor").oninput = () => { dirty = true; $("mode").textContent = "尚未保存"; preview(); };
$("reset").onclick = resetEditor;
$("editor").onsubmit = event => {
  event.preventDefault();
  const appearance3d = {layout_pct:$("layout_pct").valueAsNumber, case_material:$("case_material").value,
    has_knob:$("has_knob").checked, has_screen:$("has_screen").checked};
  for (const id of Object.keys(colors)) appearance3d[id] = $(id).value;
  save("appearance", {appearance3d}, "外观已保存");
};
window.onbeforeunload = event => { if (dirty) { event.preventDefault(); event.returnValue = true; } };
fetch(api + "entries").then(response => response.json()).then(result => {
  result.entries.forEach(remember);
  stats(result.summary);
  renderList();
}).catch(() => $("blank").textContent = "读取相册失败，请检查本机服务。");
</script>
</html>"""
