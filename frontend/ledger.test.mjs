import assert from "node:assert/strict";
import { test } from "node:test";
import {
  compactLedger,
  mergeLedger,
  parseConfirmation,
  parseLedger,
  previewHandover,
  proposeConfirmation,
  resolveConfirmation,
} from "./src/app/ledger.ts";
import { forget, fresh, persist, restore } from "./src/app/persistence.ts";

const bytes = (value) => Buffer.byteLength(JSON.stringify(value));
const proposal = {
  proposalId: "p",
  kind: "replace_handpicked",
  expiresAtRevision: 2,
  catalogRevision: "r3",
  payloadHash: "7fc56fdf6c018923",
  payload: { ids: ["A", "B"], a: { id: 1, b: "白色" } },
};
const turn = (i) => ({
  turnId: String(i),
  intent: "query",
  resolvedVersionIds: ["B"],
  criteriaDiff: { maxFen: 45000 },
  citedPassageIds: ["doc"],
  summary: "静".repeat(239) + "🎙超长",
});

test("账本仅保留最近六轮，按码点限制摘要，并遵守 UTF-8 字节上限", () => {
  const turns = Array.from({ length: 8 }, (_, i) => turn(i));
  const compact = compactLedger({ recentTurns: turns });
  assert.deepEqual(
    compact.recentTurns.map((t) => t.turnId),
    ["2", "3", "4", "5", "6", "7"],
  );
  assert.equal(compact.recentTurns[0].summary, "静".repeat(239) + "🎙");
  assert.equal(turns[2].summary.endsWith("超长"), true);
  assert.ok(bytes(compact) <= 8192);

  const previous = compactLedger({
    rejectedVersionIds: ["D"],
    askedClarifications: ["预算"],
    pendingConfirmations: [parseConfirmation(proposal)],
    recentTurns: turns.map((t) => ({
      ...t,
      criteriaDiff: { k: "键".repeat(800) },
    })),
  });
  const next = compactLedger(previous, turn(8));
  assert.deepEqual(
    previous.recentTurns.map((t) => t.turnId),
    ["6", "7"],
  );
  assert.deepEqual(
    next.recentTurns.map((t) => t.turnId),
    ["6", "7", "8"],
  );
  assert.ok(bytes(next) <= 8192);
  assert.deepEqual(next.pendingConfirmations, previous.pendingConfirmations);
  assert.deepEqual(next.askedClarifications, ["预算"]);
  assert.deepEqual(next.rejectedVersionIds, ["D"]);
});

test("恰好 8192 字节保留持久状态，超限不截断确认或排除条件", () => {
  const available = 8192 - bytes(compactLedger());
  const catalogRevision =
    "键".repeat(Math.floor(available / 3)) + "x".repeat(available % 3);
  const full = compactLedger({ catalogRevision }, turn(1));
  assert.equal(bytes(full), 8192);
  assert.deepEqual(full.recentTurns, []);
  assert.throws(
    () => compactLedger({ catalogRevision: catalogRevision + "x" }),
    RangeError,
  );
  assert.equal(
    parseLedger({ catalogRevision: catalogRevision + "x" }),
    undefined,
  );
});

test("Wave 0 嵌套默认值可恢复，非法金额、状态、重复提议和不支持的版本均拒绝", () => {
  const ledger = parseLedger({
    negativeExclusions: [{ field: "color", value: "白色" }],
    recentTurns: [{ turnId: "t", intent: "ask", summary: "预算" }],
    pendingConfirmations: [proposal],
  });
  assert.equal(ledger.funnelStage, "DISCOVERING");
  assert.equal(ledger.negativeExclusions[0].reason, "");
  assert.deepEqual(ledger.recentTurns[0].criteriaDiff, {});
  assert.equal(ledger.pendingConfirmations[0].status, "pending");
  for (const input of [
    { schemaVersion: 2 },
    { funnelStage: "UNKNOWN" },
    { rejectedVersionIds: [1] },
    { recentTurns: [{ ...turn(0), criteriaDiff: { maxFen: false } }] },
    { negativeExclusions: [{ field: "wrong", value: "x" }] },
    { pendingConfirmations: [proposal, proposal] },
    { pendingConfirmations: [{ ...proposal, kind: "override" }] },
    { pendingConfirmations: [{ ...proposal, expiresAtRevision: -1 }] },
  ])
    assert.equal(parseLedger(input), undefined);
});

test("确认必须同时匹配编号、到期修订号和载荷摘要，同一个按钮只生效一次", () => {
  const pending = proposeConfirmation(undefined, proposal, 2);
  for (const change of [
    { proposalId: "q" },
    { expiresAtRevision: 3 },
    { payloadHash: "changed" },
  ]) {
    assert.equal(
      resolveConfirmation(pending, { ...proposal, ...change }, true, 2),
      undefined,
    );
  }
  const { ledger, applied } = resolveConfirmation(pending, proposal, true, 2);
  assert.equal(applied, true);
  assert.equal(ledger.pendingConfirmations[0].status, "accepted");
  assert.equal(pending.pendingConfirmations[0].status, "pending");
  assert.equal(resolveConfirmation(ledger, proposal, true, 2), undefined);
  assert.equal(proposeConfirmation(ledger, proposal, 2), undefined);
});

test("超过到期修订号、目录变更或用户拒绝后均不得再应用", () => {
  assert.equal(proposeConfirmation(undefined, proposal, 3), undefined);
  const pending = proposeConfirmation(undefined, proposal, 1);
  for (const [accept, revision, catalog, status] of [
    [true, 3, "r3", "expired"],
    [true, 2, "r4", "expired"],
    [false, 2, "r3", "rejected"],
  ]) {
    const { ledger, applied } = resolveConfirmation(
      pending,
      proposal,
      accept,
      revision,
      catalog,
    );
    assert.equal(applied, false);
    assert.equal(ledger.pendingConfirmations[0].status, status);
    assert.equal(resolveConfirmation(ledger, proposal, true, 2), undefined);
  }
});

test("重连收到旧账本、遗漏或冲突的提议，均不能覆盖本地已消费状态", () => {
  const pending = proposeConfirmation(undefined, proposal, 2);
  const { ledger } = resolveConfirmation(pending, proposal, true, 2);
  for (const pendingConfirmations of [
    [],
    [proposal],
    [{ ...proposal, payloadHash: "another" }],
  ]) {
    const replayed = mergeLedger(ledger, {
      ...pending,
      pendingConfirmations,
      funnelStage: "DECIDED",
    });
    assert.equal(replayed.funnelStage, "DECIDED");
    assert.deepEqual(
      replayed.pendingConfirmations,
      ledger.pendingConfirmations,
    );
    assert.equal(resolveConfirmation(replayed, proposal, true, 2), undefined);
  }
  assert.equal(mergeLedger(ledger, { schemaVersion: 99 }), ledger);
});

test("previewHandover 在撤销录音前冻结条件，去掉重复、已删除和显式字段", () => {
  const criteria = { maxFen: 45000, quiet: true, colors: ["白色"] };
  const handover = previewHandover(7, criteria, "450 以内，办公室用", true, [
    { field: "maxFen", source: "explicit" },
    { field: "quiet", source: "inferred" },
    { field: "quiet", source: "inferred" },
    { field: "wireless", source: "inferred" },
  ]);
  criteria.colors.pop();
  assert.deepEqual(handover, {
    criteriaRevision: 7,
    criteria: { maxFen: 45000, quiet: true, colors: ["白色"] },
    transcript: "450 以内，办公室用",
    confirmed: true,
    inferredFields: ["quiet"],
  });
  assert.equal(previewHandover(9, {}, "推荐", false).confirmed, false);
});

test("账本随当前目录任务持久化，损坏时保留手选，删除记录后不会恢复", (t) => {
  const original = Object.getOwnPropertyDescriptor(globalThis, "localStorage");
  const storage = new Map();
  Object.defineProperty(globalThis, "localStorage", {
    configurable: true,
    value: {
      setItem: (k, v) => storage.set(k, v),
      getItem: (k) => storage.get(k),
      removeItem: (k) => storage.delete(k),
    },
  });
  t.after(() => {
    if (original) Object.defineProperty(globalThis, "localStorage", original);
    else delete globalThis.localStorage;
  });
  const task = {
    ...fresh(),
    picks: ["A"],
    memoryLedger: {
      recentTurns: Array.from({ length: 100 }, (_, i) => turn(i)),
    },
  };
  persist(task, "v3");
  persist(task);
  const stored = JSON.parse(storage.get("keymind.v3"));
  assert.ok(bytes(stored.memoryLedger) <= 8192);
  assert.deepEqual(restore("v3").memoryLedger, stored.memoryLedger);
  forget("v3");
  assert.equal(storage.has("keymind.v3"), false);
  assert.equal(restore("v3").memoryLedger, undefined);
  assert.equal(restore().memoryLedger.recentTurns.length, 6);
  storage.set(
    "keymind.v2",
    JSON.stringify({ ...task, memoryLedger: { recentTurns: "坏数据" } }),
  );
  assert.deepEqual(restore().picks, ["A"]);
  assert.equal(restore().memoryLedger, undefined);
  persist({
    ...task,
    memoryLedger: { rejectedVersionIds: ["键".repeat(3000)] },
  });
  assert.equal(restore().memoryLedger, undefined);
  assert.deepEqual(restore().picks, ["A"]);
});
