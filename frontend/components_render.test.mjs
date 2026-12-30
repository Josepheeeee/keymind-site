import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { createRequire } from "node:module";
import { test } from "node:test";
import { optionsForResult } from "./src/app/agentTurn.ts";
import { Children, createElement, isValidElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import ts from "typescript";
import { createTraceStore, traceStore } from "./src/app/traceStore.ts";
import { transientStore } from "./src/app/transientStore.ts";
import { stream } from "./src/services/agui.ts";
import { api, postStream } from "./src/services/api.ts";
import { createRum } from "./src/services/rum.ts";

// 和 store_races.test.mjs 一样，在内存中加载真实组件，不写构建产物。
function component(path, mocks = {}) {
  const file = new URL("./src/" + path + ".tsx", import.meta.url);
  const require = createRequire(file);
  const { outputText } = ts.transpileModule(readFileSync(file, "utf8"), {
    fileName: file.pathname,
    compilerOptions: {
      target: ts.ScriptTarget.ES2023,
      module: ts.ModuleKind.CommonJS,
      jsx: ts.JsxEmit.ReactJSX,
    },
  });
  const exports = {};
  new Function("exports", "require", outputText)(
    exports,
    (name) =>
      mocks[name] ?? require(name.startsWith(".") ? name + ".ts" : name),
  );
  return exports;
}
const { ErrorBoundary } = component("components/ErrorBoundary");
const { AgentTraceStrip } = component("features/voice/AgentTraceStrip");
const { RelaxationBanner } = component("features/catalog/RelaxationBanner");
const render = (type, props) =>
  renderToStaticMarkup(createElement(type, props));
const option = {
  dimension: "quiet",
  label: "不限静音",
  matchCount: 12,
  relaxedCriteria: { maxFen: 50000 },
  deltaSummary: "仍保留 500 元上限",
};

test("ErrorBoundary 正常显示子节点，错误状态仅显示可重试的兜底", () => {
  const props = {
    children: "正常内容",
    fallback: (retry) => createElement("button", { onClick: retry }, "重试"),
  };
  assert.equal(render(ErrorBoundary, props), "正常内容");
  // React 服务端渲染不会捕获子树异常，显式应用 React 的错误状态转换。
  const boundary = new ErrorBoundary(props);
  boundary.state = ErrorBoundary.getDerivedStateFromError(new Error("WebGL"));
  const fallback = boundary.render();
  assert.equal(typeof fallback.props.onClick, "function");
  assert.equal(renderToStaticMarkup(fallback), "<button>重试</button>");
});

test("RelaxationBanner 只展示服务端给出的建议和匹配数，空列表不占位", () => {
  assert.equal(render(RelaxationBanner, { options: [] }), "");
  const html = render(RelaxationBanner, { options: [option], disabled: true });
  assert.match(html, /<button[^>]+disabled/);
  assert.match(html, /不限静音 · 12 款/);
  assert.match(html, /仍保留 500 元上限/);
  let applied;
  const banner = RelaxationBanner({
    options: [option],
    onApply: (item) => (applied = item),
  });
  banner.props.children[0].props.onClick();
  assert.equal(applied, option);
});

// 用真实网格入口和按钮回调检查三种数据来源，仅替换上下文和无关子树。
function findBanner(node) {
  if (!isValidElement(node)) return;
  if (node.type === RelaxationBanner) return RelaxationBanner(node.props);
  for (const child of Children.toArray(node.props.children)) {
    const banner = findBanner(child);
    if (banner) return banner;
  }
}

function zeroMatch(path, voice = {}, options = [option]) {
  const criteria = { quiet: true, maxFen: 50000 };
  const task = { category: "keyboard", c: criteria, query: "K" };
  const previewing = path === "voice";
  const list = {
    total: 0,
    criteria,
    relaxationOptions: path === "agent" || path === "confirmed" ? [] : options,
  };
  const suggestions = { criteria, query: task.query, options: [option] };
  const changes = [];
  const { CatalogGrid } = component("features/catalog/CatalogGrid", {
    "../../app/store": {
      useTask: () => ({
        task,
        criteria,
        list,
        features: {},
        previewing,
        browseReady: !previewing,
        relaxationOptions: optionsForResult(
          task,
          list,
          previewing,
          path === "manual" ? undefined : suggestions,
        ),
        manual: (patch) => changes.push(patch),
      }),
      useVoice: () => ({ voiceActive: previewing, voice }),
      useView: () => ({ view: {} }),
    },
    "./RelaxationBanner": { RelaxationBanner },
    "./ProductCard": {},
    "./FilterRail": {},
    "./ActiveFilterChips": {},
    "../compare/CompareMatrix": {},
  });
  return { banner: findBanner(CatalogGrid()), changes };
}

for (const path of ["manual", "voice", "confirmed", "agent"]) {
  test("零匹配点击放宽仅清除静音，保留预算 · " + path, () => {
    const { banner, changes } = zeroMatch(path, {
      phase: "listening",
      previewFinal: true,
    });
    assert.deepEqual(changes, []);
    const [button] = banner.props.children;
    assert.equal(button.props.disabled, false);
    button.props.onClick();
    assert.deepEqual(changes, [{ quiet: null }]);
  });
}
test("语音中间帧与缺建议帧不借用导购选项，收尾时禁用点击", () => {
  assert.equal(zeroMatch("voice", { previewFinal: false }).banner, undefined);
  assert.equal(
    zeroMatch("voice", { previewFinal: true }, []).banner,
    undefined,
  );
  const { banner } = zeroMatch("voice", {
    previewFinal: true,
    phase: "finishing",
  });
  assert.equal(banner.props.children[0].props.disabled, true);
});

test("AgentTraceStrip 初始折叠，核验的证据与版本去重，不展示上轮内容", (t) => {
  t.after(traceStore.reset);
  assert.equal(render(AgentTraceStrip), "");
  traceStore.consume({ type: "RUN_STARTED", runId: "one" });
  traceStore.consume({ type: "STEP_STARTED", stepName: "核对价格" });
  traceStore.consume({ type: "STEP_FINISHED", stepName: "核对价格" });
  traceStore.consume({
    type: "CUSTOM",
    name: "trace.step",
    value: {
      stepId: "A",
      name: "核对价格",
      status: "completed",
      durationMs: 31,
      detail: "报价 <已核对>",
      evidenceIds: ["p1", "p2"],
    },
  });
  traceStore.consume({
    type: "CUSTOM",
    name: "evidence.refs",
    value: { refs: [{ passageId: "p1" }] },
  });
  traceStore.consume({
    type: "CUSTOM",
    name: "ui.patch",
    value: { items: [{ versionId: "v1" }, { versionId: "v1" }] },
  });
  traceStore.consume({ type: "RUN_FINISHED" });
  assert.deepEqual(
    traceStore.getSnapshot().steps.map((step) => step.stepId),
    ["A"],
  );
  const html = render(AgentTraceStrip);
  assert.match(html, /<details/);
  assert.doesNotMatch(html, /<details[^>]+open/);
  assert.match(html, /核对价格/);
  assert.match(html, /31 ms/);
  assert.match(html, /报价 &lt;已核对&gt;/);
  assert.match(html, /已核对 2 条证据 · 1 个版本/);
  traceStore.consume({ type: "RUN_STARTED", runId: "two" });
  assert.doesNotMatch(render(AgentTraceStrip), /核对价格/);
});

test("轨迹按步骤计时，保留降级与拒绝状态，故障收尾和内存有界", () => {
  let time = 0;
  const trace = createTraceStore(() => time);
  const read = trace.getSnapshot;
  trace.consume({ type: "RUN_STARTED" });
  trace.consume({ type: "STEP_STARTED", stepName: "检索" });
  time = 18;
  trace.consume({ type: "STEP_FINISHED", stepName: "检索" });
  trace.consume({ type: "STEP_STARTED", stepName: "检索" });
  assert.equal(read().steps[0].durationMs, 18);
  assert.notEqual(read().steps[0].stepId, read().steps[1].stepId);
  for (const status of ["degraded", "rejected"]) {
    trace.consume({
      type: "CUSTOM",
      name: "trace.step",
      value: { stepId: status, status },
    });
    assert.equal(read().steps.at(-1).status, status);
  }
  for (let i = 0; i < 40; i++)
    trace.consume({ type: "STEP_STARTED", stepName: "重试" });
  time = 44;
  trace.consume({ type: "RUN_ERROR" });
  assert.equal(read().steps.length, 24);
  assert.equal(read().status, "error");
  assert.equal(read().steps.at(-1).status, "error");
  assert.equal(read().durationMs, 44);
});

const meta = {
  requestId: "request-1",
  criteriaRevision: 3,
  viewActionRevision: 2,
};
const body = { ...meta, turnId: "turn-1" };

test("普通请求和语音预览流的 X-Request-Id 等于实际发送的请求编号", async (t) => {
  const requests = [];
  t.mock.method(globalThis, "fetch", async (url, init) => {
    requests.push([
      new Headers(init.headers).get("X-Request-Id"),
      JSON.parse(init.body).requestId,
    ]);
    return url.endsWith("stream")
      ? new Response("event: done\n\n")
      : Response.json(meta);
  });
  await api(() => meta)("catalog/browse", {});
  await postStream(
    "catalog/preview/stream",
    {},
    meta,
    new AbortController().signal,
    assert.fail,
  );
  assert.deepEqual(requests, Array(2).fill([meta.requestId, meta.requestId]));
});

test("真实 SSE 分帧兼容 CRLF 和分包，断流后按 id 去重，保留请求与追踪上下文", async (t) => {
  const cursors = [],
    received = [];
  const frame = (id, event) =>
    "id: " + id + "\r\ndata: " + JSON.stringify(event) + "\r\n\r\n";
  const delta = frame(2, { type: "CUSTOM", name: "text.delta", value: "一段" });
  t.mock.method(globalThis, "fetch", async (_, init) => {
    const request = JSON.parse(init.body);
    assert.equal(new Headers(init.headers).get("X-Request-Id"), meta.requestId);
    assert.equal(request.requestId, meta.requestId);
    assert.equal(request.turnId, body.turnId);
    cursors.push(request.cursor);
    const data =
      cursors.length === 1
        ? ": ping\r\n\r\n" + frame(1, { type: "RUN_STARTED" }) + delta
        : delta +
          frame(3, {
            type: "CUSTOM",
            name: "trace.step",
            value: { stepId: "x", status: "completed" },
          }) +
          frame(4, {
            type: "CUSTOM",
            name: "relaxation.options",
            value: { options: [option] },
          }) +
          frame(5, {
            type: "RUN_FINISHED",
            result: { memoryLedger: { schemaVersion: 1 } },
          });
    const bytes = new TextEncoder().encode(data);
    return new Response(
      new ReadableStream({
        start(controller) {
          for (const byte of bytes) controller.enqueue(Uint8Array.of(byte));
          controller.close();
        },
      }),
    );
  });
  await new Promise((resolve, reject) =>
    stream(
      body,
      new AbortController().signal,
      () => true,
      assert.fail,
      (event) => received.push(event),
      reject,
      resolve,
    ),
  );
  assert.deepEqual(cursors, [0, 2]);
  assert.equal(transientStore.cursor.getSnapshot(), 5);
  assert.equal(traceStore.getSnapshot().steps[0].status, "finished");
  assert.deepEqual(received, [
    { name: "text.delta", value: "一段" },
    { name: "relaxation.options", value: [option] },
    { name: "memory.ledger", value: { schemaVersion: 1 } },
  ]);
});

test("读取响应时网络报错，关闭失败不产生未处理的 Promise 拒绝", async (t) => {
  let attempts = 0;
  t.mock.method(globalThis, "fetch", async () => {
    if (++attempts === 1)
      return new Response(
        new ReadableStream({
          start(controller) {
            setTimeout(() => controller.error(new TypeError("连接中断")), 1);
          },
        }),
      );
    return new Response('id: 1\ndata: {"type":"RUN_FINISHED"}\n\n');
  });
  await new Promise((resolve, reject) =>
    stream(
      body,
      new AbortController().signal,
      () => true,
      assert.fail,
      assert.fail,
      reject,
      resolve,
    ),
  );
  assert.equal(attempts, 2);
  assert.equal(traceStore.getSnapshot().status, "finished");
});

test("底层读取挂起时取消立即释放 reader，既不告警也不重连", async (t) => {
  const controller = new AbortController();
  const ready = Promise.withResolvers();
  const cancelled = Promise.withResolvers();
  const fetch = t.mock.method(
    globalThis,
    "fetch",
    async () =>
      new Response(
        new ReadableStream({
          start(stream) {
            stream.enqueue(
              new TextEncoder().encode('data: {"type":"STEP_STARTED"}\n\n'),
            );
          },
          cancel() {
            cancelled.resolve();
          },
        }),
      ),
  );
  stream(
    body,
    controller.signal,
    () => true,
    ready.resolve,
    assert.fail,
    assert.fail,
    assert.fail,
  );
  await ready.promise;
  controller.abort();
  await cancelled.promise;
  assert.equal(fetch.mock.callCount(), 1);
});

function network(t) {
  t.mock.timers.enable({ apis: ["setTimeout"] });
  t.mock.method(Math, "random", () => 0.5);
  const abort = new AbortController();
  const attempts = [],
    warnings = [];
  let stops = 0;
  stream(
    body,
    abort.signal,
    () => true,
    assert.fail,
    assert.fail,
    (warning) => warnings.push(warning),
    () => stops++,
    ({ cursor }, signal) => ({
      subscribe(observer) {
        attempts.push({ cursor, observer, signal });
        return { unsubscribe() {} };
      },
    }),
  );
  return { abort, attempts, warnings, stops: () => stops };
}

test("网络故障指数退避，游标包含过期事件，达到上限后只报告一次", (t) => {
  const run = network(t);
  const { attempts } = run;
  attempts[0].observer.next({
    type: "CUSTOM",
    name: "text.delta",
    criteriaRevision: 2,
    value: "已过期",
  });
  for (const delay of [250, 500, 1000]) {
    const index = attempts.length;
    attempts.at(-1).observer.error(new TypeError("网络中断"));
    assert.equal(attempts.at(-1).signal.aborted, true);
    t.mock.timers.tick(delay - 1);
    assert.equal(attempts.length, index);
    t.mock.timers.tick(1);
    assert.equal(attempts.length, index + 1);
    assert.equal(attempts.at(-1).cursor, 1);
  }
  attempts.at(-1).observer.error(new TypeError("持续断线"));
  t.mock.timers.tick(6000);
  assert.equal(attempts.length, 4);
  assert.equal(run.stops(), 1);
  assert.equal(run.warnings.length, 1);
});

test("退避期间取消不再重连，迟到的旧流不能更新下一轮", (t) => {
  const run = network(t);
  const { observer } = run.attempts[0];
  observer.error(new TypeError("网络中断"));
  run.abort.abort();
  observer.next({ type: "RUN_FINISHED" });
  t.mock.timers.tick(10000);
  assert.equal(run.attempts.length, 1);
  assert.equal(run.stops(), 0);
  assert.deepEqual(run.warnings, []);
  assert.equal(traceStore.getSnapshot(), null);
});

test("RUM 环形缓冲按时间读出，CLS 按会话窗口，INP 按交互，长任务按 >50ms", () => {
  const rum = createRum(3);
  const sample = (entryType, startTime, duration, fields) =>
    rum.record({ entryType, startTime, duration, ...fields });
  sample("largest-contentful-paint", 12, 0);
  sample("layout-shift", 20, 0, { value: 0.125 });
  sample("layout-shift", 30, 0, { value: 0.125 });
  sample("layout-shift", 40, 0, { value: 1, hadRecentInput: true });
  sample("layout-shift", 1100, 0, { value: 0.2 });
  sample("event", 1200, 52, { interactionId: 1 });
  sample("event", 1230, 30, { interactionId: 1 });
  sample("longtask", 1300, 50);
  sample("longtask", 1400, 51);
  sample("longtask", 1500, 80);
  const { entries, lcp, inp, cls, longTasks } = rum.getSnapshot();
  assert.deepEqual(
    { lcp, inp, cls, longTasks },
    { lcp: 12, inp: 52, cls: 0.25, longTasks: 2 },
  );
  assert.deepEqual(
    entries.map((entry) => entry.startTime),
    [1200, 1400, 1500],
  );
  entries[0].value = -1;
  assert.equal(rum.getSnapshot().entries[0].value, 52);
});
