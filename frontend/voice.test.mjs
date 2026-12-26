import { test } from "node:test";
import assert from "node:assert/strict";
import { Skydive, SpeechAdapter, finishCommand } from "./src/voice.ts";
import { transcriptMarks } from "./src/features/voice/transcript.ts";
test("预览与提交统一锁定默认值，服务端补齐默认字段不产生额外撤销步骤", async () => {
  const scheduler = new Skydive({
    cancel() {},
    paint() {},
    warn: () => assert.fail(),
    preview: async () => ({
      criteria: {
        minFen: null,
        maxFen: 41000,
        requiredQty: 1,
        colors: [],
        equalPriorityGroups: [],
      },
    }),
  });
  scheduler.begin({});
  scheduler.manual({ maxFen: 41000 });
  assert.deepEqual(
    scheduler.lockedValues([
      "minFen",
      "maxFen",
      "colors",
      "equalPriorityGroups",
      "requiredQty",
    ]),
    {
      minFen: null,
      maxFen: 41000,
      colors: [],
      equalPriorityGroups: [],
      requiredQty: 1,
    },
  );
  await scheduler.refresh();
  assert.deepEqual(scheduler.undo(), {});
  assert.deepEqual([...scheduler.locked], ["maxFen"]);
});
test("口令只在尾句定稿时生效，finished 后单次提交，空录音不发", () => {
  for (const text of [
    "说完了还想改",
    "还没说完了",
    "不要结束语音",
    "就这些吗？",
    "就是这些吗？",
    "口令是说完了",
  ])
    assert.equal(finishCommand(text), undefined);
  for (const [parts, expected] of [
    [["500以内说完了。"], ["500以内"]],
    [["无线", "静音轴，结束语音！"], ["无线，静音轴"]],
    [["PBT", "就这些"], ["PBT"]],
    [["无线，就是这些。"], ["无线"]],
    [["就是这些"], []],
    [["说完了"], []],
    [["我说完了。"], []],
    [["无线，我说完了。"], ["无线"]],
    [["嗯，就这些。"], []],
  ]) {
    const s = new Skydive({ subtitle: () => {}, cancel: () => {} });
    const adapter = new SpeechAdapter(),
      sent = [],
      actions = [];
    adapter.socket = { readyState: 1, send: (t) => actions.push(t) };
    const accept = (msg) =>
      adapter.accept(msg, s, () => {
        if (s.transcript()) sent.push(s.transcript());
      });
    parts.forEach((text, i) => {
      accept({
        text,
        segmentId: i,
        revision: i * 2,
        isFinal: false,
        type: "partial",
      });
      assert.deepEqual(actions, []);
      accept({
        text,
        segmentId: i,
        revision: i * 2 + 1,
        isFinal: true,
        type: "final",
      });
    });
    assert.deepEqual(actions, ["finish"]);
    assert.deepEqual(sent, []);
    accept({ type: "finished" });
    accept({ type: "finished" });
    assert.deepEqual(sent, expected);
  }
});
test("手动停录后不发送未定稿片段，取消后忽略迟到的 finished", () => {
  for (const cancel of [true, false]) {
    const s = new Skydive({ subtitle: () => {}, cancel: () => {} });
    const adapter = new SpeechAdapter(),
      done = [];
    adapter.socket = { readyState: 1, send: () => {}, close: () => {} };
    const accept = (msg) =>
      adapter.accept(msg, s, () => done.push(s.transcript()));
    accept({
      type: "partial",
      segmentId: 0,
      revision: 1,
      isFinal: false,
      text: "无线，说完了",
    });
    assert.equal(adapter.finishing, false);
    adapter.stop(true);
    if (cancel) adapter.stop();
    accept({ type: "finished" });
    assert.deepEqual(done, cancel ? [] : [""]);
    s.interrupt();
  }
});
test("V04 同轮连续改口、旧成功与旧错误、手动锁定、换位保护", async () => {
  const pending = [],
    seen = [];
  let cancels = 0;
  const s = new Skydive({
    preview: (text, c, locked, signal) =>
      new Promise((resolve, reject) =>
        pending.push({ resolve, reject, signal, locked, c }),
      ),
    paint: (r) => seen.push(r.criteria),
    cancel: () => cancels++,
    warn: () => assert.fail(),
    subtitle: () => {},
  });
  s.begin({});
  const send = (text, revision) => {
    s.frame({ revision, segmentId: revision, text, isFinal: true });
    return s.refresh();
  };
  const a = send("500以内", 1),
    b = send("必须无线", 2);
  pending[1].resolve({ criteria: { maxFen: 50000, wireless: "must" } });
  await b;
  assert.equal(s.viewActionRevision, 0);
  const c = send("不对，改到450，取消无线要求", 3);
  pending[2].resolve({ criteria: { maxFen: 45000 } });
  await c;
  pending[0].resolve({ criteria: { maxFen: 50000 } });
  await a;
  assert.deepEqual(seen, [
    { maxFen: 50000, wireless: "must" },
    { maxFen: 45000 },
  ]);
  assert.equal(s.criteriaRevision, 2);
  const d = send("选左边", 4);
  s.viewChange();
  assert.equal(s.positionSafe(), false);
  pending[3].reject();
  await d;
  s.manual({ maxFen: 41000 });
  const e = send("450以内", 5);
  assert.deepEqual(pending[4].locked, ["maxFen"]);
  assert.equal(pending[4].c.maxFen, 41000);
  assert.ok(cancels > 4);
  assert.deepEqual(s.rollback(), {});
  assert.ok(pending[4].signal.aborted);
  pending[4].resolve({});
  await e;
});

function previewProbe() {
  const calls = [];
  const scheduler = new Skydive({
    cancel() {},
    warn: () => assert.fail(),
    subtitle() {},
    preview: async (text) => {
      calls.push(text);
      return { criteria: {} };
    },
    paint() {},
  });
  scheduler.begin({});
  let revision = 0;
  const emit = (text, isFinal = false) =>
    scheduler.frame({ revision: ++revision, segmentId: 0, text, isFinal });
  return { scheduler, calls, emit };
}

test("完整条件在下一次计时器前发起预览，打断使旧帧失效", async () => {
  const { scheduler, calls, emit } = previewProbe();
  for (const text of [
    "500 元以内",
    "500元以内必须无线",
    "最高改到450元",
    "最高改到450元，取消一下无线的要求",
  ]) {
    emit(text);
    await Promise.resolve();
    assert.equal(calls.at(-1), text);
  }
  emit("预算不限");
  scheduler.interrupt();
  await Promise.resolve();
  assert.equal(calls.length, 4);
});

test("E18 B02 数字和改口残句只出字幕，定稿立即预览", async () => {
  const { scheduler, calls, emit } = previewProbe();
  const start = "500元以内必须无线，不对，最高改到";
  for (const part of [
    "4",
    "40",
    "400",
    "400，取消",
    "400，取消无限要求",
    "四百五，取消一下",
  ]) {
    emit(start + part);
    assert.equal(scheduler.transcript(), start + part);
    await new Promise((resolve) => setTimeout(resolve, 175));
  }
  assert.deepEqual(calls, []);
  emit(start + "450，取消无线要求。", true);
  await Promise.resolve();
  assert.deepEqual(calls, [start + "450，取消无线要求。"]);
  scheduler.interrupt();
});

test("句中犹豫不阻断后续完整条件，单独犹豫不发请求", async () => {
  const { scheduler, calls, emit } = previewProbe();
  emit("五百……先等等。", true);
  await new Promise((resolve) => setTimeout(resolve, 10));
  assert.deepEqual(calls, []);
  emit("400～600，等一下最低不动，最高的改成500", true);
  await Promise.resolve();
  assert.equal(calls.length, 1);
  scheduler.interrupt();
});

test("云端临时转写的前导零不能清空候选，真实零预算定稿生效", async () => {
  const { scheduler, calls, emit } = previewProbe();
  emit("我问00元以内");
  await new Promise((resolve) => setTimeout(resolve, 180));
  assert.deepEqual(calls, []);
  emit("0元以内", true);
  await Promise.resolve();
  assert.deepEqual(calls, ["0元以内"]);
  scheduler.interrupt();
});

async function capture(t) {
  const sent = [],
    phases = [];
  let port,
    stopped = 0,
    closed = 0,
    failed = 0;
  const stream = { getTracks: () => [{ stop: () => stopped++ }] };
  const socket = {
    readyState: 0,
    bufferedAmount: 0,
    send: (data) =>
      sent.push(typeof data === "string" ? data : new Int16Array(data)[0]),
    close() {
      this.readyState = 3;
    },
  };
  const globals = {
    navigator: { mediaDevices: { getUserMedia: async () => stream } },
    location: { host: "localhost", protocol: "http:" },
    WebSocket: class {
      constructor() {
        return socket;
      }
    },
    AudioContext: class {
      audioWorklet = { addModule: async () => {} };
      createMediaStreamSource() {
        return { connect() {} };
      }
      close() {
        closed++;
        this.state = "closed";
      }
    },
    AudioWorkletNode: class {
      port = (port = {});
      connect() {}
    },
  };
  for (const [name, value] of Object.entries(globals)) {
    const original = Object.getOwnPropertyDescriptor(globalThis, name);
    Object.defineProperty(globalThis, name, { configurable: true, value });
    t.after(() => {
      if (original) Object.defineProperty(globalThis, name, original);
      else delete globalThis[name];
    });
  }
  const adapter = new SpeechAdapter((phase) => phases.push(phase));
  t.after(() => adapter.stop());
  await adapter.open(
    {},
    new Skydive({ cancel() {} }),
    () => {},
    () => failed++,
  );
  assert.ok(port?.onmessage, "ready 之前已开始采音");
  return {
    adapter,
    sent,
    phases,
    socket,
    frame: (n) =>
      port.onmessage?.({ data: { pcm: new Int16Array(1600).fill(n) } }),
    connect() {
      socket.readyState = 1;
      socket.onopen();
    },
    emit: (type) => socket.onmessage({ data: JSON.stringify({ type }) }),
    released: () => [stopped, closed, failed],
  };
}

test("ready 前不发 PCM，按序补发后切到实时帧，停录结束采音", async (t) => {
  const c = await capture(t);
  assert.equal(c.adapter.phase, "connecting");
  c.frame(1);
  c.connect();
  c.frame(2);
  assert.deepEqual(c.sent, ["{}"]);
  c.emit("ready");
  c.frame(3);
  c.emit("ready");
  c.adapter.stop(true);
  c.frame(4);
  c.emit("finished");
  assert.deepEqual(c.phases, ["listening", "finishing"]);
  assert.deepEqual(c.sent, ["{}", 1, 2, 3, "finish"]);
  assert.deepEqual(c.released(), [1, 1, 0]);
});

test("建连缓冲只保留最近 20 帧 PCM", async (t) => {
  const c = await capture(t);
  c.connect();
  for (let i = 0; i < 25; i++) c.frame(i);
  c.emit("ready");
  assert.deepEqual(
    c.sent.slice(1),
    Array.from({ length: 20 }, (_, i) => i + 5),
  );
});

for (const reason of ["取消", "断连", "错误", "超时"]) {
  test(`ready 前${reason}立即释放音轨，迟到的 ready 不补发`, async (t) => {
    t.mock.timers.enable({ apis: ["setTimeout"] });
    const c = await capture(t);
    c.connect();
    c.frame(1);
    if (reason === "取消") c.adapter.stop();
    if (reason === "断连") c.socket.onclose();
    if (reason === "错误") c.socket.onerror();
    if (reason === "超时") t.mock.timers.tick(30000);
    assert.deepEqual(c.released(), [1, 1, reason === "取消" ? 0 : 1]);
    c.emit("ready");
    c.frame(2);
    assert.deepEqual(c.phases, []);
    assert.deepEqual(c.sent.filter(Number.isInteger), []);
  });
}

test("定稿高亮覆盖预算单端和区间、配列、颗数、并列偏好与改口", () => {
  const words = (text, draft, locked = []) =>
    transcriptMarks(text, draft, locked).map((m) => m.word);
  const range = { minFen: 45000, maxFen: 55000 };
  for (const join of ["到", "~", "～", "-"]) {
    const text = "450" + join + "550";
    assert.deepEqual(words(text, range), [text]);
    assert.deepEqual(words(text, range, ["minFen"]), []);
    assert.deepEqual(words(text, range, ["maxFen"]), []);
  }
  for (const text of ["下限450", "450元以上", "450起", "最低改到四百五"])
    assert.deepEqual(words(text, range), [text]);
  for (const text of ["上限550", "不超过550", "550 以内", "改到550"])
    assert.deepEqual(words(text, range), [text]);
  for (const layout of ["60%", "65%", "75%", "98%", "100%", "TKL"])
    assert.deepEqual(words(layout, { layout }), [layout]);
  assert.deepEqual(words("87颗，每包35颗", { requiredQty: 87 }), ["87颗"]);
  assert.deepEqual(words("只要有线", { wireless: "wired_only" }), ["只要有线"]);
  assert.deepEqual(words("500以内，最高改到450", { maxFen: 45000 }), [
    "最高改到450",
  ]);
  for (const p of ["便宜", "省钱", "低价"]) {
    assert.deepEqual(words(p, { preference: "price" }), [p]);
    assert.deepEqual(
      words("静音轴，静音优先，" + p, {
        quiet: true,
        equalPriorityGroups: [["quiet", "price"]],
      }),
      ["静音轴", "静音优先", p],
    );
  }
});

test("否定、锁定和未生效的条件不高亮", () => {
  const active = {
    maxFen: 50000,
    quiet: true,
    layout: "75%",
    wireless: "must",
    numpad: true,
    preference: "quiet",
  };
  for (const text of [
    "取消一下无线要求",
    "不要无线",
    "不需要静音轴",
    "去掉独立数字区",
    "不要 75%",
    "取消预算500以内",
    "不想要安静",
    "预算无线",
    "65%",
  ]) {
    assert.deepEqual(transcriptMarks(text, active, []), [], text);
  }
  assert.deepEqual(
    transcriptMarks(
      "500以内，静音轴，必须无线，安静，75%，独立数字区",
      active,
      Object.keys(active),
    ),
    [],
  );
  assert.deepEqual(transcriptMarks("87颗，低价，TKL", {}, []), []);
});

test("跨句改口只标已生效的金额和颗数，歧义不覆盖原区间", () => {
  const words = (text, draft) =>
    transcriptMarks(text, draft, []).map((m) => m.word);
  const phrase = "450到550，改到500";
  assert.deepEqual(words(phrase, { minFen: 45000, maxFen: 55000 }), [
    "450到550",
  ]);
  assert.deepEqual(
    words(phrase + "，最高的改成500", { minFen: 45000, maxFen: 50000 }),
    ["最高的改成500"],
  );
  assert.deepEqual(
    words("最低的改到400，500以内", { minFen: 40000, maxFen: 45000 }),
    ["最低的改到400"],
  );
  assert.deepEqual(words("87颗", { requiredQty: 100 }), []);
});
