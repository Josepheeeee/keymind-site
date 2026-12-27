import assert from "node:assert/strict";
import { test } from "node:test";
import { readFileSync, readdirSync } from "node:fs";
import { registerHooks } from "node:module";
import { Texture, Vector3 } from "three";
import {
  createKeyboardCamera,
  frameCamera,
} from "./src/features/keyboard3d/camera.ts";
import { normalizeAppearance3D } from "./src/features/keyboard3d/types.ts";
import { paintLegends } from "./src/features/keyboard3d/legends.ts";
import {
  buildBoardSpec,
  resolveLayoutKind,
  typingKeyOffsets,
} from "./src/features/keyboard3d/layouts.ts";

test("配列别名、上下边界及越界输入", () => {
  for (const [kind, values] of Object.entries({
    60: [-1, 60, 62],
    65: [63, 65, 68, 70],
    75: [71, 75, 78],
    80: [79, 80, 87, 90],
    98: [91, 96, 98, 99],
    100: [100, 120],
  })) {
    for (const pct of values) assert.equal(resolveLayoutKind(pct), kind);
  }
  assert.equal(normalizeAppearance3D({ layout_pct: 10 }).layout_pct, 60);
  assert.equal(normalizeAppearance3D({ layout_pct: 102 }).layout_pct, 100);
});

test("不完整或损坏的外观用后台暖色默认值，保留有效配色与人工覆盖", () => {
  const fallback = normalizeAppearance3D();
  assert.equal(fallback.studio_bg, "#ffffff");
  assert.equal(fallback.layout_pct, 75);
  assert.deepEqual(normalizeAppearance3D(null), fallback);
  assert.deepEqual(
    normalizeAppearance3D({
      layout_pct: NaN,
      has_knob: "false",
      has_screen: 1,
      case_material: {},
      keycap_profile: "",
      case_color: "#abc",
      alpha_color: "aabbcc",
      mod_color: "#abcdEF00",
      accent_color: "#ABGH00",
      legend_color: null,
      studio_bg: "red",
    }),
    fallback,
  );
  const input = {
    has_knob: true,
    manual_override: true,
    case_color: "#FF11aa",
    keycap_profile: "low_profile",
    case_material: "wood",
    legend_color: "#123456",
    studio_bg: "#faf9f5",
  };
  assert.deepEqual(normalizeAppearance3D(input), { ...fallback, ...input });
});

test("静图六种配列均正交俯拍，边框水平居中，16:10 下占宽 84%", () => {
  const camera = createKeyboardCamera("studio");
  assert.ok(camera.isOrthographicCamera);
  for (const layout_pct of [60, 65, 75, 80, 98, 100]) {
    const { caseBounds: bounds } = buildBoardSpec(
      normalizeAppearance3D({ layout_pct }),
    );
    for (const aspect of [960 / 600, 390 / 780, 5]) {
      frameCamera(camera, aspect, bounds, 1);
      const x = bounds.width / 2,
        z = bounds.depth / 2;
      const a = new Vector3(-x, 0, -z).project(camera);
      const b = new Vector3(x, 1, -z).project(camera);
      const c = new Vector3(x, 0, z).project(camera);
      assert.ok(Math.abs(a.y - b.y) < 1e-8 && Math.abs(b.x - c.x) < 1e-8);
      assert.ok(Math.abs(a.x + c.x) < 1e-8 && Math.abs(a.y + c.y) < 1e-8);
      assert.ok(a.x < 0 && a.y > 0 && b.x < 1 && a.y < 1);
      if (aspect === 960 / 600) assert.ok(Math.abs(b.x - 0.84) < 1e-8);
    }
  }
});

test("打字和交互模式保留 26° 透视镜头、8° 偏航和 48° 仰角", () => {
  const { caseBounds } = buildBoardSpec(normalizeAppearance3D());
  for (const mode of ["typing", "interactive"]) {
    const camera = createKeyboardCamera(mode);
    frameCamera(camera, 1.6, caseBounds, 1);
    assert.ok(camera.isPerspectiveCamera);
    assert.equal(camera.fov, 26);
    const direction = camera.getWorldDirection(new Vector3());
    assert.ok(Math.abs((Math.asin(-direction.y) * 180) / Math.PI - 48) < 1e-8);
    assert.ok(
      Math.abs((Math.atan2(-direction.x, -direction.z) * 180) / Math.PI - 8) <
        1e-8,
    );
  }
});

const models = new URL("./public/models/keyboard3d/", import.meta.url);

test("逐键色只保留有效的 KC 编号和六位色值", () => {
  const appearance = normalizeAppearance3D({
    key_colors: {
      KC_Q: "#1b1C1d",
      KC_ENT: "#bad",
      KC_TAB: null,
      other: "#123456",
    },
  });
  assert.deepEqual(appearance.key_colors, { KC_Q: "#1b1C1d" });
  assert.deepEqual(normalizeAppearance3D().key_colors, {});
});

test("本地 GLB 文件完整，防止批渲染静默退回占位模型", () => {
  for (const [dir, minCount] of Object.entries({
    cases: 7,
    "keycaps/standard": 20,
    "keycaps/moa": 11,
  })) {
    const root = new URL(dir + "/", models);
    const files = readdirSync(root).filter((f) => f.endsWith(".glb"));
    assert.ok(files.length >= minCount, dir);
    for (const file of files) {
      const data = readFileSync(new URL(file, root));
      assert.equal(data.toString("ascii", 0, 4), "glTF", file);
      assert.equal(data.readUInt32LE(8), data.length, file);
    }
  }
});

test("Cherry 刻字靠左上，数字和标点上下两行，空格键完全留白", () => {
  const board = buildBoardSpec(normalizeAppearance3D());
  function marks(id) {
    const texts = [];
    const ctx = {
      canvas: { width: 4096, height: 1600 },
      save() {},
      restore() {},
      translate() {},
      fillText(t, x, y) {
        assert.match(this.font, /^500 /);
        texts.push({ t, x, y });
      },
    };
    paintLegends(ctx, {
      ...board,
      keys: board.keys.filter((k) => k.id === id),
    });
    return texts;
  }
  assert.deepEqual(marks("KC_SPC"), []);
  for (const letter of "ABCDEFGHIJKLMNOPQRSTUVWXYZ") {
    const [m] = marks("KC_" + letter);
    assert.equal(m.t, letter);
    assert.ok(m.x < 0 && m.y < 0);
  }
  for (const key of board.keys.filter((k) => k.label.includes("\n"))) {
    const lines = marks(key.id);
    assert.deepEqual(
      lines.map((m) => m.t),
      key.label.split("\n"),
    );
    assert.ok(
      lines[0].x === lines[1].x && lines[0].x < 0 && lines[0].y < lines[1].y,
    );
  }
});

test("逐键保留颜料本色并选用双色字，旋钮和小屏不继承点缀色", async (t) => {
  // Node 直接运行 TS 时，补全 Vite 允许省略的扩展名。
  const path = new URL(
    "./src/features/keyboard3d/materials.ts",
    import.meta.url,
  );
  const hook = registerHooks({
    resolve(id, context, next) {
      if (context.parentURL === path.href && id === "./legends")
        return next("./legends.ts", context);
      return next(id, context);
    },
  });
  const { buildMaterials, createResources } = await import(path).finally(() =>
    hook.deregister(),
  );
  const labels = [];
  globalThis.document = {
    createElement() {
      return {
        getContext() {
          return {
            canvas: this,
            scale() {},
            fillRect() {},
            strokeRect() {},
            fillText(text) {
              labels.push(text);
            },
          };
        },
      };
    },
  };
  t.after(() => delete globalThis.document);
  const appearance = normalizeAppearance3D({
    has_knob: true,
    has_screen: true,
    case_color: "#191a1b",
    key_colors: { KC_ESC: "#ffd218", KC_A: "#28282a" },
  });
  const board = buildBoardSpec(appearance);
  const resources = createResources();
  t.after(resources.dispose);
  const environment = new Texture();
  t.after(() => environment.dispose());
  const materials = buildMaterials(
    resources,
    { ...board, keys: [] },
    appearance,
    undefined,
    environment,
  );
  assert.equal(materials.frame.color.getHexString(), "191a1b");
  assert.equal(materials.frame.envMap, environment);
  assert.equal(materials.frame.envMapIntensity, 0.28);
  assert.equal(materials.plate.color.getHexString(), "07080a");
  assert.equal(materials.socket.color.getHexString(), "0d0e10");
  for (const [id, ink] of [
    ["KC_ESC", "141517"],
    ["KC_A", "f1f1ed"],
  ]) {
    const cap = materials.cap(board.keys.find((k) => k.id === id));
    assert.equal("#" + cap.color.getHexString(), appearance.key_colors[id]);
    assert.equal(cap.envMap, environment);
    assert.equal(cap.envMapIntensity, 0.48);
    const shader = { uniforms: {}, vertexShader: "", fragmentShader: "" };
    cap.onBeforeCompile(shader);
    assert.equal(shader.uniforms.uInk.value.getHexString(), ink);
  }
  assert.equal(materials.knob.well.color.getHexString(), "090a0c");
  assert.equal(materials.knob.ring.color.getHexString(), "e4e7ec");
  assert.ok(materials.knob.ring.roughness < materials.knob.face.roughness);
  const { map } = materials.display;
  assert.deepEqual([map.image.width, map.image.height], [256, 256]);
  assert.deepEqual(labels, ["12/29", "01:58:51", "2.4G", "WIN", "CAP"]);
  const disposed = [];
  map.addEventListener("dispose", () => disposed.push("display"));
  environment.addEventListener("dispose", () => disposed.push("environment"));
  resources.dispose();
  resources.dispose();
  assert.deepEqual(disposed, ["display"]);
});

function assertDisjoint(board) {
  const { keys, knob, screen, caseBounds } = board;
  assert.equal(new Set(keys.map((key) => key.id)).size, keys.length);
  assert.ok(caseBounds.bezel > 0);
  assert.equal(caseBounds.tiltDeg, 6.5);
  const parts = [...keys];
  if (screen) parts.push({ ...screen, id: "screen" });
  if (knob) {
    assert.ok(knob.height > 0);
    // 旋钮也用外接正方形，保证连四角均有间隙。
    parts.push({
      ...knob,
      id: "knob",
      width: 2 * knob.radius,
      height: 2 * knob.radius,
    });
  }
  for (const [i, a] of parts.entries()) {
    assert.ok(a.width > 0 && a.height > 0);
    assert.ok(
      2 * Math.abs(a.x) + a.width < caseBounds.width - 2 * caseBounds.bezel,
    );
    assert.ok(
      2 * Math.abs(a.y) + a.height < caseBounds.depth - 2 * caseBounds.bezel,
    );
    for (const b of parts.slice(i + 1)) {
      assert.ok(
        2 * Math.abs(a.x - b.x) > a.width + b.width ||
          2 * Math.abs(a.y - b.y) > a.height + b.height,
        `${a.id} 和 ${b.id} 碰撞`,
      );
    }
  }
}

for (const [layout_pct, keyCount, template] of [
  [60, 61, "60"],
  [65, 68, "65"],
  [75, 80, "75"],
  [80, 87, "tkl"],
  [98, 99, "1800"],
  [100, 104, "104"],
]) {
  test(`${layout_pct}% 键数、分区、行错位和键宽`, () => {
    const board = buildBoardSpec(normalizeAppearance3D({ layout_pct }));
    assert.equal(board.layoutKind, String(layout_pct));
    assert.equal(board.keys.length, keyCount);
    assert.equal(board.caseModel, "ansi-" + keyCount);
    const spec = JSON.parse(
      readFileSync(
        new URL("layouts/ansi-" + template + ".json", models),
        "utf8",
      ),
    );
    const byId = new Map(board.keys.map((k) => [k.id, k]));
    for (const { keyId, x, y, w, h, rowLevel } of spec.rows.flatMap(
      (r) => r.keys,
    )) {
      const key = byId.get(keyId);
      assert.deepEqual(
        [
          key.x + (board.matrixWidth - w) / 2,
          key.y + (board.matrixDepth - h) / 2,
          key.unitWidth,
          key.unitHeight,
          key.rowLevel,
        ],
        [x, y, w, h, rowLevel],
        keyId,
      );
    }
    const find = (label) => board.keys.find((k) => k.label === label);
    for (const label of "ABCDEFGHIJKLMNOPQRSTUVWXYZ1234567890")
      assert.equal(byId.get("KC_" + label).zone, "alpha");
    for (const label of ["Esc", "Enter"])
      assert.equal(find(label).zone, "accent");
    for (const label of ["Ctrl", "Shift", "Caps", "Alt", "Tab"])
      assert.equal(find(label).zone, "mod");
    for (const [label, units] of [
      ["Tab", 1.5],
      ["Caps", 1.75],
      ["Shift", 2.25],
      ["Space", 6.25],
      ["Enter", 2.25],
      ["Backspace", 2],
    ]) {
      assert.equal(find(label).width, units - 0.08);
    }
    assert.equal(find("A").x - find("Q").x, 0.25);
    assert.equal(find("Z").x - find("A").x, 0.5);
    assert.equal(find("S").x - find("A").x, 1);
    assert.equal(
      board.keys.some((k) => k.row === 0),
      layout_pct >= 75,
    );
    assert.equal(Boolean(find("↑")), layout_pct >= 65);
    assert.equal(byId.has("KC_NLCK"), layout_pct >= 98);
    if (layout_pct >= 98) assert.equal(byId.get("KC_PPLS").height, 1.92);
  });
  for (const has_knob of [false, true]) {
    for (const has_screen of [false, true]) {
      test(`${layout_pct}% 旋钮=${has_knob} 屏幕=${has_screen}，保留主键且所有部件严格分离`, () => {
        const board = buildBoardSpec(
          normalizeAppearance3D({ layout_pct, has_knob, has_screen }),
        );
        assert.equal(Boolean(board.knob), has_knob);
        assert.equal(Boolean(board.screen), has_screen);
        if (has_screen) assert.equal(board.screen.label, `${layout_pct}% · KM`);
        if (has_knob) assert.ok(board.knob.x > 0 && board.knob.y < 0);
        assertDisjoint(board);
        const labels = new Set(board.keys.map((key) => key.label));
        for (const label of [
          "Esc",
          "Enter",
          "Backspace",
          "Space",
          ..."ABCDEFGHIJKLMNOPQRSTUVWXYZ",
        ]) {
          assert.ok(labels.has(label), label);
        }
        for (const digit of "1234567890")
          assert.ok(board.keys.some((k) => k.id === "KC_" + digit));
        if (layout_pct === 75) {
          assert.equal(board.keys.length, 80 - Number(has_knob));
          if (has_screen)
            assert.equal(
              board.screen.x,
              board.keys.find((k) => k.id === "KC_RGHT").x,
            );
        }
        if (layout_pct >= 65)
          for (const arrow of "↑↓←→") assert.ok(labels.has(arrow));
        if (layout_pct >= 75) {
          for (let i = 1; i <= 12; i++)
            assert.ok(
              board.keys.some((k) => k.label === `F${i}` && k.zone === "mod"),
            );
        }
      });
    }
  }
}

test("敲击可从任意时间点复现，支持多键并发和短暂停顿", () => {
  const board = buildBoardSpec(normalizeAppearance3D());
  let peak = 0;
  for (let ms = 0; ms < 2500; ms += 11) {
    const offsets = typingKeyOffsets(board, ms);
    assert.deepEqual(offsets, typingKeyOffsets(board, ms));
    assert.equal(offsets.size, board.keys.length);
    let active = 0;
    for (const key of board.keys) {
      const depth = offsets.get(key.id);
      assert.ok(depth >= 0 && depth <= 1);
      if (depth > 0.1) active++;
    }
    peak = Math.max(peak, active);
  }
  assert.ok(peak >= 2);
  assert.ok([...typingKeyOffsets(board, 2150).values()].every((v) => v === 0));
});

test("单键平滑下压、触底、回弹后轻微振荡并归零", () => {
  const board = buildBoardSpec(normalizeAppearance3D({ layout_pct: 60 }));
  const id = board.keys.find((key) => key.label === "K").id;
  const at = (ms) => typingKeyOffsets(board, ms).get(id);
  assert.equal(at(0), 0);
  assert.ok(at(10) > 0 && at(10) < at(30) && at(30) < 1);
  assert.equal(at(60), 1);
  assert.ok(at(90) > at(130) && at(130) > 0);
  assert.equal(at(165), 0);
  assert.ok(at(190) > 0 && at(190) < 0.1);
  assert.equal(at(220), 0);
});
