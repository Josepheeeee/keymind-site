import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { createRequire } from "node:module";
import { test } from "node:test";
import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import ts from "typescript";
import { registerPlayback } from "./src/features/compare/playback.ts";

// Node 不直接加载 TSX。只在内存中导出真实 hook，保留一次渲染的回调来模拟同任务点击。
const store = new URL("./src/app/store.tsx", import.meta.url);
const require = createRequire(store);
const { outputText } = ts.transpileModule(
  readFileSync(store, "utf8") + "\nexport { useWorkspace };",
  {
    fileName: "store.tsx",
    compilerOptions: {
      target: ts.ScriptTarget.ES2023,
      module: ts.ModuleKind.CommonJS,
      jsx: ts.JsxEmit.ReactJSX,
    },
  },
);
const loadStore = new Function("exports", "require", outputText);

function workspace(proposal, initial = {}, replace = false) {
  const writes = [];
  let scheduler, domains, previous;
  const persistence = require("./persistence.ts");
  const dependencies = {
    "./persistence": {
      restore: () => ({
        ...persistence.fresh(),
        compare: true,
        picks: ["A", "B"],
        ...initial,
      }),
      persist: (task) => writes.push(structuredClone(task)),
    },
    "../services/agui": {
      ...require("../services/agui.ts"),
      stream(body, signal, active, step, receive, warn, stop) {
        receive({ name: "ui.propose", value: proposal });
        stop();
      },
    },
    "../voice": {
      ...require("../voice.ts"),
      SpeechAdapter: class {
        async open(auth, clock) {
          scheduler = clock;
        }
      },
    },
  };
  const api = {};
  loadStore(api, (path) =>
    path.startsWith(".")
      ? (dependencies[path] ?? require(path + ".ts"))
      : require(path),
  );
  function Probe() {
    const first = !domains;
    domains = api.useWorkspace({ agent: true, semanticPreview: true });
    if (first && proposal) domains.agentDomain.send("推荐便宜的方案");
    if (replace && !previous && domains.agentDomain.agent.proposal) {
      previous = domains.agentDomain.resolve;
      domains.agentDomain.send("再推荐一次");
    }
    return null;
  }
  renderToStaticMarkup(createElement(Probe));
  if (proposal) assert.ok(domains.agentDomain.agent.proposal);
  return { ...domains, writes, previous, clock: () => scheduler };
}

async function voiceSession(t) {
  t.mock.timers.enable({ apis: ["setTimeout"] });
  const { voiceDomain, clock } = workspace();
  await voiceDomain.start();
  const scheduler = clock();
  const calls = [],
    played = [];
  scheduler.hooks.preview = (text, base, locked, signal, rev, final, emit) =>
    new Promise((resolve) => calls.push({ text, signal, emit, resolve }));
  t.after(
    registerPlayback({
      versionId: "B",
      scope: "listen",
      isPlaying: () => false,
      play: () => played.push("B"),
    }),
  );
  let revision = 0;
  const frame = (text, isFinal = false, segmentId = 1) =>
    scheduler.frame({ text, isFinal, segmentId, revision: ++revision });
  return { scheduler, calls, played, frame };
}

const play = "听一下第二个键盘的声音";
function snapshot(call, word = play) {
  const start = call.text.lastIndexOf(word);
  assert.ok(start >= 0);
  const spanStart = Array.from(call.text.slice(0, start)).length;
  const items = [{ versionId: "A" }, { versionId: "B" }];
  return {
    items,
    voiceAction: {
      ...(word === play
        ? { kind: "play", versionId: "B" }
        : { kind: "compare", result: { items } }),
      actionKey: "action:" + spanStart,
      spanStart,
      spanEnd: spanStart + Array.from(word).length,
    },
  };
}

test("D3 临时前置“别”后，定稿前晚到的肯定快照不播放、不消费，下一段仍可试听", async (t) => {
  const { scheduler, calls, played, frame } = await voiceSession(t);
  frame(play);
  t.mock.timers.tick(180);
  const stale = calls[0];
  frame("别" + play);
  stale.emit(snapshot(stale));
  assert.deepEqual(played, []);
  assert.equal(scheduler.commandOffset(), 0);
  assert.equal(stale.signal.aborted, true);
  frame("别" + play, true);
  frame(play, true, 2);
  const valid = calls.at(-1);
  valid.emit(snapshot(valid));
  valid.emit(snapshot(valid));
  assert.deepEqual(played, ["B"]);
  assert.equal(scheduler.commandOffset(), Array.from(valid.text).length);
});

test("D3 在途指令目标被重写时拒绝旧区间，纯续说保留原指令的码点边界", async (t) => {
  const { scheduler, calls, played, frame } = await voiceSession(t);
  const text = "🎙，" + play;
  frame(text);
  t.mock.timers.tick(180);
  frame(text.replace("二", "一"));
  calls[0].emit(snapshot(calls[0]));
  assert.deepEqual(played, []);
  assert.equal(scheduler.commandOffset(), 0);
  frame(text, true);
  const valid = calls.at(-1);
  frame(text + "，办公室别吵");
  assert.equal(valid.signal.aborted, false);
  valid.emit(snapshot(valid));
  assert.deepEqual(played, ["B"]);
  assert.equal(scheduler.commandOffset(), Array.from(text).length);
});

for (const word of [play, "对比第一和第二"]) {
  test("D3 当前请求只标出否定句中的肯定子串也不能执行：" + word, async (t) => {
    const { scheduler, calls, played, frame } = await voiceSession(t);
    frame("🎙，请先别" + word, true);
    calls[0].emit(snapshot(calls[0], word));
    assert.deepEqual(played, []);
    assert.equal(scheduler.commandOffset(), 0);
    frame(word, true, 2);
    const valid = calls.at(-1);
    valid.emit(snapshot(valid, word));
    assert.equal(scheduler.commandOffset(), Array.from(valid.text).length);
  });
}

test("D3 后接叫停时不消费旧动作，重新下令允许执行", async (t) => {
  const { scheduler, calls, played, frame } = await voiceSession(t);
  frame(play + "，先别听了", true);
  calls[0].emit(snapshot(calls[0]));
  assert.deepEqual(played, []);
  assert.equal(scheduler.commandOffset(), 0);
  frame("不要无线，" + play, true, 2);
  const valid = calls.at(-1);
  valid.emit(snapshot(valid));
  assert.deepEqual(played, ["B"]);
});

function switchProposal() {
  return {
    criteria: { maxFen: 30000 },
    items: [
      { versionId: "C", name: "丙" },
      { versionId: "D", name: "丁" },
    ],
    confirm: { old: "甲", new: "丙", difference: { priceFen: 22000 } },
  };
}

test("D4 同一任务重复确认只应用一次，手选保持不变", () => {
  const {
    agentDomain: { resolve },
    writes,
  } = workspace(switchProposal());
  resolve(true);
  const count = writes.length;
  resolve(true);
  assert.equal(writes.length, count);
  const task = writes.at(-1);
  assert.deepEqual(task.c, { maxFen: 30000 });
  assert.deepEqual(task.picks, ["A", "B"]);
  assert.deepEqual(
    task.history
      .filter((m) => m.result)
      .map((m) => m.result.items.map((v) => v.versionId)),
    [["C", "D"]],
  );
});

test("D4 相同内容的新提议不能被上轮按钮确认或关闭", () => {
  const { previous, agentDomain, writes } = workspace(
    switchProposal(),
    {},
    true,
  );
  const before = writes.length;
  previous(true);
  previous(false);
  assert.equal(writes.length, before);
  agentDomain.resolve(true);
  assert.deepEqual(writes.at(-1).c, { maxFen: 30000 });
});

test("D4 来源是导购历史时，提交前也要复核原款编号", () => {
  const source = { versionId: "E" };
  const state = workspace(switchProposal(), {
    compare: false,
    history: [{ text: "上次推荐", result: { items: [source] } }],
  });
  const before = state.writes.length;
  source.versionId = "F";
  state.agentDomain.resolve(true);
  assert.equal(state.writes.length, before);
});

for (const [name, change] of [
  ["移除原款", ({ taskDomain }) => taskDomain.changePicks(["B"])],
  ["改预算", ({ taskDomain }) => taskDomain.manual({ maxFen: 45000 })],
  ["结束语音", ({ voiceDomain }) => voiceDomain.endVoice()],
  ["拒绝提议", ({ agentDomain }) => agentDomain.resolve(false)],
  [
    "价差变化",
    ({ agentDomain }) =>
      agentDomain.agent.proposal.confirm.difference.priceFen++,
  ],
  ["目标换位", ({ agentDomain }) => agentDomain.agent.proposal.items.reverse()],
]) {
  test("D4 " + name + "后同任务旧确认不能再写入", () => {
    const state = workspace(switchProposal());
    const { resolve } = state.agentDomain;
    change(state);
    const before = state.writes.length;
    resolve(true);
    assert.equal(state.writes.length, before);
  });
}
