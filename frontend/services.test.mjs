import assert from "node:assert/strict";
import { test } from "node:test";
import * as api from "./src/services/api.ts";
import { stream } from "./src/services/agui.ts";

const meta = { requestId: "r1", criteriaRevision: 4, viewActionRevision: 7 };
const post = api.api(() => meta);

test("JSON、预览流和功能开关保留 HTTP 状态、服务端消息与错误码", async (t) => {
  t.mock.method(globalThis, "fetch", async () =>
    Response.json({ detail: "轮次冲突", code: "conflict" }, { status: 422 }),
  );
  for (const request of [
    () => post("catalog/browse", {}),
    () =>
      api.postStream(
        "preview",
        {},
        meta,
        new AbortController().signal,
        assert.fail,
      ),
    api.features,
  ]) {
    await assert.rejects(request, (error) => {
      assert.ok(error instanceof api.ApiError);
      assert.equal(error.status, 422);
      assert.equal(error.message, "轮次冲突");
      assert.equal(error.code, "conflict");
      return true;
    });
  }
  fetch.mock.mockImplementation(
    async () => new Response("维护中", { status: 503 }),
  );
  await assert.rejects(post("catalog/browse", {}), {
    status: 503,
    message: "维护中",
  });
});

test("JSON 请求超时会中止挂起的 fetch，调用方也能提前取消", async (t) => {
  const signals = [];
  t.mock.method(
    globalThis,
    "fetch",
    (_, { signal }) =>
      new Promise((_, reject) => {
        signals.push(signal);
        signal.addEventListener("abort", () => reject(signal.reason), {
          once: true,
        });
      }),
  );
  const controller = new AbortController();
  await assert.rejects(post("slow", {}, controller.signal, 10), {
    code: "TIMEOUT",
  });
  assert.equal(signals[0].aborted, true);
  assert.equal(controller.signal.aborted, false);
  const pending = post("slow", {}, controller.signal);
  controller.abort();
  await assert.rejects(pending, { name: "AbortError" });
  assert.equal(signals[1].aborted, true);
});

test("预览流拒绝损坏的 JSON 和缺失信封字段，关闭错误不掩盖原结果", async (t) => {
  let frame,
    cancelled = 0;
  t.mock.method(
    globalThis,
    "fetch",
    async () =>
      new Response(
        new ReadableStream({
          start(controller) {
            controller.enqueue(new TextEncoder().encode(frame + "\n\n"));
          },
          cancel() {
            cancelled++;
            throw new TypeError("already closed");
          },
        }),
      ),
  );
  const read = () =>
    api.postStream(
      "preview",
      {},
      meta,
      new AbortController().signal,
      assert.fail,
    );
  frame = "event: snapshot\ndata: {";
  await assert.rejects(read, /格式/);
  for (const field of Object.keys(meta)) {
    frame =
      "event: snapshot\ndata: " +
      JSON.stringify({ ...meta, [field]: undefined });
    await assert.rejects(read, /版本/);
  }
  frame = "event: done";
  await read();
  assert.equal(cancelled, 5);
});

const evidence = { summary: "已审核摘要", claimIds: ["C1"] };

test("知识出处兼容旧卡和正文，错误类型不写入缓存", async () => {
  const read = (card) =>
    api.getKnowledgeReference("body", "detail", {
      fetcher: async () => Response.json(card),
    });
  for (const body of [null, 1, [], {}]) {
    await assert.rejects(read({ ...evidence, body }), /知识出处格式错误/);
  }
  const detail = { ...evidence, body: "仅限相同测量距离。" };
  assert.deepEqual(await read(detail), detail);
  assert.deepEqual(await read(evidence), detail);
  assert.deepEqual(
    await api.getKnowledgeReference("body", "legacy", {
      fetcher: async () => Response.json(evidence),
    }),
    evidence,
  );
});

test("同一知识出处共享请求和短期缓存，聚焦强制刷新也只请求一次，到期重查", async (t) => {
  t.mock.timers.enable({ apis: ["Date"], now: 1000 });
  let calls = 0;
  const fetcher = async (url) => {
    assert.equal(
      url,
      "/api/v1/knowledge/reference?sourceId=A%26B&passageId=p1",
    );
    return Response.json({ ...evidence, summary: String(++calls) });
  };
  const read = (force = false) =>
    api.getKnowledgeReference("A&B", "p1", { fetcher, force });
  const [a, b] = await Promise.all([read(), read()]);
  assert.deepEqual(a, b);
  assert.equal(a.summary, "1");
  assert.deepEqual(await read(), a);
  const [c, d] = await Promise.all([read(true), read(true)]);
  assert.deepEqual(c, d);
  assert.equal(c.summary, "2");
  assert.deepEqual(await read(), c);
  t.mock.timers.tick(10_001);
  assert.equal((await read()).summary, "3");
  assert.equal(calls, 3);
});

test("出处撤销立即淘汰旧摘要，网络错误可区分且不缓存", async () => {
  const responses = [
    Response.json(evidence),
    new Response(null, { status: 404 }),
    new TypeError("offline"),
    new Response(null, { status: 503 }),
    Response.json(evidence),
  ];
  const fetcher = async () => {
    const next = responses.shift();
    if (next instanceof Error) throw next;
    return next;
  };
  const read = (force = false) =>
    api.getKnowledgeReference("s", "revoked", { force, fetcher });
  assert.deepEqual(await read(), evidence);
  assert.equal(await read(true), null);
  await assert.rejects(read(), /offline/);
  assert.equal(await read(), null);
  assert.deepEqual(await read(), evidence);
});

test("共享出处请求独立响应每个调用方的取消，最后一个退出才中止底层请求", async () => {
  const requests = [];
  const fetcher = (_, { signal }) =>
    new Promise((resolve, reject) => {
      requests.push({ signal, resolve });
      signal.addEventListener("abort", () => reject(signal.reason), {
        once: true,
      });
    });
  const read = (signal, passageId = "a") =>
    api.getKnowledgeReference("shared", passageId, { signal, fetcher });
  const first = new AbortController();
  const a = read(first.signal);
  const b = read();
  first.abort();
  await assert.rejects(a, { name: "AbortError" });
  assert.equal(requests.length, 1);
  assert.equal(requests[0].signal.aborted, false);
  requests[0].resolve(Response.json(evidence));
  assert.deepEqual(await b, evidence);
  const last = new AbortController();
  const c = read(last.signal, "b");
  last.abort();
  await assert.rejects(c, { name: "AbortError" });
  assert.equal(requests[1].signal.aborted, true);
  await assert.rejects(read(last.signal, "c"), { name: "AbortError" });
  assert.equal(requests.length, 2);
});

function probe({
  controller = new AbortController(),
  current = () => true,
  runStream,
} = {}) {
  const attempts = [],
    events = [],
    steps = [],
    warnings = [];
  let stopped = 0;
  const runner = (body, signal) => ({
    subscribe(observer) {
      const attempt = { body, signal, observer, unsubscribed: 0 };
      attempts.push(attempt);
      return { unsubscribe: () => attempt.unsubscribed++ };
    },
  });
  stream(
    { ...meta, turnId: "turn" },
    controller.signal,
    current,
    (text) => steps.push(text),
    (event) => events.push(event),
    (text) => warnings.push(text),
    () => stopped++,
    runStream ?? runner,
  );
  return {
    attempts,
    controller,
    events,
    steps,
    warnings,
    stopped: () => stopped,
  };
}

const custom = (name, value) => ({ type: "CUSTOM", ...meta, name, value });

test("AG-UI 默认适配器离线解析 SSE，按事件数续读后遇到 HTTP 422 停止", async (t) => {
  const cursors = [],
    events = [],
    warnings = [];
  t.mock.method(globalThis, "fetch", async (url, options) => {
    assert.equal(url, "/api/v1/ag-ui/run");
    cursors.push(JSON.parse(options.body).cursor);
    if (cursors.length > 1)
      return Response.json({ detail: "轮次冲突" }, { status: 422 });
    const event = custom("text.delta", "第一段");
    return new Response(`: ping\n\nid: 1\ndata: ${JSON.stringify(event)}\n\n`, {
      headers: { "Content-Type": "text/event-stream" },
    });
  });
  await new Promise((resolve) => {
    stream(
      { ...meta, turnId: "turn" },
      new AbortController().signal,
      () => true,
      assert.fail,
      (event) => events.push(event),
      (message) => warnings.push(message),
      resolve,
    );
  });
  assert.deepEqual(cursors, [0, 1]);
  assert.deepEqual(events, [{ name: "text.delta", value: "第一段" }]);
  assert.equal(warnings.length, 1);
});

test("AG-UI 筛选补丁与操作提议必须同时携带两项修订号", () => {
  const run = probe();
  const { next } = run.attempts[0].observer;
  for (const event of [
    custom("ui.patch", { items: [], criteria: {} }),
    custom("ui.propose", { action: "select", versionId: "K01" }),
  ]) {
    for (const field of ["criteriaRevision", "viewActionRevision"]) {
      const incomplete = { ...event };
      delete incomplete[field];
      next(incomplete);
    }
  }
  next({ type: "RUN_FINISHED" });
  assert.deepEqual(run.events, []);
});

test("AG-UI 按名称分派业务事件，步骤有默认说明，结束时释放订阅", () => {
  const run = probe();
  const [attempt] = run.attempts;
  const { next, complete } = attempt.observer;
  for (const stepName of ["QueryAgent", "RAGAgent", "Other"])
    next({ type: "STEP_STARTED", stepName });
  assert.deepEqual(run.steps, [
    "正在核查全库与官方标价…",
    "正在检索已审核知识库…",
    "正在处理导购请求…",
  ]);
  const expected = [
    { name: "ui.patch", value: { items: [], criteria: {} } },
    { name: "ui.propose", value: { action: "replace", versionId: "K01" } },
    {
      name: "evidence.refs",
      value: { refs: [{ sourceId: "s", passageId: "p", summary: "摘要" }] },
    },
    { name: "text.delta", value: "结论" },
    { name: "clarify", value: "endpoint" },
  ];
  for (const { name, value } of expected) next(custom(name, value));
  next(custom("run.end", { status: "ok" }));
  next(custom("text.delta", null));
  next(custom("evidence.refs", { refs: [null] }));
  next({ type: "RUN_FINISHED" });
  complete();
  assert.deepEqual(run.events, expected);
  assert.equal(run.stopped(), 1);
  assert.equal(attempt.unsubscribed, 1);
  assert.equal(run.attempts.length, 1);
});

test("AG-UI 双修订号分别过滤，游标含被丢弃的帧，断流只续读一次", () => {
  const run = probe();
  const [first] = run.attempts;
  assert.equal(first.body.cursor, 0);
  first.observer.next({ type: "RUN_STARTED" });
  first.observer.next({
    ...custom("text.delta", "旧条件"),
    criteriaRevision: 3,
  });
  first.observer.next({
    ...custom("text.delta", "已换位"),
    viewActionRevision: 6,
  });
  first.observer.next(custom("text.delta", "有效"));
  first.observer.error(Object.assign(new Error("故障"), { status: 503 }));
  assert.equal(first.unsubscribed, 1);
  assert.equal(first.signal.aborted, true);
  const second = run.attempts[1];
  assert.deepEqual(second.body, { ...first.body, cursor: 4 });
  first.observer.next(custom("text.delta", "迟到"));
  second.observer.next({
    type: "CUSTOM",
    name: "evidence.refs",
    value: { refs: [] },
  });
  second.observer.complete();
  assert.equal(run.attempts.length, 2);
  assert.equal(second.unsubscribed, 1);
  assert.equal(run.warnings.length, 1);
  assert.equal(run.stopped(), 1);
  assert.deepEqual(run.events, [
    { name: "text.delta", value: "有效" },
    { name: "evidence.refs", value: { refs: [] } },
  ]);
});

test("AG-UI 遇到 4xx 或运行错误立即停止，不重连", () => {
  for (const status of [400, 422, 429]) {
    const run = probe();
    run.attempts[0].observer.error(Object.assign(new Error(), { status }));
    assert.equal(run.attempts.length, 1);
    assert.equal(run.attempts[0].unsubscribed, 1);
    assert.equal(run.stopped(), 1);
    assert.equal(run.warnings.length, 1);
  }
  const run = probe();
  run.attempts[0].observer.next({ type: "RUN_ERROR", message: "核验失败" });
  run.attempts[0].observer.complete();
  assert.deepEqual(run.warnings, ["核验失败"]);
  assert.equal(run.attempts.length, 1);
  assert.equal(run.stopped(), 1);
});

test("AG-UI 中止或轮次失效后取消订阅，丢弃后续事件且不续读", () => {
  for (const abort of [true, false]) {
    let current = true;
    const run = probe({ current: () => current });
    const [attempt] = run.attempts;
    if (abort) {
      run.controller.abort();
      assert.equal(attempt.unsubscribed, 1);
    } else current = false;
    attempt.observer.next(custom("text.delta", "旧轮次"));
    attempt.observer.error(new Error("late"));
    assert.equal(attempt.unsubscribed, 1);
    assert.equal(attempt.signal.aborted, true);
    assert.equal(run.attempts.length, 1);
    assert.deepEqual(run.events, []);
    assert.deepEqual(run.warnings, []);
    assert.equal(run.stopped(), 0);
  }
  const controller = new AbortController();
  controller.abort();
  assert.equal(probe({ controller }).attempts.length, 0);
});

test("AG-UI 同步完成或断流时也会释放每次订阅", () => {
  const closed = [];
  const run = probe({
    runStream: ({ cursor }) => ({
      subscribe({ next, complete }) {
        next({ type: cursor === 0 ? "RUN_STARTED" : "RUN_FINISHED" });
        complete();
        return { unsubscribe: () => closed.push(cursor) };
      },
    }),
  });
  assert.deepEqual(closed.sort(), [0, 1]);
  assert.equal(run.stopped(), 1);
  assert.deepEqual(run.warnings, []);
});
