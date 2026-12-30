// node frontend/bench_perf.mjs [--realtime]，CHROME_PATH 可指定 Chromium 可执行文件。
// 默认按 10 Hz 运行。音频、识别和目录使用固定输入，不读真实麦克风。
import assert from "node:assert/strict";
import { spawn } from "node:child_process";
import { once } from "node:events";
import { existsSync } from "node:fs";
import { mkdtemp, readFile, rm } from "node:fs/promises";
import { dirname, join } from "node:path";
import { setTimeout as sleep } from "node:timers/promises";
import { build, preview } from "vite";
import { cpus, release } from "node:os";

const root = import.meta.dirname;
const realtime = !process.argv.includes("--fast");
const components = [
  "CatalogGrid",
  "CompareMatrix",
  "DetailDrawer",
  "VoiceTrack",
];

// 只在基准进程给真实组件增加无 DOM 的 Profiler，生产构建和源码保持原样。
const profile = {
  name: "keymind-profiler",
  enforce: "pre",
  transform(code, id) {
    if (id.endsWith("/app/store.tsx")) {
      // 对照组让工作台订阅相同电平，使四个上下文随每次更新重新发布。
      return `import { useSyncExternalStore as subscribeMeter } from "react";
        ${code.replace(
          "function useWorkspace(features: FeatureFlags) {",
          `$&
          const { meter } = transientStore;
          subscribeMeter(meter.subscribe, window.bench.coupled ? meter.getSnapshot : () => null);`,
        )}`;
    }
    if (!id.endsWith(".tsx")) return;
    const name = components.find((n) => code.includes("function " + n + "("));
    if (!name) return;
    return `import { Profiler } from "react";
      ${code.replace("function " + name + "(", "function Inner" + name + "(")}
      ${name === "VoiceTrack" ? "" : "export"} function ${name}(props) {
        return <Profiler id="${name}" onRender={window.bench.commit}>
          <Inner${name} {...props}/>
        </Profiler>;
      }`;
  },
};

// 在独立的新浏览器配置中运行。只替换外设和网络边界，沿用真实 SpeechAdapter。
function fixtures() {
  localStorage.clear();
  const bench = (window.bench = {
    coupled: location.search.includes("coupled=1"),
    commits: {},
    sent: 0,
    commit(id) {
      bench.commits[id] = (bench.commits[id] ?? 0) + 1;
    },
    async until(test) {
      const start = performance.now();
      while (!test()) {
        if (performance.now() - start > 15000) throw Error("等待超时 " + test);
        await new Promise(requestAnimationFrame);
      }
    },
  });
  const items = Array.from({ length: 12 }, (_, i) => ({
    versionId: "K" + String(i + 1).padStart(2, "0"),
    name: "测试键盘 " + (i + 1),
    category: "keyboard",
    layout: "75%",
    subtotalFen: 21000 + i * 100,
    priceFen: 21000 + i * 100,
    simulated: true,
  }));
  const fetch = window.fetch;
  window.fetch = async (path, opts) => {
    if (!String(path).startsWith("/api/v1/")) return fetch(path, opts);
    if (path.endsWith("features"))
      return Response.json({ voice: true, simulatedCatalog: true });
    const body = JSON.parse(opts.body);
    if (new Headers(opts.headers).get("X-Request-Id") !== body.requestId)
      throw Error("requestId 不一致");
    if (path.endsWith("voice/ticket"))
      return Response.json({ ticket: "bench" });
    if (path.endsWith("catalog/preview")) {
      body.voiceAction = {
        kind: "compare",
        actionKey: "K01:K02",
        result: {
          items: items.slice(0, 2),
          difference: { priceFen: 100, dba: null },
        },
      };
    }
    const rows = body.versionIds
      ? body.versionIds.map((id) => items.find((item) => item.versionId === id))
      : items.filter((item) => item.versionId.includes(body.query || ""));
    return Response.json({
      ...body,
      items: rows,
      total: rows.length,
      catalogSize: items.length,
    });
  };
  navigator.mediaDevices.getUserMedia = async () => ({ getTracks: () => [] });
  window.AudioContext = class {
    audioWorklet = { addModule() {} };
    createMediaStreamSource() {
      return { connect() {} };
    }
    close() {}
  };
  window.AudioWorkletNode = class {
    port = (bench.port = {});
    connect() {}
  };
  window.WebSocket = class {
    readyState = 1;
    bufferedAmount = 0;
    constructor() {
      bench.socket = this;
      queueMicrotask(() => this.onopen());
    }
    send(data) {
      if (data instanceof ArrayBuffer) bench.sent++;
      else if (data.includes('"bench"'))
        this.onmessage({ data: '{"type":"ready"}' });
    }
    close() {}
  };
}

async function browse() {
  const { until } = bench;
  const cards = () => document.querySelectorAll(".product-card");
  await until(() => cards().length === 12);
  const input = document.querySelector(".search-box input");
  const set = Object.getOwnPropertyDescriptor(
    HTMLInputElement.prototype,
    "value",
  ).set;
  const search = (value) => {
    set.call(input, value);
    input.dispatchEvent(new Event("input", { bubbles: true }));
  };
  const start = performance.now();
  const initial = window.__KEYMIND_RUM__.getSnapshot();
  bench.commits = {};
  search("K03");
  await until(() => cards().length === 1 && cards()[0].dataset.id === "K03");
  search("K03x");
  await until(() => document.querySelector("main .empty"));
  document.querySelector("main .empty button").click();
  await until(() => !input.value && cards().length === 12);
  for (const index of [2, 0]) {
    const pick = cards()[index].querySelector(".card-detail button");
    pick.click();
    await until(() => pick.getAttribute("aria-pressed") === "true");
  }
  document.querySelector(".head-compare").click();
  await until(
    () =>
      Array.from(
        document.querySelectorAll("main .pair-item"),
        (el) => el.dataset.version,
      ).join() === "K03,K01",
  );
  const mic = document.querySelector('[aria-label="语音筛选"]');
  const { left, top, width, height } = mic.getBoundingClientRect();
  return {
    durationMs: performance.now() - start,
    commits: bench.commits,
    longTasks:
      window.__KEYMIND_RUM__.getSnapshot().longTasks - initial.longTasks,
    mic: { x: left + width / 2, y: top + height / 2 },
  };
}

async function measure(realtime) {
  const frame = () => new Promise(requestAnimationFrame);
  await bench.until(() =>
    document.querySelector('.voice-popover[data-phase="listening"]'),
  );
  await document.fonts.ready;
  await frame();
  await frame();
  const box = (selector) =>
    document.querySelector(selector).getBoundingClientRect();
  const hud = ".voice-popover";
  const card = ".voice-compare-card";
  const before = box(hud);
  bench.socket.onmessage({
    data: JSON.stringify({
      type: "final",
      text: "对比第一和第二款",
      segmentId: 0,
      revision: 1,
      isFinal: true,
    }),
  });
  await bench.until(
    () => document.querySelectorAll(".voice-compare-item").length === 2,
  );
  await frame();
  const baseline = box(card);
  if (
    baseline.bottom > before.top ||
    baseline.left !== before.left ||
    baseline.width !== before.width
  )
    throw Error("语音卡片未对齐");
  const pair = () =>
    Array.from(
      document.querySelectorAll("main .pair-item"),
      (el) => el.dataset.version,
    ).join();
  if (pair() !== "K03,K01") throw Error("录音时手选对比未挂载");
  const rum = window.__KEYMIND_RUM__;
  const initial = rum.getSnapshot();
  const samples = [];
  bench.commits = {};
  let driftPx = 0,
    cardDriftPx = 0,
    meterCommits = 0;
  const start = performance.now();
  for (let i = 0; i < 100; i++) {
    if (realtime)
      await new Promise((resolve) =>
        setTimeout(resolve, start + (i + 1) * 100 - performance.now()),
      );
    const sent = performance.now();
    const previous = bench.commits.VoiceTrack ?? 0;
    bench.port.onmessage({
      data: {
        level: ((i % 19) + 1) / 20,
        onset: i % 7 === 0,
        pcm: new Int16Array(1600),
      },
    });
    // 外部订阅在微任务内提交。与 100 ms 的波形滚动计时器分开计数。
    await Promise.resolve();
    meterCommits += (bench.commits.VoiceTrack ?? 0) - previous;
    await frame();
    samples.push(performance.now() - sent);
    const now = box(hud),
      overlay = box(card);
    for (const key of ["top", "left", "right", "bottom"]) {
      driftPx = Math.max(driftPx, Math.abs(now[key] - before[key]));
      cardDriftPx = Math.max(
        cardDriftPx,
        Math.abs(overlay[key] - baseline[key]),
      );
    }
  }
  await frame();
  samples.sort((a, b) => a - b);
  const { longTasks, inp, lcp, cls } = rum.getSnapshot();
  return {
    ticks: bench.sent,
    durationMs: performance.now() - start,
    commits: bench.commits,
    meterCommits,
    handpicked: pair(),
    driftPx,
    cardDriftPx,
    longTasks: longTasks - initial.longTasks,
    frameP95Ms: samples[94],
    frameMaxMs: samples.at(-1),
    page: { inpMs: inp, lcpMs: lcp, cls },
  };
}

// Node 24 自带 WebSocket。使用独立配置和随机回环端口，避免附到已有的个人浏览器。
async function connect(directory, process) {
  const portFile = join(directory, "DevToolsActivePort");
  for (let i = 0; !existsSync(portFile); i++) {
    if (process.exitCode !== null || i > 200)
      throw Error("无法启动无头 Chrome");
    await sleep(50);
  }
  const port = (await readFile(portFile, "utf8")).split("\n")[0].trim();
  const tabs = await (
    await fetch("http://127.0.0.1:" + port + "/json/list")
  ).json();
  const socket = new WebSocket(
    tabs.find((t) => t.type === "page").webSocketDebuggerUrl,
  );
  await once(socket, "open");
  let sequence = 0;
  const pending = new Map();
  let heapHeader = "";
  socket.onmessage = ({ data }) => {
    const { id, result, error, method, params } = JSON.parse(data);
    // 只读取快照头里的汇总数，不把浏览器堆中的原始对象和字符串写入报告。
    if (method === "HeapProfiler.addHeapSnapshotChunk") {
      if (heapHeader.length < 65536)
        heapHeader += params.chunk.slice(0, 65536 - heapHeader.length);
      return;
    }
    if (!pending.has(id)) return;
    const { resolve, reject } = pending.get(id);
    pending.delete(id);
    if (error || result.exceptionDetails)
      reject(
        Error(
          error?.message ??
            result.exceptionDetails.exception?.description ??
            "页面执行失败",
        ),
      );
    else resolve(result);
  };
  return async function send(method, params = {}) {
    if (method === "HeapProfiler.takeHeapSnapshot") heapHeader = "";
    const job = Promise.withResolvers();
    const id = ++sequence;
    pending.set(id, job);
    socket.send(JSON.stringify({ method, params, id }));
    const timeout = setTimeout(
      () => job.reject(Error(method + " 超时")),
      30000,
    );
    try {
      const response = await job.promise;
      if (method !== "HeapProfiler.takeHeapSnapshot") return response;
      const nodes = Number(/"node_count"\s*:\s*(\d+)/.exec(heapHeader)?.[1]);
      const edges = Number(/"edge_count"\s*:\s*(\d+)/.exec(heapHeader)?.[1]);
      assert.ok(nodes > 0 && edges > 0, "堆快照缺少节点或边计数");
      return { nodes, edges };
    } finally {
      clearTimeout(timeout);
      pending.delete(id);
    }
  };
}

async function run(send, url, width, mode) {
  const evaluate = async (expression) =>
    (
      await send("Runtime.evaluate", {
        expression,
        awaitPromise: true,
        returnByValue: true,
      })
    ).result.value;
  await send("Emulation.setDeviceMetricsOverride", {
    width,
    height: 860,
    deviceScaleFactor: 1,
    mobile: width < 500,
  });
  await send("Page.navigate", { url });
  for (
    let i = 0;
    !(await evaluate(
      "!!window.bench && location.href === " + JSON.stringify(url),
    ));
    i++
  ) {
    if (i > 100) throw Error("工作台加载超时");
    await sleep(50);
  }
  const { mic, ...catalog } = await evaluate(`(${browse})()`);
  if (mode !== "dist")
    for (const name of components.slice(0, 3))
      assert.ok(catalog.commits[name] > 0, name + " 未参与目录渲染");
  // 使用可信的鼠标事件触发交互，满足浏览器 Event Timing 采样条件。
  for (const type of ["mousePressed", "mouseReleased"])
    await send("Input.dispatchMouseEvent", {
      type,
      ...mic,
      button: "left",
      clickCount: 1,
    });
  const samples = [];
  const sampler = setInterval(
    () => samples.push(send("Runtime.getHeapUsage")),
    50,
  );
  let voice;
  try {
    voice = await evaluate(`(${measure})(${mode !== "dist" && realtime})`);
  } finally {
    clearInterval(sampler);
  }
  const peakBytes = Math.max(
    ...(await Promise.all(samples)).map((sample) => sample.usedSize),
  );
  assert.ok(peakBytes > 0);
  assert.equal(voice.ticks, 100);
  if (mode !== "dist")
    assert.equal(voice.meterCommits, 100, "电平未逐帧触发真实 React 提交");
  assert.equal(voice.handpicked, "K03,K01");
  for (const name of components.slice(0, 3)) {
    voice.commits[name] ??= 0;
    if (mode !== "dist")
      assert.equal(
        voice.commits[name],
        mode === "coupled" ? 100 : 0,
        name + " 随电平重绘",
      );
  }
  assert.equal(voice.driftPx, 0, "HUD 布局漂移");
  assert.equal(voice.cardDriftPx, 0, "语音对比卡布局漂移");
  if (mode === "dist") return;
  const { usedSize, totalSize } = await send("Runtime.getHeapUsage");
  // 采集会触发 GC，放在全部交互和时延测量之后。
  await send("HeapProfiler.enable");
  const heapSnapshot = await send("HeapProfiler.takeHeapSnapshot");
  await send("HeapProfiler.disable");
  return {
    width,
    catalog,
    voice,
    mode,
    heapBytes: { peakBytes, usedSize, totalSize },
    heapSnapshot,
  };
}

const chrome = [
  process.env.CHROME_PATH,
  "C:/Program Files/Google/Chrome/Application/chrome.exe",
  "C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe",
  "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
  "/usr/bin/google-chrome",
  "/usr/bin/chromium",
  "/usr/bin/chromium-browser",
].find((file) => file && existsSync(file));
if (!chrome) throw Error("请设置 CHROME_PATH 指向本机 Chromium");
if (!existsSync(join(root, "dist/index.html")))
  throw Error("请先构建 frontend/dist");
const temp = await mkdtemp(join(root, ".bench-"));
const environment = {
  node: process.version,
  os: process.platform + " " + release(),
  cpu: cpus()[0].model,
};

// 每组独立启动，避免上一页的堆或后退缓存进入下一组采样。
async function scenario(server, width, mode) {
  const directory = join(temp, mode + width);
  const browser = spawn(
    chrome,
    [
      "--headless",
      "--no-first-run",
      "--no-default-browser-check",
      "--disable-background-networking",
      "--remote-debugging-port=0",
      "--user-data-dir=" + directory,
      "about:blank",
    ],
    { stdio: "ignore", windowsHide: true },
  );
  const exited = once(browser, "exit");
  try {
    const send = await connect(directory, browser);
    await send("Page.enable");
    await send("Page.addScriptToEvaluateOnNewDocument", {
      source: `(${fixtures})()`,
    });
    environment.product = (await send("Browser.getVersion")).product;
    const url =
      server.resolvedUrls.local[0] +
      "?width=" +
      width +
      "&coupled=" +
      Number(mode === "coupled");
    const result = await run(send, url, width, mode);
    await send("Browser.close");
    await exited;
    return result;
  } finally {
    if (browser.exitCode === null) browser.kill();
    await exited;
  }
}

let server, instrumented;
try {
  const outDir = join(temp, "profile-dist");
  const config = {
    root,
    logLevel: "error",
    preview: { host: "127.0.0.1", port: 0 },
  };

  await build({
    ...config,
    resolve: { alias: { "react-dom/client": "react-dom/profiling" } },
    build: { outDir },
    plugins: [profile],
  });
  server = await preview(config);
  instrumented = await preview({ ...config, build: { outDir } });
  const results = [];
  for (const width of [1440, 390]) {
    await scenario(server, width, "dist");
    for (const mode of ["decoupled", "coupled"])
      results.push(await scenario(instrumented, width, mode));
  }
  console.log(
    JSON.stringify(
      { environment, mode: realtime ? "10Hz" : "fast", results },
      (_, x) => (typeof x === "number" ? Number(x.toFixed(3)) : x),
      2,
    ),
  );
} finally {
  await Promise.all([server?.close(), instrumented?.close()]);
  assert.equal(dirname(temp), root);
  await rm(temp, { recursive: true, force: true, maxRetries: 5 });
}
