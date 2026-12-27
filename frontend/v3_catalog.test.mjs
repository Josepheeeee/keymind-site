import assert from "node:assert/strict";
import { test } from "node:test";
import {
  activeFields,
  clearField,
  describe,
  formatCoreSpec,
  priceBasisLabel,
  specChips,
} from "./src/features/catalog/formatters.ts";
import { playableClips } from "./src/features/compare/playback.ts";
import {
  coreSpecGroups,
  formatSourceTime,
  shouldShowSpec,
} from "./src/features/compare/v3Specs.ts";
import { lookupKnowledge } from "./src/services/api.ts";

const spec = (value, unit = null) => ({
  value,
  unit,
  raw: null,
  unknown: value == null,
});
const version = (coreSpecs) => ({
  simulated: false,
  category: "keyboard",
  coreSpecs,
});

test("规格标签保留后端枚举与单位，筛选只取该标签的值", () => {
  const entries = [
    ["layout_pct", spec(75, "%"), "75%", { layout: "75%" }],
    ["case_material", spec("aluminum"), "铝壳", { caseMaterial: "aluminum" }],
    ["mount_structure", spec("gasket"), "Gasket", { mountStructure: "gasket" }],
    ["connectivity", spec("tri_mode"), "三模", { connectivity: "tri_mode" }],
    ["switch_type", spec("linear"), "线性轴", { switchType: "linear" }],
    ["has_knob", spec(true), "旋钮", { hasKnob: true }],
    ["has_screen", spec(true), "小屏", { hasScreen: true }],
  ];
  for (const [key, value, label, filter] of entries) {
    const [chip] = specChips(version({ [key]: value }));
    assert.equal(chip.label, label);
    assert.deepEqual(chip.filter, filter);
  }
  const item = version(Object.fromEntries(entries));
  assert.equal(specChips(item).length, 5);
  for (const field of Object.values(item.coreSpecs)) field.unknown = true;
  assert.deepEqual(specChips(item), []);
  assert.equal(formatCoreSpec("layout_pct", item.coreSpecs.layout_pct), "未知");
});

test("六项可撤销条件区分未知和明确否定，不向接口发送中文显示值", () => {
  const criteria = {
    switchType: "low_profile",
    caseMaterial: "acrylic",
    mountStructure: "leaf_spring",
    connectivity: "dual_mode",
    hasKnob: false,
    hasScreen: true,
  };
  assert.deepEqual(activeFields(criteria), Object.entries(criteria));
  for (const [key, value] of Object.entries(criteria)) {
    const display = describe(key, value);
    assert.doesNotMatch(display, /undefined|true|false|[a-z]+_/);
    assert.match(
      display,
      {
        switchType: /矮轴/,
        caseMaterial: /亚克力/,
        mountStructure: /板簧/,
        connectivity: /双模/,
        hasKnob: /旋钮/,
        hasScreen: /屏/,
      }[key],
    );
    const cleared = clearField(key);
    assert.deepEqual(cleared, { [key]: null });
    assert.equal(activeFields({ ...criteria, ...cleared }).length, 5);
  }
  assert.match(describe("mountStructure", "tray"), /船壳/);
  assert.match(describe("switchType", "tactile"), /段落轴/);
  assert.match(describe("connectivity", "wired_only"), /仅有线/);
});

test("视频估价不冒充官价，缺价不显示零元", () => {
  const item = {
    ...version({}),
    priceFen: 41900,
    subtotalFen: 41900,
    priceMinFen: 41900,
  };
  assert.equal(
    priceBasisLabel({ ...item, priceBasis: "video_estimate" }),
    "视频参考",
  );
  assert.equal(
    priceBasisLabel({ ...item, priceBasis: "official_verified" }),
    "官方核价",
  );
  assert.equal(
    priceBasisLabel({
      ...version({}),
      subtotalFen: null,
      priceBasis: "unknown",
    }),
    "待核价",
  );
});

test("只看差异仅隐藏两边均已核实且相等的值，24 项键名无遗漏或重复", () => {
  assert.deepEqual(Object.keys(coreSpecGroups), [
    "基础规格",
    "结构与材质",
    "轴体与手感",
    "连接与续航",
  ]);
  const keys = Object.values(coreSpecGroups).flatMap(Object.keys).sort();
  assert.deepEqual(
    keys,
    [
      "price_fen",
      "layout_pct",
      "has_numpad",
      "has_knob",
      "has_screen",
      "color_family",
      "connectivity",
      "battery_mah",
      "polling_rate_hz",
      "low_latency_mode",
      "front_height_mm",
      "weight_g",
      "typing_angle_deg",
      "case_material",
      "mount_structure",
      "plate_material",
      "hotswap",
      "keycap_material",
      "keycap_profile",
      "switch_type",
      "switch_name",
      "quiet_flag",
      "actuation_force_gf",
      "total_travel_mm",
    ].sort(),
  );
  const no = spec(false);
  assert.equal(shouldShowSpec(no, spec(false), true), false);
  assert.equal(shouldShowSpec(no, no, false), true);
  assert.equal(shouldShowSpec(no, spec(true), true), true);
  for (const missing of [spec(null), undefined, { ...no, unknown: true }]) {
    assert.equal(shouldShowSpec(no, missing, true), true);
    assert.equal(shouldShowSpec(missing, no, true), true);
    assert.equal(shouldShowSpec(missing, missing, true), true);
  }
  assert.equal(formatSourceTime("243.41-245.18"), "04:03–04:05");
});

test("真实版本只播放已登记的本站同版切段，不用模拟音或其他录音兜底", (t) => {
  globalThis.location = new URL("https://keymind.example/");
  t.after(() => {
    delete globalThis.location;
  });
  const item = {
    ...version({}),
    recording: "/demo-typing.wav",
    audioClips: [],
  };
  assert.deepEqual(playableClips(item), []);
  const clips = ["a", "b"].map((name) => ({
    id: name.repeat(64) + ".wav",
    label: name,
    durationSec: 8,
    url: "/api/v1/media/v3/clips/" + name.repeat(64) + ".wav",
  }));
  const bad = [
    "/demo-typing.wav",
    "https://third.example" + clips[0].url,
    "/api/v1/media/v3/clips/../../../../demo-typing.wav",
  ];
  item.audioClips = [...clips, ...bad.map((url) => ({ ...clips[0], url }))];
  assert.deepEqual(
    playableClips(item).map((clip) => clip.url),
    clips.map((clip) => clip.url),
  );
});

test("速查按词与品类缓存成功响应，网络失败可重试", async (t) => {
  const term = "Gasket & 三模";
  const seen = [];
  t.mock.method(globalThis, "fetch", async (path) => {
    const url = new URL(path, "https://keymind.example");
    assert.equal(url.pathname, "/api/v1/knowledge/lookup");
    assert.equal(url.searchParams.get("term"), term);
    seen.push(url.searchParams.get("category"));
    if (seen.length === 1) return new Response("暂时离线", { status: 503 });
    return Response.json({
      query: term,
      status: "ok",
      items: [
        {
          title: term,
          summary: "摘要",
          sourceId: "s",
          passageId: "p",
          category: "keyboard",
        },
      ],
    });
  });
  await assert.rejects(lookupKnowledge(term, "keyboard"));
  const result = await lookupKnowledge(term, "keyboard");
  assert.equal(result.items[0].sourceId, "s");
  assert.deepEqual(await lookupKnowledge(term, "keyboard"), result);
  await lookupKnowledge(term, "keycap");
  assert.deepEqual(seen, ["keyboard", "keyboard", "keycap"]);
});
