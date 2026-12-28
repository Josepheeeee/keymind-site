import assert from "node:assert/strict";
import { existsSync, readdirSync, readFileSync } from "node:fs";
import { registerHooks } from "node:module";
import { test } from "node:test";
import { BufferGeometry, Float32BufferAttribute, Group, Mesh } from "three";
import {
  boardGeometry,
  MODEL_SCALE,
} from "./src/features/keyboard3d/geometry.ts";
import { modelLoader } from "./src/features/keyboard3d/modelLoader.ts";
import { buildBoardSpec } from "./src/features/keyboard3d/layouts.ts";
import {
  clearLegendAtlasCache,
  getLegendAtlasCanvas,
} from "./src/features/keyboard3d/legends.ts";
import { normalizeAppearance3D } from "./src/features/keyboard3d/types.ts";

// Node 直接运行 TS，只给本地模块补全 Vite 允许省略的扩展名。
function keyboardModule(name) {
  const root = new URL("./src/features/keyboard3d/", import.meta.url);
  const hook = registerHooks({
    resolve(id, context, next) {
      if (context.parentURL?.startsWith(root.href) && /^\.\/\w+$/.test(id))
        return next(id + ".ts", context);
      return next(id, context);
    },
  });
  return import(new URL(name, root)).finally(() => hook.deregister());
}

function oneKeyBoard(t) {
  const board = buildBoardSpec(normalizeAppearance3D());
  globalThis.document = {
    createElement(tag) {
      assert.equal(tag, "canvas");
      return {
        marks: [],
        getContext(type) {
          assert.equal(type, "2d");
          return {
            canvas: this,
            save() {},
            translate() {},
            restore() {},
            fillText(text) {
              this.canvas.marks.push([text, this.fillStyle]);
            },
          };
        },
      };
    },
  };
  t.after(() => {
    clearLegendAtlasCache();
    delete globalThis.document;
  });
  return { ...board, keys: board.keys.filter((key) => key.id === "KC_A") };
}

test("图集按实际键位和矩阵复用，换配色不重绘，清理缓存不破坏现有画布", (t) => {
  const board = oneKeyBoard(t);
  const canvas = getLegendAtlasCanvas(board);
  assert.equal(canvas.width, 4096);
  assert.equal(
    canvas.height,
    Math.round((4096 * board.matrixDepth) / board.matrixWidth),
  );
  const copy = structuredClone(board);
  copy.keys[0].zone = "accent";
  assert.equal(getLegendAtlasCanvas(copy), canvas);
  assert.equal(getLegendAtlasCanvas(board), canvas);
  assert.deepEqual(canvas.marks, [["A", "#fff"]]);
  for (const change of [
    { layoutKind: "65" },
    { matrixWidth: board.matrixWidth + 1 },
    { matrixDepth: board.matrixDepth + 1 },
    { keys: [] },
    { keys: [{ ...board.keys[0], label: "B" }] },
    { keys: [{ ...board.keys[0], x: 1 }] },
  ]) {
    assert.notEqual(getLegendAtlasCanvas({ ...board, ...change }), canvas);
    assert.equal(getLegendAtlasCanvas(board), canvas);
  }
  clearLegendAtlasCache();
  assert.notEqual(getLegendAtlasCanvas(board), canvas);
  assert.equal(canvas.width, 4096);
  assert.deepEqual(canvas.marks, [["A", "#fff"]]);
});

test("材质共享刻字像素，各场景的 CanvasTexture 独立创建与释放", async (t) => {
  const board = oneKeyBoard(t);
  const { buildMaterials, createResources } =
    await keyboardModule("materials.ts");
  function scene(alpha_color) {
    const resources = createResources();
    const appearance = normalizeAppearance3D({ alpha_color });
    const { cap } = buildMaterials(resources, board, appearance);
    const shader = { uniforms: {}, vertexShader: "", fragmentShader: "" };
    cap(board.keys[0]).onBeforeCompile(shader);
    const texture = shader.uniforms.uLegendMap.value;
    texture.addEventListener("dispose", () => disposed.push(alpha_color));
    return { texture, dispose: resources.dispose };
  }
  const disposed = [];
  const a = scene("#ffffff");
  const b = scene("#000000");
  assert.notEqual(a.texture, b.texture);
  assert.equal(a.texture.image, b.texture.image);
  a.dispose();
  a.dispose();
  assert.deepEqual(disposed, ["#ffffff"]);
  b.dispose();
  assert.deepEqual(disposed, ["#ffffff", "#000000"]);
});

// 每个测试用独立模块模拟一个新页面；手动派发定时器和 idle，不依赖真实等待。
async function browser(t) {
  const { scheduleKeyboard3DPreload } = await import(
    `./src/features/keyboard3d/preload.ts?${encodeURIComponent(t.name)}`
  );
  const calls = [];
  const host = {
    location: { search: "" },
    navigator: {},
    setTimeout(fn, ms) {
      assert.equal(ms, 1500);
      this.timer = fn;
      return 1;
    },
    clearTimeout(id) {
      assert.equal(id, 1);
      this.timer = undefined;
    },
    requestIdleCallback(fn, { timeout }) {
      assert.equal(timeout, 1500);
      this.idle = fn;
      return 2;
    },
    cancelIdleCallback(id) {
      assert.equal(id, 2);
      this.idle = undefined;
    },
  };
  globalThis.window = host;
  t.after(() => delete globalThis.window);
  function schedule(options) {
    return scheduleKeyboard3DPreload({
      loadCanvas: async () => calls.push("canvas"),
      prefetch: async () => calls.push("models"),
      ...options,
    });
  }
  return { schedule, calls, host };
}

test("省流、弱网及两种影棚入口不安排预加载，等待期间切换弱网也跳过", async (t) => {
  const { schedule, calls, host } = await browser(t);
  for (const connection of [
    { saveData: true },
    { effectiveType: "slow-2g" },
    { effectiveType: "2g" },
  ]) {
    host.navigator.connection = connection;
    schedule();
    assert.equal(host.timer, undefined);
  }
  host.navigator.connection = { effectiveType: "4g" };
  for (const search of ["?studio=1", "?studio-render=1"]) {
    host.location.search = search;
    schedule();
    assert.equal(host.timer, undefined);
  }
  host.location.search = "";
  schedule();
  host.timer();
  host.navigator.connection.saveData = true;
  await host.idle();
  assert.deepEqual(calls, []);
});

test("StrictMode 重挂、重复调用和过期回调不会多次预拉；支持逐阶段取消", async (t) => {
  const { schedule, calls, host } = await browser(t);
  const first = schedule();
  first();
  assert.equal(host.timer, undefined);
  const second = schedule();
  host.timer();
  const stale = host.idle;
  second();
  assert.equal(host.idle, undefined);
  const third = schedule();
  host.timer();
  await stale();
  assert.deepEqual(calls, []);
  const inFlight = host.idle();
  third();
  await inFlight;
  assert.deepEqual(calls, ["canvas"]);
  const cancel = schedule();
  const timer = host.timer;
  schedule();
  first();
  assert.equal(host.timer, timer);
  host.timer();
  await host.idle();
  cancel();
  schedule();
  assert.equal(host.timer, timer);
  assert.deepEqual(calls, ["canvas", "canvas", "models"]);
});

test("模块下载失败后可重试，缺少 idle API 时定时器直接触发", async (t) => {
  const { schedule, calls, host } = await browser(t);
  schedule({
    loadCanvas: async () => {
      throw new Error("offline");
    },
  });
  host.timer();
  await host.idle();
  assert.deepEqual(calls, []);
  delete host.requestIdleCallback;
  schedule();
  host.timer();
  await Promise.resolve();
  assert.deepEqual(calls, ["canvas", "models"]);
});

test("取消进行中的模型预拉会中止请求，后续重试仍生效", async (t) => {
  const { schedule, calls, host } = await browser(t);
  let request;
  const cancel = schedule({
    prefetch: (signal) =>
      new Promise((resolve) => {
        request = signal;
        signal.addEventListener("abort", resolve);
      }),
  });
  host.timer();
  const pending = host.idle();
  await Promise.resolve();
  assert.equal(request.aborted, false);
  cancel();
  assert.equal(request.aborted, true);
  schedule();
  await pending;
  host.timer();
  await host.idle();
  assert.deepEqual(calls, ["canvas", "canvas", "models"]);
});

test("低优先级预拉只取同版 75% 和 80% 外壳与两者所需的 13 个标准键帽", async (t) => {
  const { prefetchCommonKeyboardAssets } = await keyboardModule("assets.ts");
  const { signal } = new AbortController();
  const fetch = t.mock.method(globalThis, "fetch", async () => new Response());
  await prefetchCommonKeyboardAssets(signal);
  const paths = new Set();
  const versions = new Set();
  for (const {
    arguments: [url, options],
  } of fetch.mock.calls) {
    assert.equal(options.priority, "low");
    assert.equal(options.signal, signal);
    assert.match(
      url,
      /^\/models\/keyboard3d\/(cases|keycaps\/standard)\/.+\.glb\?v=.+$/,
    );
    const [path, version] = url.split("?");
    assert.ok(existsSync(new URL("./public" + path, import.meta.url)), path);
    paths.add(path);
    versions.add(version);
  }
  assert.equal(versions.size, 1);
  assert.equal(paths.size, 15);
  assert.equal(fetch.mock.callCount(), paths.size);
  assert.ok(paths.has("/models/keyboard3d/cases/ansi-80.glb"));
  assert.ok(paths.has("/models/keyboard3d/cases/ansi-87.glb"));
  assert.ok(paths.has("/models/keyboard3d/keycaps/standard/R1_6_25u.glb"));
});

test("未烘焙标准键帽在父节点变换后才平滑，已有标记和外壳均不改法线", async (t) => {
  const { loadKeyboardAssets } = await keyboardModule("assets.ts");
  const appearance = normalizeAppearance3D();
  const keys = ["R1", "R2"].map((rowLevel) => ({
    unitWidth: 1,
    unitHeight: 1,
    rowLevel,
  }));
  t.mock.method(modelLoader, "loadAsync", async (url) => {
    const geometry = new BufferGeometry();
    geometry.setAttribute(
      "position",
      new Float32BufferAttribute(
        [0, 0, 0, 0, 0, 0, 0.0002, 0, 0, 0.00046, 0, 0],
        3,
      ),
    );
    geometry.setAttribute(
      "normal",
      new Float32BufferAttribute([1, 0, 0, 0, 1, 0, 0, 1, 0, 0, 1, 0], 3),
    );
    const parent = new Group();
    parent.position.y = 0.004; // 4 mm > 0.15u，局部 y = 0
    parent.add(new Mesh(geometry));
    const asset = url.includes("/R2_")
      ? { extras: { keymindSoftenLipBaked: true } }
      : {};
    return { scene: new Group().add(parent), asset };
  });
  const assets = await loadKeyboardAssets(
    { caseModel: "test", keys },
    appearance,
  );
  t.after(() => assets.dispose());
  const normal = assets.cap(keys[0]).getAttribute("normal");
  assert.ok(Math.abs(normal.getY(0) - Math.SQRT1_2) < 1e-6);
  assert.ok(normal.getX(2) > 0 && normal.getX(2) < Math.SQRT1_2);
  assert.equal(normal.getX(3), 0);
  assert.equal(assets.cap(keys[1]).getAttribute("normal").getY(0), 0);
  assert.equal(assets.frame[0].geometry.getAttribute("normal").getY(0), 0);
});

test("逐个解码 38 个 GLB，烘焙标记只在标准键帽，外壳与空格不会被截到 ±1u", async () => {
  for (const dir of ["cases", "keycaps/standard", "keycaps/moa"]) {
    const folder = new URL(
      "./public/models/keyboard3d/" + dir + "/",
      import.meta.url,
    );
    for (const name of readdirSync(folder).filter((n) => n.endsWith(".glb"))) {
      const bytes = readFileSync(new URL(name, folder));
      const { scene, asset, parser } = await modelLoader.parseAsync(
        Uint8Array.from(bytes).buffer,
        "",
      );
      assert.ok(
        parser.json.extensionsRequired?.includes("EXT_meshopt_compression"),
        name,
      );
      assert.equal(
        asset.extras?.keymindSoftenLipBaked === true,
        dir === "keycaps/standard",
        name,
      );
      scene.scale.setScalar(MODEL_SCALE);
      scene.updateMatrixWorld();
      let width = 0;
      scene.traverse((node) => {
        if (!node.isMesh) return;
        const geometry = boardGeometry(node);
        geometry.computeBoundingBox();
        const { min, max } = geometry.boundingBox;
        width = Math.max(width, max.x - min.x);
        assert.ok(max.x > min.x && max.z > min.z, name);
        // 原始定位板是水平单面片，零厚度是模型定义。
        if (node.material.name === "Plate_Dark_Satin")
          assert.equal(max.y, min.y, name);
        else assert.ok(max.y > min.y, name);
        geometry.dispose();
        node.geometry.dispose();
        node.material.dispose();
      });
      assert.ok(width > 0, name);
      if (dir === "cases") assert.ok(width > 14, name);
      if (name.endsWith("_6_25u.glb"))
        assert.ok(width > 6 && width < 6.3, name);
    }
  }
});
