import { test } from "node:test";
import assert from "node:assert/strict";
import {
  knowledgePassageSignature,
  normalizeKnowledgeQuery,
  VoiceKnowledgeTracker,
} from "./src/features/voice/knowledgeState.ts";
import { Skydive } from "./src/voice.ts";

const layout = {
  query: "98配列",
  status: "ok",
  items: [
    { sourceId: "layout", passageId: "98" },
    { sourceId: "keycap", passageId: "size" },
  ],
};
const pbt = {
  query: "PBT",
  status: "ok",
  items: [{ sourceId: "material", passageId: "pbt" }],
};
const unknown = { query: "ZXQ987", status: "empty", items: [] };

function probe() {
  const tracker = new VoiceKnowledgeTracker();
  const scheduler = new Skydive({ cancel() {} });
  scheduler.segments.set(0, "98配列呢，什么是PBT，98配列呢");
  const accept = (knowledgeCard, isFinal = true, semanticPending = false) =>
    tracker.accept({ knowledgeCard, semanticPending }, isFinal, scheduler);
  return { tracker, scheduler, accept };
}

test("词卡键忽略空白、问句前后缀与大小写，出处集合忽略顺序和重复项", () => {
  for (const query of [
    " 什么是 98 配列？",
    "98配列是什么意思呢",
    "98 配列 啊！",
  ])
    assert.equal(normalizeKnowledgeQuery(query), "98配列");
  assert.equal(normalizeKnowledgeQuery(" P B T 吗 "), "pbt");
  assert.equal(normalizeKnowledgeQuery("75%"), "75%");
  const [a, b] = layout.items;
  assert.equal(
    knowledgePassageSignature([a, b]),
    knowledgePassageSignature([b, a, a]),
  );
  assert.notEqual(
    knowledgePassageSignature([a]),
    knowledgePassageSignature([{ ...a, sourceId: "other" }]),
  );
});

test("词卡关闭后旧区间和旧版漂移都不再弹出，新位置可以再问同一术语", () => {
  const { tracker, scheduler, accept } = probe();
  const first = { ...layout, spanStart: 0, spanEnd: 5 };
  assert.equal(accept(first, false, true), first);
  assert.equal(scheduler.knowledgeOffset(), 5);
  tracker.dismiss(scheduler);
  assert.equal(accept({ ...pbt, spanStart: 1, spanEnd: 7 }), undefined);
  assert.equal(accept({ ...pbt, query: "98 配列 是什么意思？" }), undefined);
  assert.equal(
    accept({
      ...layout,
      query: "紧凑布局",
      items: [...layout.items].reverse(),
    }),
    undefined,
  );
  assert.equal(scheduler.knowledgeOffset(), 5);
  const later = { ...layout, spanStart: 13, spanEnd: 18 };
  assert.equal(accept(later), later);
  assert.equal(scheduler.knowledgeOffset(), 18);
});

test("相同出处不刷新可见词卡，切到其他浮层后只允许有新位置的重问接替", () => {
  const { tracker, scheduler, accept } = probe();
  assert.equal(accept(layout), layout);
  assert.equal(
    accept({ ...layout, query: "紧凑98键", spanStart: 0, spanEnd: 5 }),
    undefined,
  );
  assert.equal(scheduler.knowledgeOffset(), 5);
  tracker.cover(scheduler);
  assert.equal(accept(layout), undefined);
  assert.equal(accept({ ...pbt, query: "紧凑98键" }), undefined);
  const later = { ...layout, spanStart: 13, spanEnd: 18 };
  assert.equal(accept(later), later);
  assert.equal(accept(later), undefined);
  assert.equal(scheduler.knowledgeOffset(), 18);
});

test("转写或语义未定稿时不闪空，定稿无据可转交，关闭后消费区间并撤销转交", () => {
  const { tracker, scheduler, accept } = probe();
  const card = { ...unknown, spanStart: 6, spanEnd: 12 };
  assert.equal(accept(layout), layout);
  assert.equal(accept(card, false, false), undefined);
  assert.equal(accept(card, true, true), undefined);
  assert.equal(tracker.unansweredEmpty(), undefined);
  assert.equal(scheduler.knowledgeOffset(), 0);
  assert.equal(accept(card), card);
  assert.equal(tracker.unansweredEmpty(), card);
  tracker.dismiss(scheduler);
  assert.equal(scheduler.knowledgeOffset(), 12);
  assert.equal(tracker.unansweredEmpty(), undefined);
  assert.equal(accept({ ...pbt, spanStart: 6, spanEnd: 12 }), undefined);
  assert.equal(accept({ ...pbt, query: "ZXQ987 呢" }), undefined);
});

test("未关闭的无据卡允许后续命中，重置后不继承旧轮去重记录", () => {
  const { tracker, accept } = probe();
  assert.equal(accept(unknown), unknown);
  assert.equal(accept(unknown), undefined);
  const matched = { ...pbt, query: unknown.query };
  assert.equal(accept(matched), matched);
  assert.equal(tracker.unansweredEmpty(), undefined);
  assert.equal(accept(unknown), undefined);
  tracker.reset();
  assert.equal(accept(matched), matched);
});

test("已被对比或试听接替的无据卡不抢回浮层，停录时仍保留待解答的问题", () => {
  const { tracker, scheduler, accept } = probe();
  const card = { ...unknown, spanStart: 0, spanEnd: 5 };
  assert.equal(accept(card), card);
  tracker.cover(scheduler);
  assert.equal(accept(card), undefined);
  assert.equal(accept({ ...layout, query: unknown.query }), undefined);
  assert.equal(tracker.unansweredEmpty(), card);
  const next = { ...pbt, spanStart: 6, spanEnd: 12 };
  assert.equal(accept(next), next);
  assert.equal(tracker.unansweredEmpty(), undefined);
});
