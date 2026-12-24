import { test } from "node:test";
import assert from "node:assert/strict";
import { Skydive, SpeechAdapter, finishCommand } from "./src/voice.ts";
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
    "口令是说完了",
  ])
    assert.equal(finishCommand(text), undefined);
  for (const [parts, expected] of [
    [["500以内说完了。"], ["500以内"]],
    [["无线", "静音轴，结束语音！"], ["无线，静音轴"]],
    [["PBT", "就这些"], ["PBT"]],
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
