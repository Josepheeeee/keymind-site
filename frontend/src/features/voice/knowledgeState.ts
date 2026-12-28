import type { KnowledgeCard, Result } from "../catalog/types";
import type { Skydive } from "../../voice";

type Waterline = Pick<Skydive, "knowledgeConsumed" | "consumeKnowledge">;
type Snapshot = Pick<Result, "knowledgeCard" | "semanticPending">;

export function normalizeKnowledgeQuery(query: string) {
  return query
    .toLowerCase()
    .replace(/\s+/g, "")
    .replace(/^什么是/u, "")
    .replace(
      /(?:是什么意思|什么意思|是什么|[呢吗啊呀吧，,。.!！?？、…])+$/u,
      "",
    );
}

export function knowledgePassageSignature(items: KnowledgeCard["items"]) {
  const ids = items.map(
    ({ sourceId, passageId }) => sourceId + ":" + passageId,
  );
  return JSON.stringify([...new Set(ids)].sort());
}

// 每轮独立。已消费的原文由调度器按分段维护，只有缺少位置的旧响应才查整轮历史。
export class VoiceKnowledgeTracker {
  private queries = new Set<string>();
  private signatures = new Set<string>();
  private visibleSignature?: string;
  private last?: KnowledgeCard;

  accept(
    { knowledgeCard: card, semanticPending }: Snapshot,
    isFinal: boolean,
    scheduler: Waterline,
  ): KnowledgeCard | undefined {
    if (!card) return;
    const { spanStart, spanEnd } = card;
    if (spanStart != null && scheduler.knowledgeConsumed(spanStart)) return;
    // 半句检索无据时保留原浮层，等转写和语义流都定稿再提示。
    const hit = card.status === "ok";
    if (!hit && (!isFinal || semanticPending)) return;

    const query = normalizeKnowledgeQuery(card.query);
    const signature = hit
      ? knowledgePassageSignature(card.items)
      : "empty:" + query;
    if (spanStart == null && this.queries.has(query)) return;
    if (hit) {
      this.queries.add(query);
      if (spanEnd != null) scheduler.consumeKnowledge(spanEnd);
    }
    if (spanStart == null && this.signatures.has(signature)) return;
    this.signatures.add(signature);

    // 有新位置的重问也要推进水位。相同内容仍在屏幕上时保留原文案与滚动位置。
    this.last = card;
    if (this.visibleSignature === signature) return;
    this.visibleSignature = signature;
    return card;
  }

  // 对比或试听接替浮层时，仍保留停录时需要转交的未解答问题。
  cover(scheduler: Waterline) {
    const card = this.last;
    // 命中卡已在到达时消费。空卡离开屏幕时才消费，避免旧结果抢回浮层。
    if (this.visibleSignature && card?.status === "empty") {
      this.queries.add(normalizeKnowledgeQuery(card.query));
      if (card.spanEnd != null) scheduler.consumeKnowledge(card.spanEnd);
    }
    this.visibleSignature = undefined;
  }

  dismiss(scheduler: Waterline) {
    this.cover(scheduler);
    this.last = undefined;
  }

  unansweredEmpty() {
    return this.last?.status === "empty" ? this.last : undefined;
  }

  reset() {
    this.queries.clear();
    this.signatures.clear();
    this.last = undefined;
    this.visibleSignature = undefined;
  }
}
