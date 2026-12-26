import type { Criteria, Result } from "./features/catalog/types";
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
  ) => Promise<Result | void>;
  paint: (result: Result) => void;
  subtitle: (text: string) => void;
  warn: (text: string) => void;
};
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
export class Skydive {
  criteriaRevision = 0;
  viewActionRevision = 0;
  base: Criteria = {};
  active: Criteria = {};
  locked = new Set<string>();
  segments = new Map<number, string>();
  previous: Criteria[] = [];
  startView = 0;
  last = -1;
  timer?: ReturnType<typeof setTimeout>;
  controller?: AbortController;
  hooks: Hooks;
  generation = 0;
  semanticPreview = false;
  private isFinal = false;
  private inflight?: {
    token: number;
    isFinal: boolean;
    text: string;
    revision: number;
    promise: Promise<Result | undefined>;
  };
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
    this.settled = undefined;
    this.base = criteria;
    this.active = criteria;
    this.startView = this.viewActionRevision;
    this.locked.clear();
    this.segments.clear();
    this.previous = [];
    this.last = -1;
  }
  interrupt() {
    this.generation++;
    clearTimeout(this.timer);
    this.inflight = undefined;
    this.controller?.abort();
    this.hooks.cancel();
  }
  // 停录进入 finishing 时仅中止非最终预览；已在途的同文本最终语义流保持运行以供复用。
  prepareFinish() {
    clearTimeout(this.timer);
    if (
      this.inflight?.isFinal &&
      this.inflight.text === this.transcript() &&
      this.inflight.revision === this.criteriaRevision
    )
      return;
    this.interrupt();
  }
  viewChange() {
    this.viewActionRevision++;
    this.interrupt();
  }
  manual(changes: Criteria) {
    this.interrupt();
    this.previous.push(this.active);
    this.active = { ...this.active, ...changes };
    Object.keys(changes).forEach((key) => this.locked.add(key));
    this.criteriaRevision++;
    return this.active;
  }
  undo() {
    const prev = this.previous.pop();
    if (!prev) return;
    this.interrupt();
    for (const key of changedFields(prev, this.active)) this.locked.add(key);
    this.active = prev;
    this.criteriaRevision++;
    return prev;
  }
  transcript() {
    return Array.from(this.segments.values()).join("，");
  }
  frame(frame: Frame) {
    if (frame.revision <= this.last) return;
    this.last = frame.revision;
    if (this.segments.get(frame.segmentId) === frame.text && !frame.isFinal)
      return;
    this.isFinal = frame.isFinal;
    this.segments.set(frame.segmentId, frame.text);
    this.hooks.subtitle(this.transcript());
    this.interrupt();
    const tail = frame.text.replace(/\s/g, "").replace(/[，,。！!、…]+$/u, "");
    if (
      !tail ||
      /(?:先等等|等一下|不对|别|取消(?:一下)?|改到|改成|改为)$/.test(tail)
    )
      return;
    // E18 B02 的 450 在增量中曾停留于 400，不能用计时器把裸数字当作定稿。
    if (
      !frame.isFinal &&
      (/(?:^|\D)0\d/.test(tail) ||
        /[\d零一二两三四五六七八九十百千](?:元?以)?$/.test(tail) ||
        /(?:改到|改成|改为|最高|最低)[\d零一二两三四五六七八九十百千]+[，,。；]*取消/.test(
          tail,
        ))
    )
      return;
    if (
      frame.isFinal ||
      /(?:以内|以下|以上|元|颗|无线|必须无限|有线|数字区|静音轴|预算不限|取消预算|无线的?要求|TKL|%)$/i.test(
        tail,
      )
    ) {
      const token = this.generation;
      queueMicrotask(() => {
        if (token === this.generation) void this.refresh();
      });
    } else {
      this.timer = setTimeout(() => void this.refresh(), 160);
    }
  }
  lockedValues(keys: string[]) {
    return Object.fromEntries(
      keys.map((key) => [key, fieldValue(this.active, key)]),
    );
  }
  // 停录前的最后一段可能仍在识别，只有相同全文和修订号的定稿可直接提交。
  async finalPreview() {
    if (
      this.settled?.text === this.transcript() &&
      this.settled.revision === this.criteriaRevision
    )
      return this.settled.result;
    if (
      this.inflight?.isFinal &&
      this.inflight.text === this.transcript() &&
      this.inflight.revision === this.criteriaRevision
    ) {
      const done = await this.inflight.promise;
      if (
        this.settled?.text === this.transcript() &&
        this.settled.revision === this.criteriaRevision
      )
        return this.settled.result;
      if (
        done &&
        !done.semanticPending &&
        this.transcript() === this.settled?.text
      )
        return done;
      if (done && !done.semanticPending) return done;
    }
    return this.refresh(true);
  }
  async refresh(isFinal = this.isFinal) {
    this.interrupt();
    const token = this.generation;
    const text = this.transcript();
    let revision = this.criteriaRevision;
    const current = () =>
      token === this.generation && revision === this.criteriaRevision;
    let latest: Result | undefined;
    let changed = false;
    const base = { ...this.base, ...this.lockedValues([...this.locked]) };
    const paint = (result: Result) => {
      if (!current()) return;
      if (
        result.hint &&
        (!result.criteria || !changedFields(base, result.criteria).length)
      ) {
        latest = result;
        this.hooks.warn(result.hint);
        return;
      }
      if (
        result.criteria &&
        changedFields(result.criteria, this.active).length > 0
      ) {
        // 一个请求只产生一次撤销记录，各快照更新自己的修订号。
        if (!changed) this.previous.push(this.active);
        changed = true;
        this.active = result.criteria;
        revision = ++this.criteriaRevision;
      }
      latest = result;
      this.hooks.paint(result);
    };
    this.controller = new AbortController();
    const task = (async () => {
      try {
        const result = await this.hooks.preview(
          text,
          base,
          [...this.locked],
          this.controller!.signal,
          this.revisions(),
          isFinal,
          this.semanticPreview ? paint : undefined,
        );
        if (!current()) return;
        if (result) paint(result);
        if (latest?.semanticPending) return;
        if (isFinal && latest && this.semanticPreview)
          this.settled = { text, revision, result: latest };
        return latest;
      } catch {
        if (current()) this.hooks.warn("预览未完成，请重试。");
      } finally {
        if (this.inflight?.token === token) this.inflight = undefined;
      }
    })();
    this.inflight = { token, isFinal, text, revision, promise: task };
    return task;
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
    this.settled = undefined;
    this.criteriaRevision++;
    return this.base;
  }
}

// 仅接受完整尾句。疑问、引用、否定以及中间假设不触发提交。
export function finishCommand(text: string) {
  const match =
    /(?:说\s*完\s*了|结\s*束\s*语\s*音|就\s*是?\s*这\s*些)[\s，。！!,.]*$/u.exec(
      text,
    );
  if (!match) return;
  const prefix = text.slice(0, match.index).replace(/[\s，。！!,.、]+$/u, "");
  if (
    /(?:不|别|不要|不是|没有|还没|没|不能|能否|是否|如果|比如|口令是|怎么|为什么|还没说|不想|别再|请勿|禁止|不用|别急着|不需要)$/.test(
      prefix,
    )
  )
    return;
  return prefix.replace(
    /(?:^|[，。！!,.、])\s*(?:我|我已经|我都|已经|好的|好了|嗯|啊)$/u,
    "",
  );
}

export type VoicePhase = "connecting" | "listening" | "finishing";

const WS_OPEN = 1;

export class SpeechAdapter {
  traceId?: string;
  phase: VoicePhase = "connecting";
  finishTimeoutMs = 8000;
  private onPhase?: (phase: VoicePhase) => void;
  private onAbort?: () => void;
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
      if (msg.isFinal && !msg.text.trim()) {
        scheduler.last = msg.revision;
        scheduler.segments.delete(msg.segmentId);
        scheduler.interrupt();
        scheduler.hooks.subtitle(scheduler.transcript());
      } else scheduler.frame(msg);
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
    scheduler.interrupt();
    this.stop(true);
  }
  socket?: WebSocket;
  stream?: MediaStream;
  ctx?: AudioContext;
  closed = false;
  release() {
    clearTimeout(this.timeout);
    this.buffer.length = 0;
    if (this.worklet) this.worklet.port.onmessage = null;
    this.worklet = undefined;
    this.stream?.getTracks().forEach((track) => track.stop());
    this.stream = undefined;
    if (this.ctx && this.ctx.state !== "closed") void this.ctx.close();
    this.ctx = undefined;
  }
  stop(finish = false) {
    if (this.closed || (finish && this.finishing)) return;
    if (finish) {
      this.phase = "finishing";
      this.onPhase?.(this.phase);
    } else this.closed = true;
    this.release();
    if (this.socket?.readyState === WS_OPEN) {
      this.socket.send(finish ? "finish" : "cancel");
      if (finish && this.onAbort) {
        this.timeout = setTimeout(() => this.onAbort?.(), this.finishTimeoutMs);
      }
    }
    if (!finish) this.socket?.close();
  }
  async open(
    auth: object,
    scheduler: Skydive,
    done: () => void,
    fail: () => void,
  ) {
    const abort = () => {
      if (this.closed) return;
      this.closed = true;
      this.release();
      this.socket?.close();
      fail();
    };
    this.onAbort = abort;
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      if (this.closed) {
        stream.getTracks().forEach((track) => track.stop());
        return;
      }
      this.stream = stream;
      this.timeout = setTimeout(abort, 25000);
      const ctx = (this.ctx = new AudioContext({ sampleRate: 16000 }));
      if (ctx.state === "suspended") await ctx.resume();
      if (this.closed) return;
      await ctx.audioWorklet.addModule("/pcm.js");
      if (this.closed) return;
      const worklet = (this.worklet = new AudioWorkletNode(ctx, "pcm"));
      worklet.port.onmessage = ({ data }) => {
        if (this.closed || this.finishing) return;
        // pcm.js 每帧 100 ms。只保留最近两秒，握手前绝不向服务端发送。
        if (this.phase === "connecting") {
          if (this.buffer.length === 20) this.buffer.shift();
          this.buffer.push(data.pcm.buffer);
          return;
        }
        if (socket.readyState !== WS_OPEN || socket.bufferedAmount > 128000)
          return abort();
        scheduler.hooks.level?.(data.level, data.onset);
        if (data.onset) scheduler.interrupt();
        socket.send(data.pcm.buffer);
      };
      ctx.createMediaStreamSource(stream).connect(worklet);
      worklet.connect(ctx.destination);
      const socket = (this.socket = new WebSocket(
        (location.protocol === "https:" ? "wss://" : "ws://") +
          location.host +
          "/api/v1/voice/stream",
      ));
      socket.onopen = () => {
        if (!this.closed) socket.send(JSON.stringify(auth));
      };
      socket.onclose = socket.onerror = abort;
      socket.onmessage = (event) => {
        if (this.closed) return;
        try {
          const msg = JSON.parse(event.data);
          if (msg.type === "ready") {
            if (this.phase !== "connecting") return;
            clearTimeout(this.timeout);
            this.traceId = msg.voiceTraceId ?? undefined;
            this.phase = "listening";
            for (const pcm of this.buffer) socket.send(pcm);
            this.buffer.length = 0;
            this.onPhase?.(this.phase);
          } else if (msg.type === "error") abort();
          else if (this.phase !== "connecting") {
            this.accept(msg, scheduler, done);
          }
        } catch {
          abort();
        }
      };
    } catch {
      abort();
    }
  }
}
