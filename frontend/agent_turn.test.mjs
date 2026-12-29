import assert from "node:assert/strict";
import { test } from "node:test";
import { fresh } from "./src/app/persistence.ts";
import {
  turnEvents,
  runPayload,
  capturePreview,
  optionsForResult,
  decideProposal,
  resultMessage,
  flushReply,
} from "./src/app/agentTurn.ts";
import { ledgerForRevision } from "./src/app/ledger.ts";
import { transientStore } from "./src/app/transientStore.ts";
import { relaxationChanges } from "./src/features/catalog/relaxation.ts";
import { stream } from "./src/services/agui.ts";

const revisions = { criteriaRevision: 4, viewActionRevision: 8 };

test("正式语音提交保留回滚前的预览、手动锁和账本，文字请求没有语音字段", () => {
  const task = {
    ...fresh(),
    c: { maxFen: 40000 },
    memoryLedger: { schemaVersion: 1 },
    picks: ["K01"],
  };
  const scheduler = {
    criteriaRevision: 3,
    active: { maxFen: 50000, quiet: true },
    transcript: () => "预算五百，办公室用，哪一款好",
    locked: new Set(["maxFen"]),
    lockedValues: (keys) =>
      Object.fromEntries(keys.map((key) => [key, scheduler.active[key]])),
  };
  const previewHandover = capturePreview(
    scheduler,
    ["maxFen", "quiet"].map((field) => ({ field, source: "inferred" })),
    { criteria: scheduler.active },
  );
  scheduler.criteriaRevision++;
  const meta = { ...revisions, requestId: "request" };
  const turn = { turnId: "turn", message: scheduler.transcript(), focus: "" };
  const body = runPayload(task, meta, scheduler, {
    ...turn,
    previewHandover,
    voiceTraceId: "voice",
  });
  assert.equal(body.previewHandover.criteriaRevision, 3);
  assert.equal(body.criteriaRevision, 4);
  assert.equal(body.previewHandover.confirmed, true);
  assert.deepEqual(body.previewHandover.inferredFields, ["quiet"]);
  assert.equal(body.pageSnapshot.criteria.maxFen, 50000);
  assert.deepEqual(body.pageSnapshot.handpickedIds, ["K01"]);
  assert.deepEqual(body.memoryLedger, task.memoryLedger);
  const text = JSON.parse(
    JSON.stringify(runPayload(task, meta, scheduler, turn)),
  );
  assert.equal("previewHandover" in text, false);
  assert.equal("voiceTraceId" in text, false);
  assert.deepEqual(text.pageSnapshot.locked, []);
});
function workspace() {
  const state = {
    task: { ...fresh(), compare: true, picks: ["K01", "K02"] },
    proposals: [],
    messages: [],
  };
  const update = (patch) => (state.task = { ...state.task, ...patch });
  state.record = (message) => state.messages.push(message);
  state.consume = turnEvents(
    state.task,
    { ...revisions, message: "有没有更便宜的款？" },
    { catalogRevision: "r" },
    {
      current: () => state.task,
      revisions: () => revisions,
      record: state.record,
      update,
      apply: (result) => update({ c: result.criteria }),
      suggest: (suggestions) => (state.suggestions = suggestions),
      propose: (pending) => state.proposals.push(pending),
      warn: assert.fail,
      writePicks: assert.fail,
    },
  );
  return state;
}

test("重复的提议帧及迟到的账本不能复活确认，历史不重复保存载荷", () => {
  const state = workspace();
  const proposal = {
    criteria: { maxFen: 45000 },
    items: [{ versionId: "K03" }],
    confirm: { old: "甲", new: "乙", difference: { priceFen: 5000 } },
    memoryLedger: { catalogRevision: "r" },
    pendingConfirmation: {
      proposalId: "p",
      kind: "switch_tradeoff",
      expiresAtRevision: 4,
      catalogRevision: "r",
      payloadHash: "d1",
      status: "pending",
      payload: {},
    },
  };
  const event = { name: "ui.propose", value: proposal };
  state.consume(event);
  assert.equal(state.proposals.length, 1);
  const pending = state.proposals[0];
  const old = state.task.memoryLedger;
  const decision = decideProposal(pending, state.task, revisions, true, "r");
  assert.equal(decision.applied, true);
  state.task.memoryLedger = decision.ledger;
  state.consume({ name: "memory.ledger", value: old });
  state.consume(event);
  assert.equal(state.proposals.length, 1);
  assert.equal(
    decideProposal(pending, state.task, revisions, true, "r"),
    undefined,
  );
  assert.deepEqual(state.task.picks, ["K01", "K02"]);
  const { result } = resultMessage(proposal);
  assert.ok(!("memoryLedger" in result || "pendingConfirmation" in result));
  assert.equal(
    ledgerForRevision(old, 5).pendingConfirmations[0].status,
    "expired",
  );
  assert.equal(
    ledgerForRevision(old, 4, "next").pendingConfirmations[0].status,
    "expired",
  );
  assert.equal(ledgerForRevision(decision.ledger, 5), decision.ledger);
});

test("语义放宽建议可先于零命中补丁到达，兼容旧目录没有 criteria 和空的默认选项", () => {
  const state = workspace();
  const option = {
    dimension: "maxFen",
    label: "不限预算",
    matchCount: 3,
    deltaSummary: "保留静音",
    relaxedCriteria: { quiet: true, colors: [], layout: null, requiredQty: 1 },
  };
  state.consume({ name: "relaxation.options", value: [option] });
  state.consume({
    name: "ui.patch",
    value: {
      criteria: { quiet: true, maxFen: 100 },
      items: [],
      total: 0,
      relaxationOptions: [],
    },
  });
  assert.strictEqual(state.suggestions.criteria, state.task.c);
  const empty = { total: 0, relaxationOptions: [] };
  assert.deepEqual(
    optionsForResult(state.task, empty, false, state.suggestions),
    [option],
  );
  assert.deepEqual(
    optionsForResult(
      { ...state.task, query: "其他" },
      empty,
      false,
      state.suggestions,
    ),
    [],
  );
  assert.deepEqual(
    optionsForResult(
      state.task,
      { ...empty, total: 1 },
      false,
      state.suggestions,
    ),
    [],
  );
  assert.deepEqual(
    optionsForResult(state.task, empty, true, state.suggestions),
    [],
  );
  assert.deepEqual(
    relaxationChanges(state.suggestions.options[0], undefined, state.task.c),
    { maxFen: null },
  );
  const legacy = { ...option, relaxedCriteria: undefined };
  assert.deepEqual(relaxationChanges(legacy, undefined, state.task.c), {
    maxFen: null,
  });
  assert.equal(
    relaxationChanges(
      { ...legacy, dimension: "unknown" },
      undefined,
      state.task.c,
    ),
    undefined,
  );
  assert.deepEqual(
    relaxationChanges(
      option,
      { maxFen: 100, quiet: true },
      { colors: ["黑色"] },
    ),
    { quiet: true, colors: [] },
  );
});

test("逐帧回复只唤醒导购文字，结束时合并写入一次历史", () => {
  const state = workspace();
  for (let i = 0; i < 100; i++)
    state.consume({ name: "text.delta", value: "字" });
  assert.deepEqual(state.messages, []);
  assert.equal(transientStore.reply.getSnapshot().length, 100);
  flushReply(state.record);
  flushReply(state.record);
  assert.deepEqual(state.messages, [{ text: "字".repeat(100) }]);
  assert.equal(transientStore.reply.getSnapshot(), "");
});

test("严格旧契约按字段兼容，探测期间取消不发 POST，后续请求复用探测", async (t) => {
  const calls = [];
  const probe = Promise.withResolvers();
  t.mock.method(globalThis, "fetch", async (url, init) => {
    calls.push({ url, init });
    if (url === "/openapi.json") return probe.promise;
    return new Response('id: 1\ndata: {"type":"RUN_FINISHED"}\n\n');
  });
  const request = {
    ...revisions,
    turnId: "one",
    requestId: "abc",
    memoryLedger: { schemaVersion: 1 },
    previewHandover: { confirmed: false },
  };
  const run = (controller, stop) =>
    stream(
      request,
      controller.signal,
      () => true,
      assert.fail,
      assert.fail,
      assert.fail,
      stop,
    );
  const first = new AbortController();
  run(first, assert.fail);
  first.abort();
  const Turn = {
    additionalProperties: false,
    properties: { turnId: {}, memoryLedger: {} },
  };
  probe.resolve(Response.json({ components: { schemas: { Turn } } }));
  await new Promise((resolve) => run(new AbortController(), resolve));
  assert.deepEqual(
    calls.map((c) => c.url),
    ["/openapi.json", "/api/v1/ag-ui/run"],
  );
  const body = JSON.parse(calls[1].init.body);
  assert.deepEqual(body.memoryLedger, request.memoryLedger);
  assert.equal("previewHandover" in body, false);
  assert.equal(request.previewHandover.confirmed, false);
});
