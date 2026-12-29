import type {
  Criteria,
  FeatureFlags,
  Highlight,
  Message,
  PreviewHandover,
  Proposal,
  RelaxationOption,
  Result,
  Task,
} from "../features/catalog/types";
import type { Meta } from "../services/api";
import type { Skydive } from "../voice";
import { isProposal, type AguiCustomEvent } from "../services/agui.ts";
import {
  mergeLedger,
  proposeConfirmation,
  previewHandover,
  resolveConfirmation,
} from "./ledger.ts";
import { transientStore } from "./transientStore.ts";

type Revisions = Omit<Meta, "requestId">;
export type PendingProposal = {
  id: string;
  value: Proposal;
  fingerprint: string;
};
export type Relaxations = {
  criteria: Criteria;
  query?: string;
  options: RelaxationOption[];
};

// 停录回滚会推进修订号。用最后一帧条件交接，只有相同全文的定稿才标记已确认。
export function capturePreview(
  scheduler: Pick<
    Skydive,
    "criteriaRevision" | "active" | "locked" | "transcript"
  >,
  highlights: Highlight[],
  result?: Result,
) {
  return previewHandover(
    scheduler.criteriaRevision,
    scheduler.active,
    scheduler.transcript(),
    !!result?.criteria && !result.semanticPending && !result.hint,
    highlights.filter(({ field }) => !scheduler.locked.has(field)),
  );
}

export function runPayload(
  task: Task,
  meta: Meta,
  scheduler: Pick<Skydive, "locked" | "lockedValues">,
  input: {
    turnId: string;
    message: string;
    focus: string;
    voiceTraceId?: string;
    previewHandover?: PreviewHandover;
  },
) {
  const locked = input.previewHandover ? [...scheduler.locked] : [];
  return {
    ...meta,
    turnId: input.turnId,
    sessionId: task.sessionId,
    message: input.message,
    voiceTraceId: input.voiceTraceId,
    memoryLedger: task.memoryLedger,
    previewHandover: input.previewHandover,
    pageSnapshot: {
      category: task.category,
      criteria: { ...task.c, ...scheduler.lockedValues(locked) },
      locked,
      handpickedIds: task.picks,
      visibleIds: visibleVersions(task),
      focus: input.focus,
    },
  };
}

export function optionsForResult(
  task: Task,
  list: Result | undefined,
  previewing: boolean,
  suggestions?: Relaxations,
) {
  if (list?.total !== 0) return [];
  if (Array.isArray(list.relaxationOptions) && list.relaxationOptions.length)
    return list.relaxationOptions;
  if (
    !previewing &&
    suggestions?.criteria === task.c &&
    suggestions.query === task.query
  )
    return suggestions.options;
  return [];
}

// 换款基准是请求中首个可见版本。手选页之外，它来自最近的导购结果。
function visibleVersions(task: Task) {
  return task.compare
    ? task.picks
    : (task.history
        .findLast((entry) => entry.result)
        ?.result?.items.map((item) => item.versionId) ?? []);
}

function fingerprint(
  value: Proposal,
  task: Task,
  { criteriaRevision, viewActionRevision }: Revisions,
) {
  return JSON.stringify({
    criteriaRevision,
    viewActionRevision,
    session: task.sessionId,
    category: task.category,
    query: task.query,
    compare: task.compare,
    picks: task.picks,
    source: visibleVersions(task),
    criteria: task.c,
    targets: value.items.map(({ versionId }) => versionId),
    changes: value.criteria,
    confirm: value.confirm,
    pendingConfirmation: value.pendingConfirmation,
  });
}

export function proposalMatches(
  pending: PendingProposal,
  task: Task,
  revisions: Revisions,
) {
  return pending.fingerprint === fingerprint(pending.value, task, revisions);
}

export function decideProposal(
  pending: PendingProposal,
  task: Task,
  revisions: Revisions,
  accept: boolean,
  catalogRevision?: string,
) {
  if (!proposalMatches(pending, task, revisions)) return;
  const confirmation = pending.value.pendingConfirmation;
  if (confirmation === undefined) return { applied: accept, ledger: undefined };
  return resolveConfirmation(
    task.memoryLedger,
    confirmation,
    accept,
    revisions.criteriaRevision,
    catalogRevision,
  );
}

// 历史中只保留当时的商品和结论，账本与待确认载荷只存一份。
export function resultMessage({
  memoryLedger,
  pendingConfirmation,
  ...result
}: Result & Partial<Proposal>): Message {
  return {
    text:
      result.checked == null
        ? "已核对指定版本"
        : "已核查 " +
          result.checked +
          " 款，符合 " +
          result.total +
          " 款。" +
          Object.entries(result.excluded ?? {})
            .map(([reason, count]) => reason + " " + count)
            .join(" · "),
    result,
  };
}

type TurnHooks = {
  current: () => Task;
  revisions: () => Revisions;
  update: (patch: Partial<Task>) => void;
  record: (message: Message) => void;
  apply: (result: Result) => void;
  suggest: (suggestions: Relaxations) => void;
  propose: (pending: PendingProposal) => void;
  writePicks: (ids: string[]) => void;
  warn: (message: string) => void;
};

// 执行期间可以收到多帧文字。只在段落结束、插入结构化结果或停止时写入一次历史。
export function flushReply(record: TurnHooks["record"]) {
  const text = transientStore.reply.getSnapshot();
  if (!text) return;
  transientStore.reply.reset();
  record({ text });
}

export function turnEvents(
  snapshot: Task,
  request: Revisions & { message: string },
  features: FeatureFlags,
  hooks: TurnHooks,
) {
  const visibleIds = visibleVersions(snapshot);
  const { current, record, update, warn } = hooks;
  let options: RelaxationOption[] | undefined;
  function suggest() {
    const { c: criteria, query } = current();
    if (options && query === snapshot.query)
      hooks.suggest({ criteria, query, options });
  }
  function merge(incoming: unknown) {
    const previous = current().memoryLedger;
    const memoryLedger = mergeLedger(previous, incoming);
    if (memoryLedger !== previous) update({ memoryLedger });
  }
  return ({ name, value }: AguiCustomEvent) => {
    if (name === "text.delta") {
      transientStore.reply.set(transientStore.reply.getSnapshot() + value);
      return;
    }
    if (name === "memory.ledger") return merge(value);
    if (name === "relaxation.options") {
      options = value;
      return suggest();
    }
    flushReply(record);
    switch (name) {
      case "ui.patch":
        if (request.criteriaRevision !== hooks.revisions().criteriaRevision)
          return;
        if (value.memoryLedger) merge(value.memoryLedger);
        hooks.apply(value);
        if (
          Array.isArray(value.relaxationOptions) &&
          value.relaxationOptions.length
        )
          options = value.relaxationOptions;
        suggest();
        break;
      case "ui.propose":
        if (isProposal(value)) {
          const pending = {
            id: crypto.randomUUID(),
            value,
            fingerprint: fingerprint(value, snapshot, request),
          };
          const rev = hooks.revisions();
          if (
            !visibleIds.length ||
            !value.items.length ||
            !proposalMatches(pending, current(), rev)
          )
            return;
          if (value.memoryLedger) merge(value.memoryLedger);
          if (value.pendingConfirmation !== undefined) {
            const memoryLedger = proposeConfirmation(
              current().memoryLedger,
              value.pendingConfirmation,
              rev.criteriaRevision,
              features.catalogRevision,
            );
            if (!memoryLedger) return;
            update({ memoryLedger });
          }
          hooks.propose(pending);
        } else if (
          typeof value.versionId !== "string" ||
          !value.versionId ||
          "pendingConfirmation" in value
        )
          warn("请点选具体版本确认。");
        else if (
          value.action === "select" &&
          visibleIds.includes(value.versionId) &&
          request.message.split(/[^A-Za-z0-9_-]/).includes(value.versionId) &&
          /选定|就选/.test(request.message) &&
          !/不|别|不要|取消|暂不/.test(request.message)
        )
          update({ chosen: value.versionId });
        else if (value.action === "replace")
          hooks.writePicks(
            [...new Set<string>([value.versionId, ...snapshot.picks])].slice(
              0,
              2,
            ),
          );
        else warn("请点选具体版本确认。");
        break;
      case "evidence.refs":
        record({
          text: value.refs.length
            ? features.simulatedCatalog === false
              ? "站内资料 · 已审核"
              : "站内资料 · 模拟词卡"
            : "库内暂无可靠依据。",
          refs: value.refs,
        });
        break;
      case "clarify":
        record({
          text:
            value === "budget"
              ? "预算是多少？"
              : value === "endpoint"
                ? "要改上限还是下限？"
                : "请确认具体版本。",
          clarify: value,
        });
    }
  };
}
