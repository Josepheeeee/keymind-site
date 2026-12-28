import type { Criteria, Result, VoiceAction } from "./features/catalog/types";
type Frame = {
  segmentId: number;
  revision: number;
  text: string;
  isFinal: boolean;
};
type Revisions = { criteriaRevision: number; viewActionRevision: number };
type Hooks = {
  level?: (level: number, onset: boolean) => void;
  cancel: () => void;
  preview: (
    text: string,
    base: Criteria,
    locked: string[],
    signal: AbortSignal,
    rev: Revisions,
    isFinal: boolean,
    emit?: (snapshot: Result) => void,
    confirmed?: Criteria,
  ) => Promise<Result | void>;
  paint: (result: Result, isFinal: boolean) => void;
  subtitle: (text: string) => void;
  warn: (text: string) => void;
};
// “别”只在否定操作或独立叫停时打断，避免误伤“办公室别吵”“有什么区别”。
const negatedAction =
  /(?:别|不(?:要|用|想|能|必|准|许|需要)?|勿|禁止|停止|暂停|暂缓|取消)(?:再|先|继续|帮我|给我|去|急着|自动)*(?:试听|听|播|放|对比|比较|比一下|比一比|把|将)/u;
const correctionCue = new RegExp(
  negatedAction.source +
    "|不对|改到|改成|改为|取消|去掉|不用|不想|不要|先等等|不限|算了|撤销|(?:^|[，,。！？])(?:请)?(?:先)?别$",
  "gu",
);
function fillerOnly(text: string) {
  const rest = text.replace(
    /[\s，,。；;！？!?、…嗯呃啊哦唔呀吧呢]+|うん|然后(?:是)?|还有就是|就是|那个|帮我看一下/g,
    "",
  );
  return /^(?:帮我?|Oh\.?|I|对|我需要|我是|需要的是)?$/i.test(rest);
}

function fieldValue(criteria: Criteria, key: string) {
  return (
    criteria[key as keyof Criteria] ??
    (key === "requiredQty"
      ? 1
      : ["colors", "equalPriorityGroups"].includes(key)
        ? []
        : null)
  );
}
function changedFields(previous: Criteria, next: Criteria) {
  const keys = new Set([...Object.keys(previous), ...Object.keys(next)]);
  return [...keys].filter(
    (key) =>
      JSON.stringify(fieldValue(previous, key)) !==
      JSON.stringify(fieldValue(next, key)),
  );
}
type SpanKind = "command" | "knowledge";
type SegmentAnchor = { segmentId: number; offset: number; atEnd: boolean };
type PreviewRequest = {
  isFinal: boolean;
  text: string;
  segments: Map<number, string>;
  consumedEnds: Partial<Record<SpanKind, number>>;
  revision: number;
  controller: AbortController;
  promise?: Promise<Result | undefined>;
};
export class Skydive {
  criteriaRevision = 0;
  viewActionRevision = 0;
  base: Criteria = {};
  confirmed: Criteria = {};
  active: Criteria = {};
  locked = new Set<string>();
  segments = new Map<number, string>();
  previous: Criteria[] = [];
  startView = 0;
  last = -1;
  hooks: Hooks;
  semanticPreview = false;
  private isFinal = false;
  private segmentId?: number;
  private provisionalCount = 0;
  private timer?: ReturnType<typeof setTimeout>;
  private pending?: () => void;
  private inflight?: PreviewRequest;
  private anchors: Partial<Record<SpanKind, SegmentAnchor>> = {};
  private settled?: { text: string; revision: number; result: Result };
  constructor(hooks: Hooks) {
    this.hooks = hooks;
  }
  revisions() {
    return {
      criteriaRevision: this.criteriaRevision,
      viewActionRevision: this.viewActionRevision,
    };
  }
  begin(criteria: Criteria, semanticPreview = false) {
    this.interrupt();
    this.semanticPreview = semanticPreview;
    this.isFinal = false;
    this.segmentId = undefined;
    this.provisionalCount = 0;
    this.settled = undefined;
    this.base = criteria;
    this.confirmed = criteria;
    this.active = criteria;
    this.startView = this.viewActionRevision;
    this.locked.clear();
    this.segments.clear();
    this.anchors = {};
    this.previous = [];
    this.last = -1;
  }
  private clearPending() {
    clearTimeout(this.timer);
    this.pending = undefined;
  }
  interrupt() {
    this.clearPending();
    const request = this.inflight;
    this.inflight = undefined;
    request?.controller.abort();
    this.hooks.cancel();
  }
  private matches(preview: { text: string; revision: number }) {
    return (
      preview.text === this.transcript() &&
      preview.revision === this.criteriaRevision
    );
  }
  // 只保留全文和修订号均匹配的在途定稿。
  prepareFinish() {
    if (this.inflight?.isFinal && this.matches(this.inflight))
      this.clearPending();
    else this.interrupt();
  }
  viewChange() {
    this.viewActionRevision++;
    this.interrupt();
  }
  manual(changes: Criteria) {
    this.interrupt();
    this.settled = undefined;
    const next = { ...this.active, ...changes };
    if (changedFields(this.active, next).length) {
      this.previous.push(this.active);
      this.criteriaRevision++;
    }
    this.confirmed = this.active = next;
    Object.keys(changes).forEach((key) => this.locked.add(key));
    return this.active;
  }
  undo() {
    this.interrupt();
    const prev = this.previous.pop();
    if (!prev) return;
    for (const key of changedFields(prev, this.active)) this.locked.add(key);
    this.confirmed = this.active = prev;
    this.criteriaRevision++;
    return prev;
  }
  transcript() {
    return Array.from(this.segments.values()).join("，");
  }
  private reviseAnchor(
    anchor: SegmentAnchor | undefined,
    segmentId: number,
    previous: string,
    text?: string,
  ) {
    if (
      !anchor?.atEnd ||
      anchor.segmentId !== segmentId ||
      !text ||
      text === previous
    )
      return;
    // 段末随整句修订移动。开始追加新内容后，边界固定在续说前的位置。
    if (text.startsWith(previous)) {
      anchor.atEnd = false;
      return;
    }
    if (anchor === this.anchors.knowledge) {
      // ASR 可能把“98配列呢”一次改成“98配列，什么是PBT”。
      // 仅问句尾词被修订且已有续说时，把边界留在保留下来的原文末尾。
      const stem = previous.replace(/[呢吗啊呀吧，,。!?！？…\s]+$/u, "");
      if (
        stem &&
        text.startsWith(stem) &&
        !fillerOnly(text.slice(stem.length))
      ) {
        anchor.offset = Array.from(stem).length;
        anchor.atEnd = false;
        return;
      }
    }
    anchor.offset = Array.from(text).length;
  }
  private consumeSpan(kind: SpanKind, spanEnd: number) {
    // 在途增量可能已改写字幕，服务端的码点区间只对应发出请求时的分段。
    let offset = spanEnd;
    for (const [segmentId, text] of this.inflight?.segments ?? this.segments) {
      const length = Array.from(text).length;
      if (offset > length) {
        offset -= length + 1;
        continue;
      }
      const previous = this.anchors[kind];
      if (
        offset > 0 &&
        (!previous ||
          segmentId > previous.segmentId ||
          (segmentId === previous.segmentId && offset > previous.offset))
      ) {
        const anchor = { segmentId, offset, atEnd: offset === length };
        this.anchors[kind] = anchor;
        if (this.inflight) this.inflight.consumedEnds[kind] = spanEnd;
        this.reviseAnchor(
          anchor,
          segmentId,
          text,
          this.segments.get(segmentId),
        );
      }
      return;
    }
  }
  private spanOffset(kind: SpanKind) {
    const anchor = this.anchors[kind];
    if (!anchor) return 0;
    let start = 0;
    for (const [segmentId, text] of this.segments) {
      if (segmentId > anchor.segmentId) return start;
      const length = Array.from(text).length;
      if (segmentId === anchor.segmentId)
        return start + Math.min(anchor.offset, length);
      start += length + 1;
    }
    // 空定稿可能撤掉最后一段，此时全文末尾没有分隔符。
    return Math.max(0, start - 1);
  }
  private spanConsumed(kind: SpanKind, spanStart: number) {
    // 字幕改短后，同一条流的后续帧仍使用原请求坐标。
    return (
      spanStart < this.spanOffset(kind) ||
      spanStart < (this.inflight?.consumedEnds[kind] ?? 0)
    );
  }
  consumeCommand(spanEnd: number) {
    this.consumeSpan("command", spanEnd);
  }
  commandOffset() {
    return this.spanOffset("command");
  }
  commandConsumed(spanStart: number) {
    return this.spanConsumed("command", spanStart);
  }
  commandCurrent({ spanStart, spanEnd }: VoiceAction) {
    const original = this.inflight?.text;
    if (!original) return false;
    const latest = this.transcript();
    const points = Array.from(original);
    // 旧响应没有区间时，只信任完全没变的全文。
    if (spanStart == null && spanEnd == null) {
      if (latest !== original) return false;
      spanStart = 0;
      spanEnd = points.length;
    }
    if (
      spanStart == null ||
      spanEnd == null ||
      !Number.isInteger(spanStart) ||
      !Number.isInteger(spanEnd) ||
      spanStart < 0 ||
      spanStart >= spanEnd ||
      spanEnd > points.length
    )
      return false;

    // 服务端按码点标记。原文到动作末尾必须保持不变，允许后面继续说。
    const prefix = points.slice(0, spanEnd).join("");
    if (!latest.startsWith(prefix)) return false;
    // 模型可能只圈出“听第二个”，漏掉同句的“别”或紧随其后的叫停。
    const boundary = /[，,。；;！？!?]/u;
    const before =
      points.slice(0, spanStart).join("").split(boundary).at(-1) ?? "";
    const context = (
      before + points.slice(spanStart, spanEnd).join("")
    ).replace(/\s/g, "");
    const tail = latest
      .slice(prefix.length)
      .replace(/\s/g, "")
      .replace(/^[，,。；;！？!?]+/u, "")
      .split(boundary)[0];
    return (
      !negatedAction.test(context) &&
      !negatedAction.test(tail) &&
      !/(?:算了|取消|撤销|先等等)$/u.test(context) &&
      !/^(?:算了|先等等|(?:先别|取消|撤销)(?:了|吧|$))/u.test(tail)
    );
  }
  consumeKnowledge(spanEnd: number) {
    this.consumeSpan("knowledge", spanEnd);
  }
  knowledgeOffset() {
    return this.spanOffset("knowledge");
  }
  knowledgeConsumed(spanStart: number) {
    return this.spanConsumed("knowledge", spanStart);
  }
  hasCommandTail() {
    const offset = this.commandOffset();
    return (
      offset > 0 &&
      !fillerOnly(Array.from(this.transcript()).slice(offset).join(""))
    );
  }
  frame(frame: Frame) {
    if (frame.revision <= this.last) return;
    this.last = frame.revision;
    const previous = this.segments.get(frame.segmentId) ?? "";
    for (const anchor of Object.values(this.anchors))
      this.reviseAnchor(anchor, frame.segmentId, previous, frame.text);
    this.isFinal = frame.isFinal;
    if (frame.isFinal && !frame.text.trim())
      this.segments.delete(frame.segmentId);
    else this.segments.set(frame.segmentId, frame.text);
    const text = this.transcript();
    this.hooks.subtitle(text);

    if (frame.segmentId !== this.segmentId) {
      this.segmentId = frame.segmentId;
      this.provisionalCount = 0;
    }
    if (fillerOnly(frame.text) && fillerOnly(previous)) return;
    const offset = frame.text.startsWith(previous) ? previous.length : 0;
    // “不”续成“不对”也算新改口，继续补充同一句时不重复抢占。
    const compact = frame.text.replace(/\s/g, "");
    const cueOffset = offset ? previous.replace(/\s/g, "").length : 0;
    const cues = [...compact.matchAll(correctionCue)];
    const correction = cues.some(
      (match) => match.index + match[0].length > cueOffset,
    );
    if (
      !frame.isFinal &&
      offset &&
      !correction &&
      fillerOnly(frame.text.slice(offset))
    )
      return;

    if (!this.semanticPreview || frame.isFinal || correction) this.interrupt();
    else this.clearPending();
    const tail = compact.replace(/[，,。！!、…]+$/u, "");
    if (
      (!tail && !frame.isFinal) ||
      /(?:先等等|等一下|不对|别|取消(?:一下)?|改到|改成|改为)$/.test(tail)
    )
      return;
    // E18 B02 的 450 在增量中曾停留于 400，不能用计时器把裸数字当作定稿。
    if (
      !frame.isFinal &&
      (/(?:^|\D)0\d/.test(tail) ||
        /[\d零一二两三四五六七八九十百千](?:元?以)?$/.test(tail) ||
        /(?:改到|改成|改为|最高|最低)[\d零一二两三四五六七八九十百千]+[，,。；]*取消(?!(?:一下)?无线(?:的?要求)?$)/.test(
          tail,
        ))
    )
      return;
    const provisional = this.semanticPreview && !frame.isFinal;
    if (provisional && this.provisionalCount >= 2) return;
    // 防抖和在途续说共用一个位置，只在真正发出时消耗本段额度。
    const run = () => {
      if (this.pending !== run) return;
      if (provisional) this.provisionalCount++;
      void this.refresh(frame.isFinal, cues.length > 0, text);
    };
    this.pending = run;
    if (this.inflight) return;
    if (this.semanticPreview && (frame.isFinal || correction)) run();
    else if (
      frame.isFinal ||
      /(?:以内|以下|以上|元|颗|无线|必须无限|有线|数字区|静音轴|预算不限|取消预算|无线的?要求|TKL|%)$/i.test(
        tail,
      )
    )
      queueMicrotask(run);
    else this.timer = setTimeout(run, this.semanticPreview ? 180 : 160);
  }
  lockedValues(keys: string[]) {
    return Object.fromEntries(
      keys.map((key) => [key, fieldValue(this.active, key)]),
    );
  }
  filtersChanged() {
    return changedFields(this.base, this.active).length > 0;
  }
  // 纯动作只等待已有定稿，不为停录后的指令分流另发语义请求。
  async finalPreview(allowRefresh = true) {
    if (this.settled && this.matches(this.settled)) return this.settled.result;
    if (this.inflight?.isFinal && this.matches(this.inflight))
      return this.inflight.promise;
    if (allowRefresh) return this.refresh(true);
  }
  async refresh(
    isFinal = this.isFinal,
    correction = false,
    text = this.transcript(),
  ) {
    if (this.inflight) this.interrupt();
    else this.clearPending();
    this.settled = undefined;
    const request: PreviewRequest = {
      isFinal,
      text,
      segments: new Map(this.segments),
      consumedEnds: {},
      revision: this.criteriaRevision,
      controller: new AbortController(),
    };
    this.inflight = request;
    const current = () =>
      this.inflight === request && request.revision === this.criteriaRevision;
    let latest: Result | undefined;
    let changed = false;
    const base = { ...this.base, ...this.lockedValues([...this.locked]) };
    const protectedFields = changedFields({}, this.confirmed).filter(
      (key) => !this.locked.has(key),
    );
    const paint = (result: Result) => {
      if (!current()) return;
      latest = result;
      if (result.semanticPending && !correction && protectedFields.length) {
        // 缺字段的旧服务端快照连同候选一起暂缓，不能把旧标签贴到放宽后的列表上。
        const fields = changedFields({}, result.criteria ?? {});
        if (protectedFields.some((key) => !fields.includes(key))) return;
      }
      const sameDraft =
        result.criteria && !changedFields(this.active, result.criteria).length;
      if (
        result.hint &&
        !(result.voiceAction && sameDraft) &&
        (!result.criteria || !changedFields(base, result.criteria).length)
      ) {
        this.hooks.warn(result.hint);
        return;
      }
      if (result.criteria && !result.semanticPending)
        this.confirmed = result.criteria;
      if (result.criteria && !sameDraft) {
        // 一个请求只产生一次撤销记录，各快照更新自己的修订号。
        if (!changed) this.previous.push(this.active);
        changed = true;
        this.active = result.criteria;
        request.revision = ++this.criteriaRevision;
      }
      this.hooks.paint(result, request.isFinal);
    };
    request.promise = (async () => {
      try {
        const result = await this.hooks.preview(
          text,
          base,
          [...this.locked],
          request.controller.signal,
          this.revisions(),
          isFinal,
          this.semanticPreview ? paint : undefined,
          this.semanticPreview ? this.confirmed : undefined,
        );
        if (!current()) return;
        if (result) paint(result);
        if (latest?.semanticPending) return;
        if (isFinal && latest && this.semanticPreview)
          this.settled = { text, revision: request.revision, result: latest };
        return latest;
      } catch {
        if (current()) this.hooks.warn("预览未完成，请重试。");
      } finally {
        if (this.inflight === request) {
          this.inflight = undefined;
          this.pending?.();
        }
      }
    })();
    return request.promise;
  }
  positionSafe() {
    if (this.startView === this.viewActionRevision) return true;
    const text = this.transcript()
      .replace(/\s/g, "")
      .replace(
        /([0-9零一二两三四五六七八九十百千])(?:元|块|颗|键|克|毫米|mm|%)?左右/gi,
        "$1",
      );
    return !/[左右](?:边|侧|款|面|手边|方)?/.test(text);
  }
  rollback() {
    this.interrupt();
    this.anchors = {};
    this.confirmed = this.base;
    this.settled = undefined;
    this.criteriaRevision++;
    return this.base;
  }
}

// 仅接受完整尾句。疑问、引用、否定以及中间假设不触发提交。
export function finishCommand(text: string) {
  const match =
    /(?:说\s*完\s*了|结\s*束\s*(?:语\s*音|了)|就\s*(?:是\s*)?这\s*(?:些|么\s*多)|先\s*这\s*样|(?:好\s*了\s*)?就\s*这\s*样(?:\s*吧)?)[\s，。！!,.]*$/u.exec(
      text,
    );
  if (!match) return;
  const prefix = text
    .slice(0, match.index)
    .replace(/[\s，。！!,.、]+$/u, "")
    .replace(
      /(?:^|[，。！!,.、])\s*(?:我|我已经|我都|已经|好\s*[的了]|嗯|啊)$/u,
      "",
    )
    .trimEnd();
  // 只检查紧邻口令的上下文，保留“预算450，先这样”，拦截“预算先这样”。
  const before =
    prefix
      .replace(/\s/g, "")
      .split(/[，。！!,.、；;]/)
      .at(-1) ?? "";
  if (
    /如果|假如|^要是|比如|口令是/.test(before) ||
    /(?:不|别|不要|不是|没有|还没|没|不能|能否|是否|怎么|为什么|还没说|不想|别再|请勿|禁止|不用|别急着|不需要)$/.test(
      before,
    ) ||
    /(?:预算|(?<![省块])钱|价格|价位|金额|费用|经费)(?:也|只|大概|暂时)?$/.test(
      before,
    )
  )
    return;
  return prefix;
}

export type VoicePhase = "connecting" | "listening" | "finishing";

const WS_OPEN = 1;
const CONNECTING_FRAMES = 40; // pcm.js 每帧 100 ms，保留最近四秒。
type VoiceAuth = object | ((signal: AbortSignal) => Promise<object>);

export class SpeechAdapter {
  traceId?: string;
  phase: VoicePhase = "connecting";
  finishTimeoutMs = 8000;
  private onPhase?: (phase: VoicePhase) => void;
  private fail?: () => void;
  private readonly connection = new AbortController();
  private ready = false;
  private buffer: ArrayBuffer[] = [];
  private worklet?: AudioWorkletNode;
  private timeout?: ReturnType<typeof setTimeout>;
  constructor(onPhase?: (phase: VoicePhase) => void, finishTimeoutMs = 8000) {
    this.onPhase = onPhase;
    this.finishTimeoutMs = finishTimeoutMs;
  }
  get finishing() {
    return this.phase === "finishing";
  }
  commanded = false;
  pendingSegment?: number;
  accept(msg: Frame & { type: string }, scheduler: Skydive, done: () => void) {
    if (this.closed) return;
    if (msg.type === "finished") {
      if (!this.finishing) return;
      if (this.pendingSegment !== undefined)
        scheduler.segments.delete(this.pendingSegment);
      this.closed = true;
      this.release();
      done();
      return;
    }
    if (this.commanded || msg.revision <= scheduler.last) return;
    this.pendingSegment = msg.isFinal ? undefined : msg.segmentId;
    const prefix = msg.isFinal ? finishCommand(msg.text) : undefined;
    if (prefix === undefined) {
      scheduler.frame(msg);
      return;
    }
    this.commanded = true;
    scheduler.last = msg.revision;
    scheduler.segments.delete(msg.segmentId);
    if (prefix) scheduler.segments.set(msg.segmentId, prefix);
    if (
      !/[\p{L}\p{N}]/u.test(
        scheduler.transcript().replace(/[嗯啊呃哦呀吧]/g, ""),
      )
    )
      scheduler.segments.clear();
    scheduler.hooks.subtitle(scheduler.transcript());
    scheduler.prepareFinish();
    this.stop(true);
  }
  socket?: WebSocket;
  stream?: MediaStream;
  ctx?: AudioContext;
  closed = false;
  release() {
    clearTimeout(this.timeout);
    this.connection.abort();
    this.buffer.length = 0;
    if (this.worklet) {
      this.worklet.port.onmessage = null;
      this.worklet.onprocessorerror = null;
    }
    this.worklet = undefined;
    this.stream?.getTracks().forEach((track) => track.stop());
    this.stream = undefined;
    if (this.ctx && this.ctx.state !== "closed") void this.ctx.close();
    this.ctx = undefined;
  }
  stop(finish = false) {
    if (this.closed || (finish && this.finishing)) return;
    if (this.fail && this.phase === "connecting") finish = false;
    if (finish) {
      this.phase = "finishing";
      this.onPhase?.(this.phase);
    } else this.closed = true;
    this.release();
    if (this.socket?.readyState === WS_OPEN) {
      this.send(this.socket, finish ? "finish" : "cancel");
      if (finish && !this.closed && this.fail) {
        this.timeout = setTimeout(this.abort, this.finishTimeoutMs);
      }
    }
    if (!finish) this.socket?.close();
  }
  private abort = () => {
    if (this.closed) return;
    this.closed = true;
    this.release();
    this.socket?.close();
    this.fail?.();
  };
  private send(socket: WebSocket, data: string | ArrayBuffer) {
    try {
      socket.send(data);
    } catch {
      this.abort();
    }
  }
  // ready 和采音图接通的顺序不固定，最后就绪的一方负责补发和启动计时。
  private listenIfReady() {
    if (!this.ready || !this.worklet || this.phase !== "connecting") return;
    if (this.socket?.readyState !== WS_OPEN) return this.abort();
    clearTimeout(this.timeout);
    this.phase = "listening";
    for (const pcm of this.buffer) this.socket.send(pcm);
    this.buffer.length = 0;
    this.onPhase?.(this.phase);
  }
  private async capture(scheduler: Skydive) {
    const stream = await navigator.mediaDevices.getUserMedia({
      audio: {
        echoCancellation: true,
        noiseSuppression: true,
        autoGainControl: true,
      },
    });
    // 权限弹窗无法通过 AbortSignal 取消，迟到的音轨也必须立即释放。
    if (this.connection.signal.aborted) {
      stream.getTracks().forEach((track) => track.stop());
      return;
    }
    this.stream = stream;
    const ctx = (this.ctx = new AudioContext({ sampleRate: 16000 }));
    if (ctx.state === "suspended") await ctx.resume();
    if (this.connection.signal.aborted) return;
    await ctx.audioWorklet.addModule("/pcm.js");
    if (this.connection.signal.aborted) return;
    const worklet = new AudioWorkletNode(ctx, "pcm");
    worklet.onprocessorerror = this.abort;
    worklet.port.onmessage = ({ data }) => {
      if (this.closed || this.finishing) return;
      if (this.phase === "connecting") {
        if (this.buffer.length === CONNECTING_FRAMES) this.buffer.shift();
        this.buffer.push(data.pcm.buffer);
        return;
      }
      const socket = this.socket;
      if (socket?.readyState !== WS_OPEN || socket.bufferedAmount > 128000)
        return this.abort();
      scheduler.hooks.level?.(data.level, data.onset);
      this.send(socket, data.pcm.buffer);
    };
    ctx.createMediaStreamSource(stream).connect(worklet);
    worklet.connect(ctx.destination);
    this.worklet = worklet;
    this.listenIfReady();
  }
  private async connect(auth: VoiceAuth, scheduler: Skydive, done: () => void) {
    const { signal } = this.connection;
    const ticket = typeof auth === "function" ? await auth(signal) : auth;
    if (signal.aborted) return;
    const frame = JSON.stringify(ticket);
    const socket = (this.socket = new WebSocket(
      (location.protocol === "https:" ? "wss://" : "ws://") +
        location.host +
        "/api/v1/voice/stream",
    ));
    socket.onopen = () => {
      if (!signal.aborted) this.send(socket, frame);
    };
    socket.onclose = socket.onerror = this.abort;
    socket.onmessage = (event) => {
      if (this.closed) return;
      try {
        const msg = JSON.parse(event.data);
        if (msg.type === "ready") {
          if (this.ready || this.phase !== "connecting") return;
          this.ready = true;
          this.traceId = msg.voiceTraceId ?? undefined;
          this.listenIfReady();
        } else if (msg.type === "error") this.abort();
        else if (this.phase !== "connecting") {
          this.accept(msg, scheduler, done);
        }
      } catch {
        this.abort();
      }
    };
  }
  async open(
    auth: VoiceAuth,
    scheduler: Skydive,
    done: () => void,
    fail: () => void,
  ) {
    if (this.closed || this.fail) return;
    this.fail = fail;
    this.timeout = setTimeout(this.abort, 25000);
    const canceled = new Promise<void>((resolve) =>
      this.connection.signal.addEventListener("abort", () => resolve(), {
        once: true,
      }),
    );
    try {
      await Promise.race([
        Promise.all([
          this.capture(scheduler),
          this.connect(auth, scheduler, done),
        ]),
        canceled,
      ]);
    } catch {
      this.abort();
    }
  }
}
