import { test } from "node:test";
import assert from "node:assert/strict";
import { resolveCommand, isFilter } from "./src/app/commands.ts";
const rows = ["K01", "K02", "K03", "K04", "K07"].map((versionId, i) => ({
  versionId,
  name: ["雾白 75", "暮蓝 98", "砂岩 65", "松林 87", "云杉 60"][i],
}));
const pair = [rows[0], rows[4]];
test("按页面序号、编号和完整名称进行临时对比", () => {
  for (const q of [
    "帮我看第一款和第五款的区别",
    "对比第1个和第5个",
    "K01和K07有什么区别",
    "比较雾白75和云杉60",
  ])
    assert.deepEqual(resolveCommand(q, rows, []), {
      kind: "compare",
      items: pair,
    });
});
test("左右指向当前对比，拒绝未指明或否定的加购", () => {
  assert.deepEqual(resolveCommand("让左边加入购物车", rows, pair), {
    kind: "cart",
    item: rows[0],
  });
  assert.deepEqual(resolveCommand("我想听右边的声音", rows, pair), {
    kind: "play",
    item: rows[4],
  });
  assert.equal(resolveCommand("把左边加入购物车", rows, []).kind, "clarify");
  for (const q of [
    "不要把左边加入购物车",
    "左边还是右边加入购物车",
    "左边加入购物车可以吗",
    "第九个加入购物车",
    "K099加入购物车",
    "如果左边加入购物车",
    "取消加购左边",
  ])
    assert.notEqual(resolveCommand(q, rows, pair)?.kind, "cart");
});
test("纯条件和咨询分别处理", () => {
  assert.ok(isFilter("五百以内，必须无线"));
  assert.ok(isFilter("最高改到四百五，取消无线要求"));
  for (const q of [
    "无线是什么",
    "预算450元，为什么分贝没变",
    "对比第一款和第五款",
    "帮我推荐500以内的键盘",
  ])
    assert.equal(isFilter(q), false);
});
test("语音单独说出区间、下限、颗数或偏好也走筛选定稿", () => {
  for (const q of [
    "450~550",
    "450-550",
    "450 ～ 550",
    "500 左右",
    "500左右，450到550",
    "五百元左右，四百五到五百五",
    "450起",
    "87 颗",
    "安静",
    "便宜",
    "省钱",
    "低价",
  ])
    assert.ok(isFilter(q), q);
  for (const q of [
    "什么轴更安静",
    "左右都要无线",
    "五百左右，哪款便宜",
    "哪个便宜",
    "为什么低价",
    "帮我推荐省钱的型号",
  ])
    assert.equal(isFilter(q), false, q);
});
test("翻页后按全局序号定位，型号中的字母和数字不误判为编号", () => {
  const page = [
    { versionId: "K13", name: "KeyMind X75" },
    { versionId: "K14", name: "苍山 T98" },
  ];
  for (const q of ["对比第十三和第十四款", "比较KeyMind X75和苍山 T98"])
    assert.deepEqual(resolveCommand(q, page, [], 12), {
      kind: "compare",
      items: page,
    });
  assert.equal(
    resolveCommand("把第一款加入购物车", page, [], 12).kind,
    "clarify",
  );
  assert.equal(
    resolveCommand("把第十三款加入购物车", page, [], 12).item,
    page[0],
  );
});
test("有歧义时不自动加购或试听", () => {
  for (const q of [
    "先别把左边加入购物车",
    "如果左边和右边都加入购物车",
    "左边加购还是试听",
    "帮我听一下左边和右边",
    "别播放左边的声音",
  ])
    assert.equal(resolveCommand(q, rows, pair)?.kind, "clarify");
  assert.equal(
    resolveCommand("左边和右边有什么区别", rows, pair).kind,
    "compare",
  );
  assert.equal(resolveCommand("为什么试听音量变化了", rows, pair), undefined);
});

test("商品名称存在前缀包含关系时按完整型号命中，不产生碰撞", () => {
  const prefixRows = [
    { versionId: "K01", name: "雾白 75" },
    { versionId: "K08", name: "雾白 75 Pro" },
  ];
  assert.deepEqual(resolveCommand("把雾白 75 Pro 加入购物车", prefixRows, []), {
    kind: "cart",
    item: prefixRows[1],
  });
  assert.deepEqual(resolveCommand("对比雾白 75 和雾白 75 Pro", prefixRows, []), {
    kind: "compare",
    items: prefixRows,
  });
});

