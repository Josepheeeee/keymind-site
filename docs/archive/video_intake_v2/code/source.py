"""公开搜索页或外部候选输入。受限立即停批，单条媒体失败保留状态。"""
import os
import subprocess
import tempfile
import json
import re
import time
from pathlib import Path
ROOT = Path(__file__).resolve().parents[2] / ".local/intake"
SOUND = re.compile("听听|听一下|试音|试听|打字[音声]|敲击|按键声|试打|声音展示|听声音|声音测试|开箱(?:实录)?原声|typing|sound test", re.I)
SOUND_TITLE = re.compile(SOUND.pattern + r"|键盘声音|按键录音|击键声", re.I)
REVIEW = re.compile("测评|评测|开箱|拆解|横评|讲解|对比|体验|全系|简评|review|teardown|unboxing", re.I)
DETAILED = re.compile("拆解|详解|详细|深度|全面|teardown", re.I)
GROUP = re.compile("全系|合集|横评|对比|盘点|推荐|多款|[两三四五六七八九十0-9]+款")


class Pause(Exception):
    pass


class Skipped(Exception):
    """单个来源不可用，不能据此推断无字幕。"""


class Transient(Skipped):
    """仅用于短时网络故障，不包含登录、风控和平台验证。"""


TRACE = re.compile(r"^INTAKE (view|playurl|subtitle|video_cdn|audio_cdn|cdn) "
                   r"(START|MEDIA_REDIRECT|OFFICIAL_MEDIA_BACKUP|REDIRECT_(?:IP|PLATFORM|HOST|AUTH|LOOP|LIMIT|PORT|TLS_4483|POLICY|PROTOCOL)|"
                   r"FETCH_ERROR|ECONNRESET|ETIMEDOUT|EAI_AGAIN|ENOTFOUND|ECONNREFUSED|EPIPE|"
                   r"UND_ERR_(?:CONNECT_TIMEOUT|SOCKET|HEADERS_TIMEOUT|BODY_TIMEOUT))$", re.M)


def failure(raw, channel=None, returncode=1):
    """原始诊断只在内存中判断。外传仅限白名单阶段和固定原因码。"""
    text = raw.decode("utf8", "replace")
    block = re.search(r"HTTP(?: Error)?\s+(?:302|401|403|412|429)\b|-(?:101|352|412|429|10403)\b|v_voucher|"
                      r"LOGIN_OR_VERIFY|AUTH_REQUIRED|need_login_subtitle|验证码|安全验证|登录|风控|captcha|访问过于频繁", text, re.I)
    if block:
        raise Pause(block[0])
    trace = TRACE.findall(text)
    stage, code = trace[-1] if trace else ("", "")
    prefix = stage + "/" if stage else ""
    if code.startswith("REDIRECT_"):
        raise Skipped(prefix + code)
    retry = re.search(r"fetch failed|\bterminated\b|ECONNRESET|ETIMEDOUT|EAI_AGAIN|ENOTFOUND|"
                      r"ECONNREFUSED|EPIPE|UND_ERR_(?:CONNECT_TIMEOUT|SOCKET|HEADERS_TIMEOUT|BODY_TIMEOUT)|"
                      r"HTTP\s+(?:408|500|502|503|504)\b", text, re.I)
    if retry:
        raise Transient(prefix + retry[0])
    if re.search(r"premature close|ERR_STREAM_PREMATURE_CLOSE|socket hang up|connection (reset|closed)|"
                 r"other side closed|stream (?:aborted|interrupted)|partial file|timed? ?out", text, re.I):
        raise Transient(prefix + "STREAM_INTERRUPTED")
    reason = re.search(r"HTTP \d{3}\b|API_ERROR -?\d{1,6}\b|UNKNOWN_CC|\bHOST\b|NO_PLAYABLE_STREAM|"
                       r"UNEXPECTED_REDIRECT|UNEXPECTED_HTML|FFMPEG_NOT_FOUND|ENAMETOOLONG|ENOENT|"
                       r"EACCES|ENOSPC|PAGE_MISMATCH|PAGE_NOT_FOUND", text)
    if reason:
        raise Skipped("MEDIA_HOST_REJECTED" if reason[0]=="HOST" else reason[0])
    if channel == "video":
        if re.search(r"moov atom not found|invalid data found|error opening input|corrupt input",text,re.I):
            raise Transient("ffmpeg/INCOMPLETE_STREAM")
        if re.search(r"ffmpeg (?:version|exited)|conversion failed|error muxing",text,re.I):
            raise Transient("ffmpeg/MERGE_FAILED")
        if re.search(r"DOWNLOAD_FAILED|ERR_STREAM|FETCH_ERROR", text):
            raise Transient(prefix + "DOWNLOAD_FAILED")
    if (returncode and (returncode != 1 or not text.strip() or text.strip()=="{}")
            or re.search(r"spawn .*EAGAIN|child process|subprocess|process exited", text, re.I)):
        raise Transient("BDOWN_PROCESS_EXIT")
    if re.search(r'\bURL\b',text):
        raise Skipped("MEDIA_URL_POLICY")
    raise Skipped(prefix + ("BDOWN_UNKNOWN_ERROR" if "UNKNOWN_ERROR" in text else "BDOWN_INVALID_RESPONSE"))


def srt(rows):
    def stamp(t):
        seconds, ms = divmod(round(t * 1000), 1000)
        return f"{seconds//3600:02}:{seconds//60%60:02}:{seconds%60:02},{ms:03}"
    return "\n\n".join(f"{i}\n{stamp(a)} --> {stamp(b)}\n{s}" for i, (a, b, s) in enumerate(rows, 1))


def read_cc(path):
    def seconds(t):
        h, m, s = t.replace(",", ".").split(":")
        return 3600 * int(h) + 60 * int(m) + float(s)
    rows = []
    for block in re.split(r"\n\s*\n", path.read_text("utf-8-sig").strip()):
        parts = block.splitlines()
        a, b = parts[1].split(" --> ")
        rows.append((seconds(a), seconds(b), " ".join(parts[2:])))
    return rows


def aliases(value):
    return list(dict.fromkeys(" ".join(part.split()) for part in re.split(r"[()（）/／|｜]+", value) if part.strip()))


AUDIO_WORDS = ("打字音", "原声", "纯享", "sound test")
PARAM_WORDS = ("拆解", "全面评测", "讲解")


def valid_term(term):
    return (isinstance(term,str) and len(term) <= 160 and
            term.endswith(tuple(" "+t for t in ("全系合集","横评","测评","开箱",*PARAM_WORDS,*AUDIO_WORDS))) and
            not re.search(r"[\x00-\x1f:=/()（）／]|cookie|token|sessdata|captcha|验证码|登录墙|v_voucher", term, re.I))


def valid_page(page):
    return isinstance(page,list) and all(isinstance(bv,str) and re.fullmatch(r"BV[A-Za-z0-9]{10}",bv) for bv in page)


def search_aliases(text):
    return aliases(re.sub(r"[:：]", " ", text))


def search_names(product):
    brands, models = map(search_aliases, product[:2])
    names = [*models, *(f"{b} {m}" for b in brands for m in models)]
    # 只改检索词。空格、字母数字分词不能扩展归属规则里的型号别名。
    for model in models:
        names.extend((model.replace(" ", ""), re.sub(r"(?<=[a-zA-Z])(?=\d)", " ", model)))
    return list(dict.fromkeys(names))


def rounds(product):
    brand, model, kind = product
    brands, models = search_aliases(brand), search_aliases(model)
    if not brands or not models or kind not in ("键盘", "轴体"):
        raise Pause("品牌、型号或品类无效")
    intents = ("测评", "开箱", "拆解")
    first = [f"{brands[0]} {kind} 全系合集", f"{brands[0]} {kind} 横评"]
    if brands[-1] != brands[0]:
        first.append(f"{brands[-1]} {kind} 横评")
    primary = [f"{brands[0]} {models[0]}", models[0]]
    second = [f"{name} {intent}" for intent in intents for name in primary]
    third = [f"{name} {intent}" for intent in (*intents,*PARAM_WORDS[1:],*AUDIO_WORDS[1:],"打字音")
             for name in search_names(product) if name not in primary or intent not in intents]
    return first, second, third


def keywords(product):
    return [term for group in rounds(product) for term in group]


def plan(product, gap):
    """先覆盖不同意图和别名，再翻页。页是否存在、是否已测由缓存决定。"""
    brands, primary, _ = rounds(product)
    names = search_names(product)
    if gap == "缺合格音频":
        words = AUDIO_WORDS
    elif gap == "缺字幕参数":
        words = PARAM_WORDS
    else:
        words = ("测评","开箱","拆解","打字音")
    terms = [] if gap in ("缺合格音频","缺字幕参数") else [*brands, primary[0], primary[2], primary[4]]
    # 轮转名称，避免同一意图在所有别名上反复占满预算。
    for i in range(len(names)):
        terms.extend(f"{names[(i+j)%len(names)]} {word}" for j,word in enumerate(words))
    terms = list(dict.fromkeys(terms))[:16]
    # 每轮先切一组别名再补以前的有效页，避免所有第一页都耗完才翻页。
    head = len(brands)+4 if terms[0] in brands else len(words)
    groups = [terms[:head]] + [terms[i:i+4] for i in range(head,len(terms),4)]
    for step in range(len(groups)+2):
        for page in (1,2,3):
            pos = step-page+1
            if not 0 <= pos < len(groups):
                continue
            for term in groups[pos]:
                if page == 1 or term not in brands:
                    yield term,page


def missing_pages(client, product, gap, seen=None):
    for term, number in plan(product,gap):
        pages = client.candidates.get(term, [])
        if len(pages) == number-1 and (not pages or (pages[-1] and
                (seen is None or not set(pages[-1]).difference(seen)))):
            yield term, number


def public_search(term, page):
    """只接受受控子进程的 BV 数组或固定错误码。授权只在 Node 进程内读取。"""
    env = {k: v for k,v in os.environ.items() if k.upper() not in ("BILI_COOKIE","NODE_OPTIONS","NODE_DEBUG")}
    try:
        res = subprocess.run(["node",str(Path(__file__).with_name("bdown.mjs")),term,str(page)],
                             capture_output=True, env=env, timeout=45)
        if res.returncode:
            reason = res.stderr.decode("utf8","replace").strip()
            if not re.fullmatch(r"AUTH_REQUIRED|SEARCH_[A-Z_]+|HTTP \d{3}|API_ERROR -\d+|V_VOUCHER|LOGIN_OR_VERIFY",reason):
                reason = "SEARCH_FAILED"
            raise Pause(reason)
        return json.loads(res.stdout)
    except subprocess.TimeoutExpired:
        raise Pause("SEARCH_TIMEOUT") from None
    except (OSError,subprocess.SubprocessError,ValueError):
        raise Pause("SEARCH_FAILED") from None


def invoke(root, bv, folder, channel, page=1):
    cli = root / "tools/bdown/node_modules/bilibilidown-cli/dist/bdown.js"
    if root != ROOT and not cli.is_file():
        # 独立试点只共用工具安装，不从主目录读取媒体、字幕、标题或候选。
        cli = ROOT / "tools/bdown/node_modules/bilibilidown-cli/dist/bdown.js"
    if not cli.is_file() or not re.fullmatch(r"BV[a-zA-Z0-9]{10}", bv):
        raise Skipped("bdown 未安装或 BV 无效")
    env = os.environ.copy()
    for key in ("BILI_COOKIE", "NODE_OPTIONS"):
        env.pop(key, None)
    env.update(TMP=str(folder), TEMP=str(folder), TMPDIR=str(folder))
    if channel != "subtitle":
        home = folder / "anonymous"
        home.mkdir()
        env.update(HOME=str(home), USERPROFILE=str(home))
    if channel == "video":
        import imageio_ffmpeg
        env["FFMPEG_PATH"] = imageio_ffmpeg.get_ffmpeg_exe()
    cmd = ["node", "--import", Path(__file__).with_name("bdown.mjs").as_uri(), str(cli)]
    if channel == "info":
        cmd += ["info", bv, "--json"]
    else:
        cmd += ["download", bv, "--page", str(page), "--with", channel, "-o", str(folder), "--json"]
        if channel == "video":
            cmd += ["--quality", "16"]
    try:
        res = subprocess.run(cmd, env=env, cwd=folder, capture_output=True, timeout=420 if channel == "video" else 90)
    except subprocess.TimeoutExpired as exc:
        # 超时前可能已经收到明确的访问限制，优先暂停。
        failure((exc.stderr or b"") + (exc.stdout or b"") + b"\ntimed out", channel)
    except subprocess.CalledProcessError as exc:
        failure((exc.stderr or b"") + (exc.stdout or b"") + b"\nsubprocess", channel,exc.returncode)
    except (BlockingIOError, ChildProcessError, subprocess.SubprocessError):
        raise Transient("BDOWN_PROCESS_EXIT") from None
    events = TRACE.findall(res.stderr.decode("utf8","replace"))
    if channel == "video" and events:
        print(f"{bv}_p{page}/video", " ".join(f"{s}/{c}" for s,c in events),flush=True)
    diagnostics = res.stderr + b"\n" + res.stdout
    if res.returncode:
        failure(diagnostics, channel, res.returncode)
    try:
        data = json.loads(res.stdout)
    except ValueError:
        failure(diagnostics, channel, res.returncode)
    if not isinstance(data, dict) or data.get("status") != "ok":
        failure(diagnostics, channel, res.returncode)
    if data.get("bvid") != bv or not isinstance(data.get("pages"), list) or not data["pages"]:
        raise Skipped("视频身份或分 P 异常")
    if any(not isinstance(p, dict) or not isinstance(p.get("page"), int) or p["page"] < 1
           or not isinstance(p.get("cid"), int) or p["cid"] < 1 for p in data["pages"]):
        raise Skipped("分 P 或 CID 无效")
    if channel == "info":
        if not isinstance(data.get("title"), str) or any(
                not isinstance(p.get("title", ""), str) or not isinstance(p.get("duration", 0), int)
                for p in data["pages"]):
            raise Skipped("视频元信息异常")
        return data
    if len(data["pages"]) != 1 or data["pages"][0].get("page") != page:
        raise Skipped("分 P 不匹配")
    part = data["pages"][0]
    return part


def local_cc(root, key):
    folder = root / "视频补采/字幕"
    path = folder / (key + ".srt")
    if not path.exists() and key.endswith("_p1"):
        path = folder / (key[:-3] + ".srt")
    return read_cc(path) if path.exists() else []


class Bili:
    def __init__(self, root=ROOT, candidates=None, searcher=None):
        self.root = root
        self.path = root / "v2/source_cache.json"
        state = json.loads(self.path.read_text("utf8")) if self.path.exists() else {}
        self.candidates = state.get("queries", {})
        self.searcher = searcher
        self.progress = state.get("progress", {})
        self.pending = state.get("pending")
        self.last_search = state.get("last_search", 0)
        self.views = state.get("views", {})
        self.tracks = state.get("tracks", {})
        self.replayed = state.get("replayed", {})
        self.pilot = state.get("pilot", [])
        self.failures = state.get("failures", {})
        self.skipped = set(self.failures)
        self.last = 0
        if candidates:
            self.ingest(candidates)

    def save(self):
        self.path.parent.mkdir(exist_ok=True, parents=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(dict(queries=self.candidates, views=self.views, tracks=self.tracks,
                                       progress=self.progress, pending=self.pending, last_search=self.last_search,
                                       replayed=self.replayed, failures=self.failures, pilot=self.pilot),
                                  ensure_ascii=False, indent=2), encoding="utf8")
        tmp.replace(self.path)

    def search_page(self, term, page, *, retry_network=False):
        pages = self.candidates.get(term, [])
        if 1 <= page <= len(pages):
            return pages[page-1]
        if not self.searcher or page != len(pages)+1 or page not in (1,2,3) or not valid_term(term):
            raise Pause("检索词或页码异常")
        if self.pending:
            wait = self.pending
            network = re.fullmatch(r"SEARCH_(?:TRANSPORT|TIMEOUT|ECONNRESET|ETIMEDOUT|EAI_AGAIN|ENOTFOUND|"
                                   r"ECONNREFUSED|UND_ERR_(?:SOCKET|CONNECT_TIMEOUT|HEADERS_TIMEOUT|BODY_TIMEOUT))",
                                   wait["reason"])
            if not (retry_network and network and not wait.get("retried")
                    and (term,page)==(wait["term"],wait["page"])):
                raise Pause(wait["reason"])
        delay = max(self.last_search+10-time.time(), self.last+10-time.monotonic())
        if delay > 0:
            time.sleep(delay)
        self.last_search = time.time()
        self.pending = dict(term=term, page=page, reason="SEARCH_INTERRUPTED")
        if retry_network:
            self.pending["retried"] = True
        self.save()
        print("公开搜索",term,"第",page,"页",flush=True)
        try:
            items = self.searcher(term,page)
            if not valid_page(items):
                raise Pause("SEARCH_FORMAT")
        except (Pause, OSError, ValueError, subprocess.SubprocessError) as exc:
            reason = str(exc)
            if not re.fullmatch(r"AUTH_REQUIRED|SEARCH_[A-Z_]+|HTTP \d{3}|(?:API_ERROR )?-\d+|V_VOUCHER|LOGIN_OR_VERIFY|验证码|captcha",reason,re.I):
                reason = "SEARCH_FAILED"
            self.pending["reason"] = reason
            raise Pause(reason) from None
        finally:
            self.last = time.monotonic()
            self.last_search = time.time()
            self.save()
        self.ingest({term:{str(page):items}})
        return self.candidates[term][page-1]

    def ingest(self, results):
        # 仅接收公开关键词和 BV，不保存 URL、请求头或完整浏览器响应。
        if not isinstance(results, dict):
            raise Pause("候选格式异常")
        for term, items in results.items():
            if not valid_term(term) or not isinstance(items,(list,dict)):
                raise Pause("无效检索词或浏览器受限")
            if isinstance(items,dict):
                if not items or not set(items) <= {"1","2","3"}:
                    raise Pause("候选页码异常")
                pages = [(int(k)-1,items[k]) for k in sorted(items)]
            else:
                pages = list(enumerate(items if items and isinstance(items[0], list) else [items]))
            if any(not valid_page(page) for _,page in pages):
                raise Pause("候选格式异常或浏览器受限")
            current = list(self.candidates.get(term, []))
            for pos, page in pages:
                if pos > len(current):
                    raise Pause("请先补齐前一页")
                if pos == len(current):
                    current.append([])
                current[pos] = list(dict.fromkeys(current[pos] + page))
            self.candidates[term] = current
            if self.pending and self.pending["term"] == term and self.pending["page"] <= len(current):
                self.pending = None
            self.save()

    def batches(self, product):
        seen = set()
        groups = rounds(product)
        for i, group in enumerate(groups):
            items = []
            for term in group:
                if term in self.candidates:
                    items.extend(self.candidates[term][0])
            if i == 2:
                for term in keywords(product):
                    for page in self.candidates.get(term, [])[1:]:
                        items.extend(page)
            batch = [bv for bv in dict.fromkeys(items) if bv not in seen]
            seen.update(batch)
            yield batch

    def search(self, product):
        for group in self.batches(product):
            yield from group

    def _skip(self, key, reason, attempts=1):
        self.failures[key] = dict(reason=reason, attempts=attempts)
        self.skipped.add(key)
        self.save()
        print(f"{key} 已跳过，{reason}", flush=True)
        raise Skipped(reason)

    def call(self, bv, channel, page=1, cid=None):
        if self.pending:
            raise Pause(self.pending["reason"])
        key = f"{bv}_p{page}/{channel}"
        if key in self.skipped:
            raise Skipped("本批已失败")
        for attempt, delay in enumerate((6, 6, 12), 1):
            wait = self.last + delay - time.monotonic()
            if wait > 0:
                time.sleep(wait)
            try:
                data = self._attempt(bv, channel, page, cid)
            except (Transient, TimeoutError, ConnectionError, subprocess.TimeoutExpired) as exc:
                reason = str(exc) if isinstance(exc, Transient) else "NETWORK_TIMEOUT"
                if attempt < 3:
                    print(f"{key} {reason}，第 {attempt} 次失败，短退避重试",flush=True)
                    continue
                self._skip(key, reason, attempt)
            except Skipped as exc:
                self._skip(key, str(exc), attempt)
            except (OSError, ValueError, KeyError, TypeError, IndexError):
                self._skip(key, "本地文件或响应格式异常", attempt)
            except Pause as exc:
                raise Pause(f"{key} {exc}") from None
            finally:
                self.last = time.monotonic()
            if self.failures.pop(key, None):
                self.save()
            return data

    def _attempt(self, bv, channel, page, cid):
        with tempfile.TemporaryDirectory(dir=self.root) as tmp:
            folder = Path(tmp)
            data = invoke(self.root, bv, folder, channel, page)
            if channel == "info":
                return data
            if data["cid"] != cid:
                raise Skipped("CID 已变化")
            name = data["artifacts"][channel]
            if not name and channel == "subtitle":
                return []
            if not isinstance(name,str) or not name:
                raise Skipped("NO_PLAYABLE_STREAM")
            path = Path(name).resolve()
            if not path.is_relative_to(folder) or not path.is_file():
                raise Skipped("产物路径异常")
            if channel == "subtitle":
                rows = read_cc(path)
                if not rows or not all(a < b and s.strip() for a, b, s in rows):
                    raise Skipped("字幕内容异常")
                return rows
            if not path.stat().st_size:
                raise Transient("EMPTY_STREAM")
            dest = self.root / "cache" / f"{bv}_p{page}" / "source.mp4"
            dest.parent.mkdir(parents=True, exist_ok=True)
            if not dest.exists():
                path.rename(dest)
            return dest

    def pages(self, bv, refresh=False):
        if bv not in self.views or refresh:
            view = self.call(bv, "info")
            parts = []
            for part in view["pages"]:
                title = view["title"]
                if len(view["pages"]) > 1:
                    title += " " + part.get("title", "")
                if not title.strip() or re.search(r"https?://|cookie|token=|sessdata", title, re.I):
                    self._skip(f"{bv}_p1/info", "标题异常")
                parts.append(dict(bvid=bv, number=part["page"], key=f"{bv}_p{part['page']}",
                                  cid=part["cid"], title=title, duration=int(part.get("duration", 0))))
            self.views[bv] = parts
            self.save()
        yield from self.views[bv]

    def _resolve(self, page):
        if page.get("cid") is not None:
            return
        bv, key = page["bvid"], page["key"]
        current = self.views.get(bv, [])
        if not current or any(p.get("cid") is None for p in current):
            current = list(self.pages(bv, refresh=True))
        fresh = next((p for p in current if p["key"] == key), None)
        if not fresh or not fresh["cid"] or fresh["number"] != page["number"]:
            self._skip(f"{key}/info", "分 P 无法核实")
        if self.tracks.get(key, {}).get("cid") not in (None, fresh["cid"]):
            self._skip(f"{key}/info", "已缓存 CID 不匹配")
        page.update(fresh)

    def cc(self, page):
        key = page["key"]
        cached = self.tracks.get(key)
        try:
            rows = local_cc(self.root, key)
        except (ValueError, OSError, IndexError):
            self._skip(f"{key}/subtitle", "本地字幕内容异常", 0)
        if cached and cached.get("cid") is not None:
            if page["cid"] is not None and cached["cid"] != page["cid"]:
                self._skip(f"{key}/subtitle", "已缓存 CID 不匹配", 0)
            page["cid"] = cached["cid"]
        if not rows and cached and not cached["native_cc"]:
            return []
        if not rows:
            self._resolve(page)
            rows = self.call(page["bvid"], "subtitle", page["number"], page["cid"])
            if rows is None or (not rows and cached and cached["native_cc"]):
                self._skip(f"{key}/subtitle", "字幕状态未知或与历史记录冲突")
            if rows:
                path = self.root / "视频补采/字幕" / (key + ".srt")
                path.parent.mkdir(parents=True, exist_ok=True)
                tmp = path.with_suffix(".tmp")
                tmp.write_text(srt(rows), encoding="utf8")
                tmp.replace(path)
        current = dict(title=page["title"], duration=page["duration"],
                       cid=page["cid"], native_cc=bool(rows))
        if cached != current:
            self.tracks[key] = current
            self.save()
        return rows

    def download(self, page, rows):
        key = page["key"]
        path = self.root / "cache" / key / "source.mp4"
        if rows and not local_cc(self.root, key):
            cc = self.root / "视频补采/字幕" / (key + ".srt")
            cc.write_text(srt(rows), encoding="utf8")
        if not path.exists():
            self._resolve(page)
            return self.call(page["bvid"], "video", page["number"], page["cid"])
        return path

    def retry_videos(self):
        """只恢复旧版未细分的 /video 失败。沿用原来的 BV、分 P、CID 与 CC，不重查。"""
        for task, error in list(self.failures.items()):
            key, _, stage = task.partition("/")
            if (stage != "video" or error.get("attempts") != 1 or
                    error.get("reason") not in ("请求失败","UNEXPECTED_REDIRECT","HOST")):
                continue
            track = self.tracks.get(key)
            bv = key.split("_")[0]
            page = next((p for p in self.views.get(bv, []) if p["key"]==key), None)
            if not track or not page or not page.get("cid") or page["cid"] != track.get("cid"):
                print(task, "CID 未核实，保留失败状态", flush=True)
                continue
            try:
                rows = local_cc(self.root,key)
                if track.get("native_cc") != bool(rows):
                    print(task,"原字幕状态不一致，保留失败状态",flush=True)
                    continue
                self.skipped.discard(task)
                self.download(page,rows)
            except (Skipped, ValueError, OSError, IndexError):
                continue
            # 既有无 CC 补声失败不能借回放开启转写，讲解需由 choose 重新确认资格。
            if not rows:
                self.replayed[key] = {"intent":"typing"}
            self.failures.pop(task,None)
            self.save()
            print(task,"已恢复",flush=True)



STAGES = (8,16,24)
BV_LIMIT = STAGES[-1]
UNRELATED = re.compile("鼠标垫|笔记本维修|键盘侠|钢琴|游戏实况|直播回放|壁纸|电竞比赛|键帽开箱|键帽展示|抽奖结果")


def priority(page, exact):
    title = page["title"]
    review = bool(REVIEW.search(title))
    long = (page.get("duration") or 0) >= 120
    detail = review and (bool(DETAILED.search(title)) or len(set(REVIEW.findall(title))) > 1)
    return (bool(exact(title)), long and review, detail, review, bool(SOUND_TITLE.search(title)), long)


def unusable_video(error):
    """来源本身失效可移出候选池。字幕接口超时、解析异常等仍然是未知。"""
    reason = str(error)
    if re.search(r"字幕|UNKNOWN_CC|subtitle|caption", reason, re.I) and not re.search(r"-404\b|NO_PLAYABLE_STREAM", reason):
        return False
    return bool(re.search(
        r"-404\b|HTTP(?: Error)?\s+(?:404|410)\b|NO_PLAYABLE_STREAM|"
        r"无可用(?:视频)?流|视频(?:已删除|失效|不可用|不存在|元信息异常|身份或分 P 异常)|"
        r"分 P (?:无法核实|不匹配|或 CID 无效)|标题异常|(?:元数据|视频)格式(?:失效|异常|错误)",
        reason, re.I))


def batches_for_gap(client, product, pid, gap, seen, relevant, exact):
    """只在上次产物合并后求下一批。断点中的 BV 重建 CC 状态，但不重复计费。"""
    if pid is None and not (isinstance(client,Bili) and client.searcher):
        groups = list(client.batches(product))
        for i, group in enumerate(groups):
            reserve = sum(bool(g) for g in groups[i+1:])*2
            yield group, STAGES[0]-reserve, 12-reserve, i == len(groups)-1
        return
    used = client.progress.setdefault(pid, []) if pid else []
    if pid and not client.searcher:
        # 外部整页已完成共享标题预查时，先筛全页再给每款分配名额。
        # 恢复此前已占用的 BV，不能用新一轮输入重置预算或丢失字幕状态。
        pool = list(client.search(product))
        if all(b in client.views or b+"_p1/info" in client.failures for b in pool):
            ranked = {}
            for bv in pool:
                for part in client.views.get(bv, []):
                    title = part["title"]
                    if bv not in used and not UNRELATED.search(title) and relevant(title):
                        ranked[bv] = max(ranked.get(bv, ()), priority(part,exact))
            remaining = list(used) + sorted(ranked,key=ranked.get,reverse=True)
            for limit in STAGES:
                yield remaining[:limit],limit,limit,True
                if len(remaining)<=limit:
                    if len(remaining)<limit:
                        yield [],limit,limit,True
                    break
            return
    brands = rounds(product)[0]
    if used:
        yield list(used), len(used), len(used), True
    else:
        # 兼容旧断点和浏览器预喂。先恢复已经在本目录核实的来源。
        groups = list(client.batches(product))
        if client.searcher:
            groups[0] = groups[0][:2]
        known = [bv for group in groups for bv in group if bv in client.views or bv+"_p1/info" in client.failures]
        if known:
            yield known, STAGES[0], STAGES[0], True
        groups = [g for g in groups if g]
        for i, group in enumerate(groups):
            cap = STAGES[0] - sum(min(len(g),2) for g in groups[i+1:])
            yield group, cap, cap, i == len(groups)-1
    fetched = set()
    while len(seen) < BV_LIMIT:
        state = gap()
        if state == "双齐":
            break
        limit = next(n for n in STAGES if len(seen)<n)
        # 每个品牌词最多两个名额。型号页首批四条，再给同一缺口的缓存四个名额。
        batch = []
        tail = []
        for term, number in plan(product,state):
            pages = client.candidates.get(term, [])
            if number <= len(pages):
                values = pages[number-1]
                quota = 2 if term in brands else 4
                batch = [bv for bv in values[:quota] if bv not in seen]
                if batch:
                    break
                if term not in brands:
                    stop = STAGES[0] if (term,number) in fetched else None
                    tail.extend(bv for bv in values[quota:stop] if bv not in seen)
        if not batch and tail:
            batch = list(dict.fromkeys(tail))
        if not batch:
            missing = next(missing_pages(client,product,state,seen),None) if client.searcher else None
            if missing:
                print(pid,state,"已纳入",len(seen),"上限",limit,flush=True)
                term, number = missing
                client.search_page(term,number)
                fetched.add(missing)
                continue
            # 其余外部预喂仍可补另一种缺口，品牌长页不能吃完型号预算。
            batch = [bv for group in list(client.batches(product))[1:] for bv in group if bv not in seen]
            if not batch:
                yield [],limit,limit,True
                if gap() == state:
                    break
                continue
        yield batch, limit, limit, True


def choose(client, product, relevant, stats, exact=None, *, pid=None, gap=None):
    exact = exact or relevant
    gap = gap or (lambda: "证据不足")
    reviews = []
    typing = []
    seen = set()
    checked = set()
    parts_seen = set()
    unknown = False
    usable_cc = False
    attempted = set()
    asr_count = 0
    for group, limit, metadata_limit, flush in batches_for_gap(client,product,pid,gap,seen,relevant,exact):
        ranked = []
        for bv in group:
            if bv in seen:
                continue
            if len(seen) >= metadata_limit or len(checked) >= limit:
                break
            seen.add(bv)
            if pid is not None and bv not in client.progress[pid]:
                client.progress[pid].append(bv)
                client.save()
            try:
                parts = list(client.pages(bv))
            except Skipped:
                # 元数据阶段尚未确认它是本款的有效候选，不影响其他已核实的来源。
                continue
            for page in parts:
                if (not isinstance(page, dict) or not isinstance(page.get("title"), str)
                        or page.get("bvid") != bv or not isinstance(page.get("duration") or 0, (int, float))):
                    continue
                label = page["title"]
                if UNRELATED.search(label) or not relevant(label):
                    continue
                ranked.append((priority(page, exact), page))
            if len({p["bvid"] for _, p in ranked}) >= limit - len(checked) + 2:
                break
        for score, page in sorted(ranked, key=lambda item: item[0], reverse=True):
            bv = page["bvid"]
            if bv not in checked and len(checked) >= limit:
                continue
            part_id = bv, page.get("number", page.get("key", 1))
            if part_id in parts_seen:
                continue
            parts_seen.add(part_id)
            checked.add(bv)
            stats["搜源"] = True
            try:
                rows = client.cc(page)
            except Skipped as exc:
                if str(exc) == "本批已失败" and isinstance(getattr(client, "failures", None), dict):
                    exc = client.failures.get(f"{page.get('key')}/subtitle", {}).get("reason", exc)
                unknown |= not unusable_video(exc)
                continue
            if rows is None:
                unknown = True
                continue
            # 缺 CID 的旧标题可能在取字幕时更新，重新核对当前标题。
            if UNRELATED.search(page["title"]) or not relevant(page["title"]):
                continue
            print(page.get("key", bv), "原生 CC 句数", len(rows), flush=True)
            if rows:
                stats["原生CC"] = True
                yield page, rows, "native_cc"
                # 调用方尝试下载后恢复迭代。确实没有媒体可用时保留 CC 命中，
                # 但不让失效来源挡住其余已确认无 CC 的讲解。网络抖动不抹掉 CC。
                failures = getattr(client, "failures", {})
                video = failures.get(f"{page.get('key')}/video", {}) if isinstance(failures, dict) else {}
                usable_cc |= not unusable_video(video.get("reason", ""))
                continue
            # “开箱＋打字音”有两种可能用途，不能因为命中开箱而失去补声资格。
            title = page["title"]
            score = priority(page, exact)
            pure = re.search(r"开箱(?:实录)?原声|纯享|无解说|无口播", title)
            if REVIEW.search(title) and (not pure or re.search(r"测评|评测|拆解|讲解|review|teardown", title, re.I)):
                reviews.append((score, part_id, page))
            if exact(title) and SOUND_TITLE.search(title) and not GROUP.search(title):
                typing.append((not REVIEW.search(title), part_id, page))
        if not flush or (unknown and not usable_cc):
            continue
        # 未决字幕和已确认原生 CC 跨轮有效。三条讲解额度也不因补词重置。
        end_stage = not group or len(seen) in STAGES or pid is None
        if not usable_cc and end_stage:
            for _, part_id, page in sorted(reviews, key=lambda item: item[0], reverse=True):
                if part_id not in attempted and asr_count < 3:
                    attempted.add(part_id)
                    asr_count += 1
                    yield page, [], "asr_aux"
        for _, part_id, page in sorted(typing, key=lambda item: item[0], reverse=True):
            if part_id not in attempted and (end_stage or usable_cc or not REVIEW.search(page["title"])):
                attempted.add(part_id)
                yield page, [], "typing"
