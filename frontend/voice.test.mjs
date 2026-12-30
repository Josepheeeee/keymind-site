import { test } from "node:test";
import assert from "node:assert/strict";
import { Skydive, SpeechAdapter, finishCommand } from "./src/voice.ts";
import { relaxationChanges } from "./src/features/catalog/relaxation.ts";
import { transcriptMarks } from "./src/features/voice/transcript.ts";
import { isFilter, resolveCommand } from "./src/app/commands.ts";
import * as api from "./src/services/api.ts";

test("SSE 在 UTF-8 和换行中间切块仍逐帧绘制，每帧核对请求版本", async (t) => {
  const envelope = {
    requestId: "a",
    criteriaRevision: 7,
    viewActionRevision: 2,
  };
  const signal = new AbortController().signal;
  let stream;
  const response = new Response(
    new ReadableStream({
      start(c) {
        stream = c;
      },
    }),
  );
  t.mock.method(globalThis, "fetch", async (path, options) => {
    assert.equal(path, "/api/v1/catalog/preview/stream");
    assert.deepEqual(JSON.parse(options.body), { ...envelope, isFinal: true });
    assert.equal(options.signal, signal);
    return response;
  });
  const seen = [];
  const pending = api.postStream(
    "catalog/preview/stream",
    { isFinal: true },
    envelope,
    signal,
    (r) => seen.push(r.hint),
  );
  const frame = (hint, meta = envelope) =>
    "event: snapshot\r\ndata: " +
    JSON.stringify({ ...meta, hint }) +
    "\r\n\r\n";
  const encode = (text) => new TextEncoder().encode(text);
  for (const byte of encode(": heartbeat\n\n" + frame("🎧办公室")))
    stream.enqueue(Uint8Array.of(byte));
  await new Promise((resolve) => setImmediate(resolve));
  assert.deepEqual(seen, ["🎧办公室"]);
  stream.enqueue(
    encode(frame("定稿") + "event: done\ndata: {}\n\n" + frame("迟到")),
  );
  await pending;
  assert.deepEqual(seen, ["🎧办公室", "定稿"]);
  for (const stale of [
    { requestId: "b" },
    { criteriaRevision: 6 },
    { viewActionRevision: 1 },
  ]) {
    globalThis.fetch.mock.mockImplementation(
      async () => new Response(frame("旧请求", { ...envelope, ...stale })),
    );
    await assert.rejects(
      api.postStream("catalog/preview/stream", {}, envelope, signal, () =>
        assert.fail(),
      ),
      /版本/,
    );
  }
});

function streamingProbe() {
  const calls = [],
    seen = [];
  const scheduler = new Skydive({
    cancel() {},
    subtitle() {},
    warn: () => assert.fail(),
    paint: (r) => seen.push(r),
    preview: (text, criteria, locked, signal, rev, isFinal, emit, confirmed) =>
      new Promise((resolve) =>
        calls.push({
          text,
          criteria,
          locked,
          signal,
          rev,
          isFinal,
          emit,
          confirmed,
          resolve,
        }),
      ),
  });
  scheduler.begin({}, true);
  let revision = 0;
  const frame = (text, isFinal = false, segmentId = 1) =>
    scheduler.frame({ segmentId, revision: ++revision, text, isFinal });
  return { scheduler, calls, seen, frame };
}

test("语音定稿放宽后锁定变更并丢弃上一修订的迟到快照", async () => {
  const { scheduler, calls, seen, frame } = streamingProbe();
  frame("五百以内，要静音", true);
  const first = calls[0];
  const option = {
    dimension: "quiet",
    label: "不限静音",
    matchCount: 1,
    deltaSummary: "保留预算",
    relaxedCriteria: { maxFen: 50000 },
  };
  const empty = {
    total: 0,
    criteria: { quiet: true, maxFen: 50000 },
    relaxationOptions: [option],
  };
  first.emit(empty);
  const revision = scheduler.criteriaRevision;
  scheduler.manual(relaxationChanges(option, empty.criteria, scheduler.active));
  const refreshed = scheduler.refresh();
  const next = calls[1];
  assert.equal(first.signal.aborted, true);
  assert.equal(next.isFinal, true);
  assert.equal(next.rev.criteriaRevision, revision + 1);
  assert.deepEqual(next.locked, ["quiet"]);
  assert.deepEqual(next.confirmed, { quiet: null, maxFen: 50000 });
  const match = { total: 1, criteria: next.confirmed };
  next.emit(match);
  first.emit(empty);
  first.resolve(empty);
  next.resolve();
  await refreshed;
  assert.deepEqual(seen, [empty, match]);
  assert.equal(await scheduler.finalPreview(), match);
});

const flush = () => new Promise((resolve) => setImmediate(resolve));

test("指令水位按码点和分段累计，续筛不重放，重复说同一句可再次消费", () => {
  const { scheduler } = streamingProbe();
  const play = "听一下第一个键盘的声音";
  const prefix = "🎧，" + play;
  scheduler.segments.set(0, prefix);
  assert.equal(scheduler.commandOffset(), 0);
  const end = Array.from(prefix).length;
  scheduler.consumeCommand(end);
  scheduler.segments.set(2, "要白色的");
  assert.equal(scheduler.commandOffset(), end);
  scheduler.segments.set(3, play + "，500以内");
  const start = Array.from(prefix + "，要白色的，").length;
  assert.ok(start >= scheduler.commandOffset());
  scheduler.consumeCommand(start + play.length);
  scheduler.consumeCommand(end);
  assert.equal(scheduler.commandOffset(), start + play.length);
  scheduler.segments.set(2, "白色");
  assert.equal(scheduler.commandOffset(), start + play.length - 2);
});

test("转写改短时水位夹到段末，改长后仍挡住旧指令并放行下一段", () => {
  const { scheduler } = streamingProbe();
  const play = "听一下第一个键盘的声音";
  scheduler.segments.set(0, "请帮" + play);
  scheduler.consumeCommand(2 + play.length);
  scheduler.segments.set(0, play);
  scheduler.segments.set(1, "第一个和第二个对比一下");
  assert.equal(scheduler.commandOffset(), play.length);
  const longer = "请帮我" + play;
  scheduler.segments.set(0, longer);
  assert.ok(scheduler.commandOffset() > longer.indexOf(play));
  assert.ok(scheduler.commandOffset() <= longer.length);
  scheduler.consumeCommand(scheduler.transcript().length);
  assert.equal(scheduler.commandOffset(), scheduler.transcript().length);
});

test("原段末尾直接续说时，水位不越过新指令起点", () => {
  const { scheduler } = streamingProbe();
  const first = "听一下左边";
  scheduler.segments.set(0, first);
  scheduler.consumeCommand(first.length);
  scheduler.segments.set(0, first + "听一下右边");
  assert.equal(scheduler.commandOffset(), first.length);
});

test("同段先改短再续说，已消费边界停在修订后的原句末尾", () => {
  const { scheduler, frame } = streamingProbe();
  const first = "听一下左边";
  const second = "听一下右边";
  frame("请帮我" + first);
  scheduler.consumeCommand(3 + first.length);
  frame(first);
  assert.equal(scheduler.commandOffset(), first.length);
  frame(first + second);
  assert.equal(scheduler.commandOffset(), first.length);
  scheduler.consumeCommand(first.length + second.length);
  assert.equal(scheduler.commandOffset(), first.length + second.length);
  scheduler.rollback();
});

test("在途预览按发出时的分段定位，转写已缩短也能消费，取消或新开麦清零", async () => {
  const { scheduler, calls, frame } = streamingProbe();
  const play = "听一下左边";
  frame("请先帮我试试" + play, true);
  scheduler.hooks.paint = ({ voiceAction }) =>
    scheduler.consumeCommand(voiceAction.spanEnd);
  frame(play);
  calls[0].emit({ voiceAction: { spanEnd: calls[0].text.length } });
  assert.equal(scheduler.commandOffset(), play.length);
  assert.equal(scheduler.commandConsumed(calls[0].text.indexOf(play)), true);
  scheduler.rollback();
  calls[0].resolve();
  await flush();
  assert.equal(scheduler.commandOffset(), 0);
  scheduler.consumeCommand(play.length);
  assert.equal(scheduler.commandOffset(), play.length);
  scheduler.begin({}, true);
  scheduler.segments.set(1, play);
  assert.equal(scheduler.commandOffset(), 0);
});

test("词卡水位按分段码点计数，续筛不回放，后续问题和试听各自消费", () => {
  const { scheduler } = streamingProbe();
  const question = "什么是98配列";
  scheduler.segments.set(0, "🎧帮我看看");
  scheduler.segments.set(2, question);
  assert.equal(scheduler.knowledgeOffset(), 0);
  const end = Array.from(scheduler.transcript()).length;
  scheduler.consumeKnowledge(end);
  scheduler.segments.set(3, "我想要少于100块的");
  assert.equal(scheduler.knowledgeOffset(), end);
  assert.ok(scheduler.knowledgeConsumed(end - question.length));
  assert.equal(scheduler.knowledgeConsumed(end), false);
  assert.equal(scheduler.commandOffset(), 0);
  scheduler.segments.set(0, "🎧");
  assert.equal(scheduler.knowledgeOffset(), 2 + question.length);
  const start = Array.from(scheduler.transcript()).length + 1;
  scheduler.segments.set(4, "PBT呢，听一下左边");
  scheduler.consumeCommand(Array.from(scheduler.transcript()).length);
  assert.equal(scheduler.knowledgeConsumed(start), false);
  scheduler.consumeKnowledge(start + 4);
  scheduler.consumeKnowledge(2);
  assert.equal(scheduler.knowledgeOffset(), start + 4);
  assert.ok(scheduler.commandOffset() > scheduler.knowledgeOffset());
  scheduler.begin({}, true);
  assert.equal(scheduler.knowledgeOffset(), 0);
  assert.equal(scheduler.knowledgeConsumed(0), false);
});

test("词卡水位随同段改短，续说不吞新问题，在途帧仍按请求原文去重", async () => {
  const { scheduler, calls, frame } = streamingProbe();
  const question = "98配列呢";
  frame("请先介绍一下" + question, true);
  scheduler.hooks.paint = ({ knowledgeCard }) =>
    scheduler.consumeKnowledge(knowledgeCard.spanEnd);
  frame(question);
  calls[0].emit({ knowledgeCard: { spanEnd: calls[0].text.length } });
  assert.equal(scheduler.knowledgeOffset(), question.length);
  assert.ok(scheduler.knowledgeConsumed(calls[0].text.indexOf(question)));
  assert.equal(scheduler.commandConsumed(0), false);
  calls[0].resolve();
  await flush();
  frame(question + "PBT呢", true);
  assert.equal(scheduler.knowledgeOffset(), question.length);
  assert.equal(scheduler.knowledgeConsumed(question.length), false);
  const latest = calls.at(-1);
  latest.emit({ knowledgeCard: { spanEnd: latest.text.length } });
  assert.equal(scheduler.knowledgeOffset(), question.length + 4);
  scheduler.segments.set(1, "98");
  assert.equal(scheduler.knowledgeOffset(), 2);
  scheduler.rollback();
  latest.resolve();
  assert.equal(scheduler.knowledgeOffset(), 0);
});

test("同帧修订问句尾词并续问时，词卡水位只覆盖前一个问题", () => {
  const { scheduler, frame } = streamingProbe();
  const question = "🎧98配列呢";
  const revised = "🎧98配列";
  frame(question);
  scheduler.consumeKnowledge(Array.from(question).length);
  frame(revised + "，什么是PBT");
  assert.equal(scheduler.knowledgeOffset(), Array.from(revised).length);
  assert.ok(scheduler.knowledgeConsumed(1));
  assert.equal(
    scheduler.knowledgeConsumed(Array.from(revised + "，").length),
    false,
  );
  scheduler.rollback();
});

test("实时试听、对比和澄清逐帧绘制，补齐默认值也不修改条件或占用撤销", async () => {
  const { scheduler, calls, seen, frame } = streamingProbe();
  const criteria = { maxFen: 50000 };
  frame("500以内", true);
  calls[0].emit({ criteria, semanticPending: false });
  calls[0].resolve();
  await flush();
  const revision = scheduler.criteriaRevision;
  const actions = [
    [
      "听第一个",
      { kind: "play", versionId: "K01", name: "甲", actionKey: "play:K01:6" },
    ],
    [
      "对比第一和第二",
      {
        kind: "compare",
        actionKey: "compare:K01:K03:12",
        result: {
          criteria,
          items: [{ versionId: "K01" }, { versionId: "K03" }],
        },
      },
    ],
    [
      "听第99款",
      {
        kind: "clarify",
        actionKey: "clarify:21",
        text: "请说页面序号或商品编号。",
      },
    ],
  ];
  for (const [index, [text, voiceAction]] of actions.entries()) {
    frame(text, true, index + 2);
    const call = calls.at(-1);
    for (const semanticPending of [true, false]) {
      const result = {
        criteria: { ...criteria, colors: [], minFen: null, requiredQty: 1 },
        semanticPending,
        voiceAction,
      };
      call.emit(result);
      assert.equal(seen.at(-1), result);
      assert.equal(scheduler.criteriaRevision, revision);
      assert.deepEqual(scheduler.previous, [{}]);
      assert.deepEqual(scheduler.active, criteria);
    }
    call.resolve();
    await flush();
  }
  assert.deepEqual(scheduler.undo(), {});
});

test("未改筛选的动作仍可和预算追问同帧送达，纯动作停录只复用同轮定稿", async () => {
  const { scheduler, calls, seen, frame } = streamingProbe();
  const criteria = { layout: "75%" };
  scheduler.begin(criteria, true);
  frame("500左右，听一下第一个键盘的声音", true);
  scheduler.prepareFinish();
  const pending = scheduler.finalPreview(false);
  const result = {
    criteria: { ...criteria, minFen: null, requiredQty: 1 },
    semanticPending: false,
    hint: "请说明明确的预算区间。",
    voiceAction: {
      kind: "play",
      versionId: "K01",
      name: "甲",
      actionKey: "play:K01:6",
    },
  };
  calls[0].emit(result);
  calls[0].resolve();
  assert.equal(await pending, result);
  assert.deepEqual(seen, [result]);
  assert.equal(scheduler.criteriaRevision, 0);
  assert.deepEqual(scheduler.previous, []);
  assert.equal(scheduler.filtersChanged(), false);
  assert.equal(await scheduler.finalPreview(false), result);
  scheduler.segments.set(2, "嗯");
  const unmatched = scheduler.finalPreview(false);
  assert.equal(calls.length, 1);
  assert.equal(await unmatched, undefined);
  scheduler.manual({ layout: null });
  assert.equal(scheduler.filtersChanged(), true);
});

test("实时知识卡逐帧绘制，追问与完成帧不改筛选修订号或占用撤销一步", async () => {
  const { scheduler, calls, seen, frame } = streamingProbe();
  const criteria = { layout: "75%" };
  frame("75配列", true);
  calls[0].emit({ criteria, semanticPending: false });
  calls[0].resolve();
  await flush();
  const revision = scheduler.criteriaRevision;
  assert.deepEqual(scheduler.previous, [{}]);

  const card = {
    query: "98配列",
    status: "ok",
    simulated: true,
    items: [
      {
        title: "98 配列",
        summary: "保留数字区的紧凑布局。",
        category: "键盘",
        sourceId: "layout",
        passageId: "98",
      },
    ],
  };
  frame("98配列呢。我没看懂这个意思啊", true, 2);
  const call = calls[1];
  call.emit({ criteria: { ...criteria }, semanticPending: true });
  for (const semanticPending of [true, false]) {
    call.emit({
      criteria: { ...criteria },
      semanticPending,
      knowledgeCard: card,
    });
    assert.deepEqual(seen.at(-1).knowledgeCard, card);
    assert.equal(seen.at(-1).semanticPending, semanticPending);
    assert.deepEqual(scheduler.active, criteria);
    assert.equal(scheduler.criteriaRevision, revision);
    assert.deepEqual(scheduler.previous, [{}]);
  }
  call.resolve();
  await flush();
  assert.deepEqual(scheduler.undo(), {});
});

test("33d55a3f 脱敏回放：停顿只更新字幕，语义逐项补齐时不回跳、不重复入栈", async () => {
  const { scheduler, calls, seen, frame } = streamingProbe();
  const captions = [];
  scheduler.hooks.subtitle = (text) => captions.push(text);
  const budget = { maxFen: 50000 };
  const rules = { ...budget, layout: "75%" };
  const white = { ...rules, colors: ["白色"] };
  const compact = { ...white, numpad: false };
  const quiet = { ...compact, quiet: true };
  // 每组的停顿都发生在该句的规则帧与语义完成帧之间。
  const trace = [
    ["500块钱以内的键盘", budget, "然后我需要。"],
    ["75配列", rules],
    ["大概是白色的", white, "然后我是。"],
    ["不需要有小键盘", compact, "然后。", "就是需要的是。"],
    ["静音的", quiet, "嗯。", "Oh.", "然后。"],
  ];
  const spoken = [];
  const send = async (text) => {
    spoken.push(text);
    frame(text, true, spoken.length);
    await flush();
    assert.equal(captions.at(-1), spoken.join("，"));
  };
  let confirmed = {};
  for (const [text, target, ...fillers] of trace) {
    const before = seen.length;
    const revision = scheduler.criteriaRevision;
    const count = calls.length;
    await send(text);
    assert.equal(calls.length, count + 1);
    const call = calls.at(-1);
    assert.equal(call.text, spoken.join("，"));
    // 故意模拟旧服务端，规则帧和中途快照还没带上先前确认的语义字段。
    const first = target.colors
      ? { ...rules, colors: [], numpad: null, quiet: null }
      : target;
    call.emit({ criteria: first, semanticPending: true });
    for (const filler of fillers) {
      await send(filler);
      assert.equal(call.signal.aborted, false, filler);
      assert.equal(calls.length, count + 1);
    }
    for (const criteria of [white, compact, quiet]) {
      if (!target.colors) break;
      await flush();
      call.emit({ criteria, semanticPending: true });
      if (criteria === target) break;
    }
    call.emit({ criteria: target, semanticPending: false });
    call.resolve();
    await flush();
    assert.deepEqual(call.confirmed, confirmed);
    for (const { criteria } of seen.slice(before)) {
      for (const key of Object.keys(confirmed))
        assert.deepEqual(criteria[key], confirmed[key], key);
    }
    assert.deepEqual(scheduler.active, target);
    assert.equal(scheduler.criteriaRevision, revision + 1);
    confirmed = target;
  }
  assert.equal(calls.length, 5);
  // 旧服务端下次重算相同条件时，首帧和中间帧也不能清空三项语义字段。
  const again = scheduler.refresh(true);
  const before = seen.length;
  const repeated = calls.at(-1);
  assert.deepEqual(repeated.confirmed, quiet);
  for (const criteria of [rules, white, compact])
    repeated.emit({ criteria, semanticPending: true });
  repeated.emit({ criteria: quiet, semanticPending: false });
  repeated.resolve();
  await again;
  for (const { criteria } of seen.slice(before))
    assert.deepEqual(criteria, quiet);
  assert.equal(scheduler.criteriaRevision, 5);
  assert.deepEqual(scheduler.previous, [{}, budget, rules, white, compact]);
  assert.deepEqual(scheduler.undo(), compact);
});

test("d34b4b8e 脱敏回放：改口立即打断，撤销无线和预算不会被旧确认值覆盖", async () => {
  const { scheduler, calls, seen, frame } = streamingProbe();
  const first = { maxFen: 50000, wireless: "must" };
  const changed = { maxFen: 45000 };
  const send = async (segmentId, text, isFinal) => {
    const count = calls.length;
    frame(text, isFinal, segmentId);
    await flush();
    assert.equal(calls.length, count + 1, text);
    return calls.at(-1);
  };
  const original = "500元以内必须无线";
  const initial = await send(1, original, false);
  initial.emit({ criteria: first, semanticPending: false });
  initial.resolve();
  await flush();
  const stale = await send(1, original, true);
  const correction = await send(
    2,
    "不对，最高改到450，取消一下无线的要求",
    false,
  );
  assert.ok(stale.signal.aborted);
  assert.deepEqual(correction.confirmed, first);
  correction.emit({ criteria: changed, semanticPending: true });
  assert.deepEqual(scheduler.active, changed);
  correction.emit({ criteria: changed, semanticPending: false });
  correction.resolve();
  stale.emit({ criteria: first, semanticPending: false });
  stale.resolve();
  await flush();
  const unlimited = await send(3, "预算不限", true);
  assert.deepEqual(unlimited.confirmed, changed);
  unlimited.emit({ criteria: {}, semanticPending: false });
  unlimited.resolve();
  await flush();
  assert.deepEqual(scheduler.active, {});
  assert.ok(seen.slice(1).every((r) => !r.criteria.wireless));
  assert.equal(scheduler.criteriaRevision, 3);
});

test("去掉、不用、不想立即打断并绘制清除帧，办公室别吵只续说", async () => {
  const confirmed = { maxFen: 50000, wireless: "must", quiet: true };
  for (const [text, field] of [
    ["去掉无线", "wireless"],
    ["不用静音轴", "quiet"],
    ["不想限制连接方式", "wireless"],
  ]) {
    const { scheduler, calls, seen, frame } = streamingProbe();
    frame("500元以内，必须无线，静音轴", true);
    calls[0].emit({ criteria: confirmed, semanticPending: false });
    calls[0].resolve();
    await flush();

    const pending = scheduler.refresh();
    const stale = calls[1];
    frame("办公室别吵", false, 2);
    assert.equal(stale.signal.aborted, false);
    assert.equal(calls.length, 2);

    frame(text, false, 2);
    assert.ok(stale.signal.aborted, text);
    assert.equal(calls.length, 3);
    const criteria = { ...confirmed, [field]: null };
    calls[2].emit({ criteria, semanticPending: true });
    assert.deepEqual(scheduler.active, criteria);
    assert.deepEqual(seen.at(-1), { criteria, semanticPending: true });
    stale.resolve();
    calls[2].resolve();
    await pending;
  }
});

test("否定试听或对比立即打断，普通描述里的“别”不抢占", () => {
  for (const prefix of ["别", "请先别再", "不", "暂时不想", "请勿", "停止"]) {
    for (const command of ["听第二个", "播放第二个", "对比前两个"]) {
      const { calls, frame } = streamingProbe();
      frame(command, true);
      frame(prefix + command);
      assert.ok(calls[0].signal.aborted, prefix + command);
    }
  }
  const { calls, frame } = streamingProbe();
  frame("对比前两个", true);
  frame("对比前两个的区别");
  frame("对比前两个的区别，特别是价格");
  assert.equal(calls[0].signal.aborted, false);
});

test("语义预览按 180 ms 尾沿防抖，五次续说合并为一次，每段最多两次临时请求", async (t) => {
  t.mock.timers.enable({ apis: ["setTimeout"] });
  const { calls, frame: send } = streamingProbe();
  const tick = async (ms) => {
    t.mock.timers.tick(ms);
    await flush();
  };
  send("大概");
  await tick(100);
  send("大概是");
  await tick(179);
  assert.equal(calls.length, 0);
  await tick(1);
  assert.equal(calls.length, 1);
  for (const text of ["白", "白色", "白色的", "白色的键", "白色的键盘"])
    send("大概是" + text);
  await tick(200);
  assert.equal(calls[0].signal.aborted, false);
  assert.equal(calls.length, 1);
  calls[0].resolve();
  await flush();
  await tick(180);
  assert.deepEqual(
    calls.map((c) => c.text),
    ["大概是", "大概是白色的键盘"],
  );
  send("大概是白色的键盘，必须无线");
  await tick(200);
  assert.equal(calls[1].signal.aborted, false);
  calls[1].resolve();
  await flush();
  send("大概是白色的键盘，必须无线，还有静音");
  await tick(200);
  assert.equal(calls.length, 2);
  send("大概是白色的键盘，必须无线，还有静音", true);
  await flush();
  assert.equal(calls.length, 3);
  assert.equal(calls[2].isFinal, true);
  calls[2].resolve();
  await flush();
  send("便宜", false, 2);
  await tick(180);
  assert.equal(calls.length, 4);
  send("便宜点", true, 2);
  await flush();
  assert.ok(calls[3].signal.aborted);
  assert.equal(calls[4].isFinal, true);
  calls[3].resolve();
  calls[4].resolve();
});

test("同段只续填充词不打断或占用待处理槽，定稿和手改清除已排队的续说", async (t) => {
  t.mock.timers.enable({ apis: ["setTimeout"] });
  for (const action of [
    "filler",
    "final",
    "manual",
    "undo",
    "rollback",
    "viewChange",
  ]) {
    const { scheduler, calls, frame: send } = streamingProbe();
    send("500元以内");
    await flush();
    calls[0].emit({ criteria: { maxFen: 50000 }, semanticPending: true });
    send("500元以内，然后嗯。");
    assert.equal(scheduler.transcript(), "500元以内，然后嗯。");
    assert.equal(calls[0].signal.aborted, false);
    if (action !== "filler") {
      send("500元以内，然后嗯。白色");
      if (action === "final") send("500元以内，然后嗯。白色的", true);
      else if (action === "manual") scheduler.manual({ quiet: true });
      else scheduler[action]();
      assert.ok(calls[0].signal.aborted, action);
    }
    calls[0].resolve();
    await flush();
    if (action === "final") calls[1].resolve();
    await flush();
    t.mock.timers.tick(500);
    await flush();
    assert.equal(calls.length, action === "final" ? 2 : 1, action);
  }
});

test("手动清除、撤销和回退后，下次预览收到同步的已确认条件", async () => {
  const { scheduler, calls } = streamingProbe();
  const base = { colors: ["白色"], numpad: false };
  const check = async (expected) => {
    const pending = scheduler.refresh();
    const call = calls.at(-1);
    assert.deepEqual(call.confirmed, expected);
    call.resolve();
    await pending;
  };
  scheduler.begin(base, true);
  await check(base);
  scheduler.manual({ colors: [] });
  await check({ ...base, colors: [] });
  scheduler.undo();
  await check(base);
  scheduler.manual({ quiet: true });
  scheduler.rollback();
  await check(base);
});

test("跨帧说出“不对”立即打断，即使旧流在 abort 回调里同步回写也无效", async () => {
  const { scheduler, calls, seen, frame } = streamingProbe();
  frame("500元以内", true);
  await flush();
  const stale = calls[0];
  stale.signal.addEventListener("abort", () =>
    stale.emit({ criteria: { maxFen: 50000 }, semanticPending: false }),
  );
  frame("不", false, 2);
  assert.equal(stale.signal.aborted, false);
  frame("不对", false, 2);
  assert.ok(stale.signal.aborted);
  stale.resolve();
  await flush();
  assert.deepEqual(seen, []);
  assert.equal(scheduler.criteriaRevision, 0);
  assert.equal(calls.length, 1);
});

test("单独说结束口令保留同一全文的在途定稿", async () => {
  const { scheduler, calls, frame } = streamingProbe();
  frame("大概是白色的", true);
  await flush();
  const adapter = new SpeechAdapter();
  adapter.accept(
    { type: "final", text: "说完了", segmentId: 2, revision: 2, isFinal: true },
    scheduler,
    () => assert.fail(),
  );
  assert.ok(adapter.finishing);
  assert.equal(calls[0].signal.aborted, false);
  const done = scheduler.finalPreview();
  const result = { criteria: { colors: ["白色"] }, semanticPending: false };
  calls[0].emit(result);
  calls[0].resolve();
  assert.deepEqual(await done, result);
  assert.equal(calls.length, 1);
});

test("规则、语义和完成帧依次绘制，复用最终结果且一次撤销整条预览", async () => {
  const { scheduler, calls, seen } = streamingProbe();
  scheduler.frame({
    segmentId: 1,
    revision: 1,
    text: "500以内",
    isFinal: false,
  });
  await Promise.resolve();
  assert.equal(calls[0].isFinal, false);
  scheduler.frame({
    segmentId: 1,
    revision: 2,
    text: "办公室别吵，500以内",
    isFinal: true,
  });
  await Promise.resolve();
  assert.ok(calls[0].signal.aborted);
  calls[0].emit({ criteria: { maxFen: 1 } });
  calls[0].resolve();
  const call = calls[1];
  assert.equal(call.isFinal, true);
  const rule = { criteria: { maxFen: 50000 }, semanticPending: true };
  const inferred = { ...rule, criteria: { ...rule.criteria, quiet: true } };
  const final = { ...inferred, semanticPending: false };
  call.emit(rule);
  assert.deepEqual(seen, [rule]);
  call.emit(inferred);
  call.emit(final);
  call.resolve();
  await Promise.resolve();
  assert.deepEqual(seen, [rule, inferred, final]);
  assert.deepEqual(scheduler.active, final.criteria);
  assert.deepEqual(await scheduler.finalPreview(), final);
  assert.equal(calls.length, 2);
  assert.deepEqual(scheduler.undo(), {});
});

test("流式预览在主动中止、手改、取消或修订号失配后丢弃晚到的字段", async () => {
  for (const stop of ["interrupt", "manual", "cancel", "revision"]) {
    const { scheduler, calls, seen } = streamingProbe();
    const pending = scheduler.refresh();
    const { signal, emit, resolve } = calls[0];
    emit({ criteria: { maxFen: 50000 }, semanticPending: true });
    if (stop === "interrupt") scheduler.interrupt();
    if (stop === "manual") scheduler.manual({ maxFen: 41000 });
    if (stop === "cancel") scheduler.rollback();
    if (stop === "revision") scheduler.criteriaRevision++;
    if (stop !== "revision") assert.ok(signal.aborted);
    emit({ criteria: { maxFen: 90000 }, semanticPending: false });
    resolve();
    await pending;
    assert.equal(seen.length, 1);
    if (stop === "manual") assert.equal(scheduler.active.maxFen, 41000);
  }
});

test("服务端高亮按码点切片，保留推断来源且跳过锁定或不匹配的原文", () => {
  const text = "🎧办公室别吵，白色";
  const quiet = {
    field: "quiet",
    spanText: "办公室别吵",
    start: 1,
    end: 6,
    source: "inferred",
  };
  const color = {
    field: "colors",
    spanText: "白色",
    start: 7,
    end: 9,
    source: "explicit",
  };
  const marks = (locked = []) =>
    transcriptMarks(text, { quiet: true, colors: ["白色"] }, locked, [
      color,
      quiet,
      { ...quiet, spanText: "别吵" },
      { ...color, end: 90 },
    ]);
  assert.deepEqual(
    marks().map(({ index, word, source }) => [
      text.slice(index, index + word.length),
      source,
    ]),
    [
      ["办公室别吵", "inferred"],
      ["白色", "explicit"],
    ],
  );
  assert.deepEqual(
    marks(["quiet"]).map((m) => m.word),
    ["白色"],
  );
  assert.deepEqual(
    transcriptMarks("500以内", { maxFen: 50000 }, [], []).map((m) => m.word),
    ["500以内"],
  );
});

test("语义定稿接受口语筛选，问答和操作仍走原有分流", () => {
  for (const text of ["适合女生用", "敲起来比较响", "办公室别吵"])
    assert.equal(isFilter(text, true), true);
  for (const text of [
    "无线是什么",
    "帮我推荐适合女生用的",
    "为什么分贝没变",
    "试听左款",
    "对比第一款和第二款",
    "加入购物车",
    "恢复默认",
    "重置筛选。",
    "清空筛选！",
  ])
    assert.equal(isFilter(text, true), false);
});

test("停录时术语追问不当作纯筛选，排序请求仍交给语义预览", () => {
  for (const text of [
    "75配列我没看懂",
    "98配列看不懂",
    "TKL听不懂",
    "87键不懂",
    "87键啥意思",
    "TKL是啥",
    "讲讲75配列",
    "介绍一下TKL",
    "科普一下无线",
  ]) {
    assert.equal(isFilter(text, true), false, text);
    assert.equal(isFilter(text), false, text);
  }
  assert.equal(isFilter("从高到低排", true), true);
  assert.equal(resolveCommand("TKL听不懂", [], []), undefined);
});

test("语义定稿通用接受声明式用途和程度描述，离线仍按原规则判断", () => {
  for (const text of [
    "适合办公用",
    "适合宿舍用",
    "适合宿舍的白色键盘",
    "适合男生用",
    "适合女生用",
    "适合办公用的无线键盘",
    "按起来比较轻",
    "手感比较安静",
  ]) {
    assert.equal(isFilter(text, true), true, text);
    assert.equal(isFilter(text), false, text);
  }
});

test("语义定稿仍拦截用途咨询、推荐和比较指令", () => {
  for (const text of [
    "哪款适合办公",
    "这款适合女生用吗",
    "帮我选适合宿舍的",
    "适合办公室的有哪些？",
    "比较第一款和第二款",
    "帮我比较适合办公的两款键盘",
    "有线和无线比较一下",
  ])
    assert.equal(isFilter(text, true), false, text);
});

test("离线定稿识别口语配列及真实键数，不把任意数字当配列", () => {
  for (const text of [
    "75配列",
    "87键",
    "68 键",
    "61键",
    "104键",
    "108键",
    "全尺寸",
  ])
    assert.equal(isFilter(text), true, text);
  for (const text of ["987键", "87键是什么意思", "帮我推荐全尺寸键盘"])
    assert.equal(isFilter(text), false, text);
});

test("断流后保留已绘制字段，但不能把未完成快照用于停录提交", async () => {
  const { scheduler, calls, seen } = streamingProbe();
  const warnings = [];
  scheduler.hooks.warn = (hint) => warnings.push(hint);
  const final = scheduler.finalPreview();
  const snapshot = { criteria: { quiet: true }, semanticPending: true };
  calls[0].emit(snapshot);
  calls[0].resolve(Promise.reject(new Error("流提前结束")));
  assert.equal(await final, undefined);
  assert.deepEqual(seen, [snapshot]);
  assert.equal(warnings.length, 1);
});

test("离线预览提示保留上一次有效条件，同句已解析的区间仍可绘制", async () => {
  const calls = [],
    warnings = [],
    seen = [];
  const scheduler = new Skydive({
    cancel() {},
    warn: (hint) => warnings.push(hint),
    paint: (r) => seen.push(r.criteria),
    preview: async (...args) => {
      assert.equal(args[6], undefined);
      return calls.shift();
    },
  });
  scheduler.begin({});
  const range = { minFen: 45000, maxFen: 55000 };
  calls.push({ criteria: range, hint: "要改预算下限还是上限？" });
  await scheduler.refresh();
  calls.push({ criteria: {}, hint: "请说明是“预算不限”还是“必须无线”。" });
  await scheduler.refresh();
  assert.deepEqual(seen, [range]);
  assert.equal(warnings.at(-1), "请说明是“预算不限”还是“必须无线”。");
});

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
test("口语结束尾句只剥离口令和语气词，保留前面的条件", () => {
  for (const [text, expected] of [
    ["就这么多", ""],
    ["就是这么多", ""],
    ["结束了", ""],
    ["先这样", ""],
    ["好了就这样", ""],
    ["就这样吧", ""],
    ["就这样", ""],
    ["500以内，就这么多", "500以内"],
    ["500块钱，就这么多", "500块钱"],
    ["省钱，说完了", "省钱"],
    ["75配列，结束了", "75配列"],
    ["预算450，先这样", "预算450"],
    ["无线，好了就这样", "无线"],
    ["嗯， 就 是 这 么 多！", ""],
    ["好的，结 束 了。", ""],
    ["静音轴，好 了 就 这 样 吧 ！", "静音轴"],
    [
      "450以内，为什么调大试听音量分贝没变，说完了。",
      "450以内，为什么调大试听音量分贝没变",
    ],
  ])
    assert.equal(finishCommand(text), expected, text);
});

test("句中、预算、否定、假设、疑问和引用不触发停录", () => {
  for (const text of [
    "就这么多预算",
    "预算就这么多",
    "钱就这么多",
    "价格就这么多",
    "预 算 就 是 这 么 多。",
    "预算先这样",
    "还没结束",
    "没有结束",
    "不要结束",
    "别结束",
    "不要结束了",
    "还没结束了",
    "不 要 结 束 了",
    "结束了吗",
    "不是这样",
    "不能这样",
    "不要这样",
    "如果就这样",
    "如果现在就这样",
    "就这样吗",
    "就这样？",
    "口令是结束了",
  ])
    assert.equal(finishCommand(text), undefined, text);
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
    [["75配列，就这么多。"], ["75配列"]],
    [["好了就这样"], []],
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

function startCapture(
  t,
  {
    scheduler = new Skydive({ cancel() {} }),
    auth = {},
    permission = async () => {},
    addModule = async () => {},
    onSocket,
  } = {},
) {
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
    navigator: {
      mediaDevices: {
        getUserMedia: async () => {
          await permission();
          return stream;
        },
      },
    },
    location: { host: "localhost", protocol: "http:" },
    WebSocket: class {
      constructor() {
        onSocket?.();
        return socket;
      }
    },
    AudioContext: class {
      audioWorklet = { addModule };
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
  const opening = adapter.open(
    auth,
    scheduler,
    () => {},
    () => failed++,
  );
  return {
    adapter,
    opening,
    capturing: () => !!port?.onmessage,
    sent,
    phases,
    socket,
    frame: (n, onset = false) =>
      port.onmessage?.({
        data: { pcm: new Int16Array(1600).fill(n), level: 0.5, onset },
      }),
    connect() {
      socket.readyState = 1;
      socket.onopen();
    },
    emit: (type, fields) =>
      socket.onmessage({ data: JSON.stringify({ type, ...fields }) }),
    released: () => [stopped, closed, failed],
  };
}

async function capture(t, scheduler) {
  const c = startCapture(t, { scheduler });
  await c.opening;
  assert.ok(c.capturing(), "ready 之前已开始采音");
  return c;
}

for (const [micMs, wsMs] of [
  [80, 30],
  [30, 80],
]) {
  test(`并行开麦用时为两路较慢者（采音 ${micMs} ms，票据与握手 ${wsMs} ms）`, async (t) => {
    t.mock.timers.enable({ apis: ["setTimeout", "Date"] });
    const delay = (ms) => new Promise((resolve) => setTimeout(resolve, ms));
    const start = Date.now();
    const c = startCapture(t, {
      permission: () => delay(micMs - 10),
      addModule: () => delay(10),
      auth: async () => {
        await delay(wsMs - 10);
        return { ticket: "test" };
      },
      onSocket: () =>
        setTimeout(() => {
          c.connect();
          c.emit("ready", { voiceTraceId: "trace" });
        }, 10),
    });
    const auth = JSON.stringify({ ticket: "test" });
    // 每次推进后清空 Promise 队列，避免依赖机器性能。
    for (let ms = 10; ms <= Math.max(micMs, wsMs); ms += 10) {
      t.mock.timers.tick(10);
      await flush();
      if (ms === Math.min(micMs, wsMs)) {
        if (micMs < wsMs) {
          assert.equal(c.capturing(), true);
          c.frame(1);
          c.frame(2);
          assert.deepEqual(c.sent, []);
        } else {
          assert.deepEqual(c.sent, [auth]);
          assert.equal(c.capturing(), false);
        }
      }
      if (c.phases.length) break;
      assert.equal(c.adapter.phase, "connecting");
    }
    assert.equal(Date.now() - start, Math.max(micMs, wsMs));
    assert.deepEqual(c.phases, ["listening"]);
    assert.equal(c.adapter.traceId, "trace");
    c.frame(3);
    assert.deepEqual(c.sent, micMs < wsMs ? [auth, 1, 2, 3] : [auth, 3]);
    await c.opening;
  });
}

for (const reason of ["拒绝权限", "取消", "超时", "断连"]) {
  test(`网络先就绪，等待麦克风时${reason}会关闭连接并清理迟到的音轨`, async (t) => {
    t.mock.timers.enable({ apis: ["setTimeout"] });
    const permission = Promise.withResolvers();
    const c = startCapture(t, { permission: () => permission.promise });
    await flush();
    assert.equal(c.adapter.socket, c.socket);
    c.connect();
    c.emit("ready");
    if (reason === "拒绝权限") permission.reject(new Error("denied"));
    if (reason === "取消") c.adapter.stop();
    if (reason === "超时") t.mock.timers.tick(30000);
    if (reason === "断连") c.socket.onclose();
    await flush();
    assert.equal(c.socket.readyState, 3);
    assert.deepEqual(c.released(), [0, 0, reason === "取消" ? 0 : 1]);
    await c.opening;
    permission.resolve();
    await flush();
    assert.deepEqual(c.released(), [
      reason === "拒绝权限" ? 0 : 1,
      0,
      reason === "取消" ? 0 : 1,
    ]);
    assert.deepEqual(c.phases, []);
    assert.equal(c.capturing(), false);
  });
}

test("麦克风初始化失败会中止票据请求，迟到的票据不能建连", async (t) => {
  const ticket = Promise.withResolvers();
  let signal;
  const c = startCapture(t, {
    auth: (s) => {
      signal = s;
      return ticket.promise;
    },
    addModule: async () => {
      throw new Error("worklet");
    },
  });
  await c.opening;
  assert.ok(signal.aborted);
  assert.deepEqual(c.released(), [1, 1, 1]);
  ticket.resolve({ ticket: "late" });
  await flush();
  assert.equal(c.adapter.socket, undefined);
});

test("权限已允许但 Worklet 未就绪时取消，迟到的初始化不会恢复采音", async (t) => {
  const module = Promise.withResolvers();
  const c = startCapture(t, { addModule: () => module.promise });
  await flush();
  c.connect();
  c.emit("ready");
  assert.equal(c.adapter.phase, "connecting");
  c.adapter.stop();
  assert.deepEqual(c.released(), [1, 1, 0]);
  assert.equal(c.socket.readyState, 3);
  module.resolve();
  await c.opening;
  await flush();
  assert.equal(c.capturing(), false);
  assert.deepEqual(c.phases, []);
  assert.deepEqual(c.sent, ["{}", "cancel"]);
});

test("申请票据失败会立即清空连接缓冲并停止采音", async (t) => {
  const ticket = Promise.withResolvers();
  const c = startCapture(t, { auth: () => ticket.promise });
  await flush();
  c.frame(1);
  ticket.reject(new Error("offline"));
  await c.opening;
  assert.deepEqual(c.released(), [1, 1, 1]);
  assert.equal(c.capturing(), false);
  assert.deepEqual(c.sent, []);
});

test("PCM 起音仍更新电平并传输音频，不打断语义流", async (t) => {
  const { scheduler, calls } = streamingProbe();
  const levels = [];
  scheduler.hooks.level = (...args) => levels.push(args);
  const c = await capture(t, scheduler);
  c.connect();
  c.emit("ready");
  const pending = scheduler.refresh();
  const interrupt = t.mock.method(scheduler, "interrupt");
  c.frame(7, true);
  assert.deepEqual(levels, [[0.5, true]]);
  assert.deepEqual(c.sent, ["{}", 7]);
  assert.equal(interrupt.mock.callCount(), 0);
  assert.equal(calls[0].signal.aborted, false);
  calls[0].resolve();
  await pending;
});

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

test("建连缓冲只保留最近 40 帧 PCM", async (t) => {
  const c = await capture(t);
  c.connect();
  for (let i = 0; i < 45; i++) c.frame(i);
  assert.deepEqual(c.sent, ["{}"]);
  c.emit("ready");
  assert.deepEqual(
    c.sent.slice(1),
    Array.from({ length: 40 }, (_, i) => i + 5),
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

test("E19 流式语义预览遇到歧义且无新增有效条件时保留原有效条件并触发提示", async () => {
  const { scheduler, calls, seen } = streamingProbe();
  const warnings = [];
  scheduler.hooks.warn = (hint) => warnings.push(hint);
  const first = scheduler.refresh(false);
  const validSnapshot = {
    criteria: { quiet: true, maxFen: 50000 },
    semanticPending: false,
  };
  calls[0].emit(validSnapshot);
  calls[0].resolve();
  await first;
  const second = scheduler.refresh(true);
  calls[1].emit({
    criteria: {},
    hint: "请说明 500 元左右的具体区间",
    semanticPending: false,
  });
  calls[1].resolve();
  const result = await second;
  assert.deepEqual(seen, [validSnapshot]);
  assert.deepEqual(scheduler.active, validSnapshot.criteria);
  assert.equal(warnings.at(-1), "请说明 500 元左右的具体区间");
  assert.equal(result?.hint, "请说明 500 元左右的具体区间");
});

test("换位后 positionSafe 放过约数说法，仍拦截左右位置指代", () => {
  const scheduler = new Skydive({
    cancel() {},
    paint() {},
    subtitle() {},
    warn() {},
    preview: async () => ({ criteria: {} }),
  });
  scheduler.begin({});
  scheduler.viewChange();
  for (const ok of ["500 左右", "五百元左右，无线", "100颗左右"]) {
    scheduler.segments.clear();
    scheduler.segments.set(1, ok);
    assert.equal(scheduler.positionSafe(), true, ok);
  }
  for (const blocked of [
    "把左边加入购物车",
    "500 左右，看右边那款",
    "选右手边",
    "看左方",
  ]) {
    scheduler.segments.clear();
    scheduler.segments.set(1, blocked);
    assert.equal(scheduler.positionSafe(), false, blocked);
  }
});

test("最终流已更新修订号，停录 prepareFinish 仍不中止，finalPreview 直接复用", async () => {
  const { scheduler, calls, seen } = streamingProbe();
  scheduler.segments.set(1, "办公室用安静一点");
  const inflight = scheduler.refresh(true);
  assert.equal(calls.length, 1);
  const pendingSnapshot = { criteria: { quiet: true }, semanticPending: true };
  calls[0].emit(pendingSnapshot);
  assert.equal(scheduler.criteriaRevision, 1);
  scheduler.prepareFinish();
  assert.equal(calls[0].signal.aborted, false);
  const donePromise = scheduler.finalPreview();
  assert.equal(calls.length, 1);
  const finalSnapshot = {
    criteria: { quiet: true },
    semanticPending: false,
  };
  calls[0].emit(finalSnapshot);
  calls[0].resolve();
  const [r1, r2] = await Promise.all([inflight, donePromise]);
  assert.equal(calls.length, 1);
  assert.deepEqual(r1, finalSnapshot);
  assert.deepEqual(r2, finalSnapshot);
  assert.deepEqual(seen, [pendingSnapshot, finalSnapshot]);
});

test("SpeechAdapter 停录进入 finishing 若服务端未返回 finished，超时后自动释放并回退", async (t) => {
  const c = await capture(t);
  c.adapter.finishTimeoutMs = 30;
  c.connect();
  c.emit("ready");
  c.adapter.stop(true);
  assert.equal(c.adapter.phase, "finishing");
  await new Promise((resolve) => setTimeout(resolve, 70));
  assert.equal(c.adapter.closed, true);
  assert.equal(c.released()[2], 1);
});
