import type {
  Criteria,
  Highlight,
  MemoryLedger,
  MemoryTurnSummary,
  PendingConfirmation,
  PreviewHandover,
} from "../features/catalog/types";

const encoder = new TextEncoder();
const maxBytes = 8192;
const maxTurns = 6;
const maxSummaryChars = 240;

function emptyLedger(): MemoryLedger {
  return {
    schemaVersion: 1,
    funnelStage: "DISCOVERING",
    rejectedVersionIds: [],
    declinedTradeoffs: [],
    confirmedTradeoffs: [],
    askedClarifications: [],
    negativeExclusions: [],
    pendingConfirmations: [],
    recentTurns: [],
    staleVersionIds: [],
    stalePassageIds: [],
    catalogRevision: "",
  };
}

// 和服务端保持相同的 UTF-8 预算。只从最旧摘要开始腾空间，不能截断提议或排除条件。
export function compactLedger(
  input: Partial<MemoryLedger> = {},
  turn?: MemoryTurnSummary,
): MemoryLedger {
  const ledger = { ...emptyLedger(), ...input };
  const recent = ledger.recentTurns.slice(turn ? 1 - maxTurns : -maxTurns);
  if (turn) recent.push(turn);
  ledger.recentTurns = recent.map((entry) => ({
    ...entry,
    summary: Array.from(entry.summary).slice(0, maxSummaryChars).join(""),
  }));
  while (encoder.encode(JSON.stringify(ledger)).byteLength > maxBytes) {
    if (!ledger.recentTurns.length)
      throw new RangeError("记忆账本超过 8192 字节");
    ledger.recentTurns.shift();
  }
  return ledger;
}

function record(value: unknown): value is Record<string, unknown> {
  return !!value && typeof value === "object" && !Array.isArray(value);
}

function strings(value: unknown): value is string[] {
  return Array.isArray(value) && value.every((id) => typeof id === "string");
}

function validRevision(value: unknown): value is number {
  return typeof value === "number" && Number.isSafeInteger(value) && value >= 0;
}

function validDiff(value: unknown) {
  return (
    record(value) &&
    ["minFen", "maxFen", "priceFen", "subtotalFen"].every(
      (key) => value[key] == null || validRevision(value[key]),
    )
  );
}

export function parseConfirmation(
  input: unknown,
): PendingConfirmation | undefined {
  if (!record(input)) return;
  const {
    proposalId,
    kind,
    expiresAtRevision,
    catalogRevision,
    payloadHash,
    status = "pending",
    payload = {},
  } = input;
  if (
    typeof proposalId !== "string" ||
    !proposalId ||
    !(
      kind === "switch_tradeoff" ||
      kind === "replace_handpicked" ||
      kind === "clear_category" ||
      kind === "select_version"
    ) ||
    !validRevision(expiresAtRevision) ||
    typeof catalogRevision !== "string" ||
    typeof payloadHash !== "string" ||
    !payloadHash ||
    !(
      status === "pending" ||
      status === "accepted" ||
      status === "rejected" ||
      status === "expired"
    ) ||
    !record(payload)
  )
    return;
  return {
    proposalId,
    kind,
    expiresAtRevision,
    catalogRevision,
    payloadHash,
    status,
    payload: payload as PendingConfirmation["payload"],
  };
}

// 存储和 SSE 都是 JSON 边界。坏账本独立丢弃，不能影响手选、购物车或当前对话。
export function parseLedger(input: unknown): MemoryLedger | undefined {
  if (!record(input)) return;
  const defaults = emptyLedger();
  if (!Object.keys(input).every((key) => Object.hasOwn(defaults, key))) return;
  const ledger = { ...defaults, ...input };
  if (
    ledger.schemaVersion !== 1 ||
    typeof ledger.catalogRevision !== "string" ||
    ![
      "DISCOVERING",
      "NARROWING",
      "COMPARING",
      "RESOLVING_TRADEOFF",
      "DECIDED",
    ].includes(ledger.funnelStage) ||
    ![
      ledger.rejectedVersionIds,
      ledger.declinedTradeoffs,
      ledger.confirmedTradeoffs,
      ledger.askedClarifications,
      ledger.staleVersionIds,
      ledger.stalePassageIds,
    ].every(strings) ||
    !Array.isArray(ledger.pendingConfirmations) ||
    !Array.isArray(ledger.negativeExclusions) ||
    !Array.isArray(ledger.recentTurns)
  )
    return;
  const confirmations = ledger.pendingConfirmations.map(parseConfirmation);
  if (!confirmations.every((p) => p !== undefined)) return;
  if (
    new Set(confirmations.map((p) => p.proposalId)).size !==
    confirmations.length
  )
    return;
  ledger.pendingConfirmations = confirmations;
  if (
    !ledger.negativeExclusions.every(
      (e) =>
        e &&
        [
          "color",
          "switchType",
          "caseMaterial",
          "mountStructure",
          "layout",
          "brand",
          "versionId",
        ].includes(e.field) &&
        typeof e.value === "string" &&
        (e.reason === undefined || typeof e.reason === "string"),
    )
  )
    return;
  ledger.negativeExclusions = ledger.negativeExclusions.map(
    ({ field, value, reason = "" }) => ({ field, value, reason }),
  );
  if (
    !ledger.recentTurns.every(
      (t) =>
        t &&
        typeof t.turnId === "string" &&
        typeof t.intent === "string" &&
        typeof t.summary === "string" &&
        (t.criteriaDiff === undefined || validDiff(t.criteriaDiff)) &&
        (t.resolvedVersionIds === undefined || strings(t.resolvedVersionIds)) &&
        (t.citedPassageIds === undefined || strings(t.citedPassageIds)),
    )
  )
    return;
  ledger.recentTurns = ledger.recentTurns.map(
    ({
      turnId,
      intent,
      summary,
      criteriaDiff = {},
      resolvedVersionIds = [],
      citedPassageIds = [],
    }) => ({
      turnId,
      intent,
      summary,
      criteriaDiff,
      resolvedVersionIds,
      citedPassageIds,
    }),
  );
  try {
    return compactLedger(ledger);
  } catch {
    return;
  }
}

function sameProposal(a: PendingConfirmation, b: PendingConfirmation) {
  return (
    a.proposalId === b.proposalId &&
    a.expiresAtRevision === b.expiresAtRevision &&
    a.payloadHash === b.payloadHash &&
    a.catalogRevision === b.catalogRevision &&
    a.kind === b.kind
  );
}

// 重连、乱序或刷新都不能复活已消费按钮，同一编号也不能换成另一份载荷。
export function mergeLedger(
  current: MemoryLedger | undefined,
  incoming: unknown,
) {
  const next = parseLedger(incoming);
  if (!next) return current;
  if (!current?.pendingConfirmations.length) return next;
  const proposals = new Map(
    next.pendingConfirmations.map((p) => [p.proposalId, p]),
  );
  for (const old of current.pendingConfirmations) {
    const updated = proposals.get(old.proposalId);
    if (old.status !== "pending" || !updated || !sameProposal(old, updated))
      proposals.set(old.proposalId, old);
  }
  return (
    parseLedger({ ...next, pendingConfirmations: [...proposals.values()] }) ??
    current
  );
}

function expired(
  p: PendingConfirmation,
  revision: number,
  catalogRevision?: string,
) {
  return (
    !validRevision(revision) ||
    revision > p.expiresAtRevision ||
    (!!catalogRevision && p.catalogRevision !== catalogRevision)
  );
}

export function ledgerForRevision(
  ledger: MemoryLedger | undefined,
  revision: number,
  catalogRevision = ledger?.catalogRevision,
): MemoryLedger | undefined {
  const stale = (entry: PendingConfirmation) =>
    entry.status === "pending" && expired(entry, revision, catalogRevision);
  if (!ledger?.pendingConfirmations.some(stale)) return ledger;
  return {
    ...ledger,
    pendingConfirmations: ledger.pendingConfirmations.map((entry) =>
      stale(entry) ? { ...entry, status: "expired" } : entry,
    ),
  };
}

export function proposeConfirmation(
  ledger: MemoryLedger | undefined,
  pending: PendingConfirmation,
  revision: number,
  catalogRevision = ledger?.catalogRevision,
): MemoryLedger | undefined {
  const proposal = parseConfirmation(pending);
  if (
    !proposal ||
    proposal.status !== "pending" ||
    expired(proposal, revision, catalogRevision)
  )
    return;
  const existing = ledger?.pendingConfirmations.find(
    (p) => p.proposalId === proposal.proposalId,
  );
  if (existing)
    return existing.status === "pending" && sameProposal(existing, proposal)
      ? ledger
      : undefined;
  return parseLedger({
    catalogRevision: proposal.catalogRevision,
    ...ledger,
    pendingConfirmations: [...(ledger?.pendingConfirmations ?? []), proposal],
  });
}

export function resolveConfirmation(
  ledger: MemoryLedger | undefined,
  pending: PendingConfirmation,
  accept: boolean,
  revision: number,
  catalogRevision = ledger?.catalogRevision,
) {
  if (!ledger) return;
  const found = ledger.pendingConfirmations.find((p) =>
    sameProposal(p, pending),
  );
  if (!found || found.status !== "pending") return;
  const status = expired(found, revision, catalogRevision)
    ? "expired"
    : accept
      ? "accepted"
      : "rejected";
  const next = parseLedger({
    ...ledger,
    pendingConfirmations: ledger.pendingConfirmations.map((p) =>
      p === found ? { ...p, status } : p,
    ),
  });
  if (next) return { ledger: next, applied: status === "accepted" };
}

export function previewHandover(
  criteriaRevision: number,
  criteria: Criteria,
  transcript: string,
  confirmed: boolean,
  highlights: Highlight[] = [],
): PreviewHandover {
  const inferred = highlights.filter(
    ({ source, field }) =>
      source === "inferred" && criteria[field as keyof Criteria] != null,
  );
  return {
    criteriaRevision,
    criteria: structuredClone(criteria),
    transcript,
    confirmed,
    inferredFields: [...new Set(inferred.map(({ field }) => field))],
  };
}
