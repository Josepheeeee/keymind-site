import type { Appearance3D } from "../keyboard3d/types";

export const cats = { keyboard: "键盘", keycap: "键帽", switch: "轴体" };
export type Category = keyof typeof cats;
export type Criteria = {
  minFen?: number | null;
  maxFen?: number | null;
  requiredQty?: number;
  wireless?: "must" | "wired_only" | null;
  numpad?: boolean | null;
  layout?: string | null;
  quiet?: boolean | null;
  switchType?:
    "linear" | "tactile" | "clicky" | "magnetic" | "low_profile" | null;
  caseMaterial?: "aluminum" | "plastic" | "pc" | "acrylic" | "wood" | null;
  mountStructure?: "gasket" | "top" | "tray" | "leaf_spring" | null;
  connectivity?: "wired_only" | "dual_mode" | "tri_mode" | "wireless" | null;
  hasKnob?: boolean | null;
  hasScreen?: boolean | null;
  colors?: string[];
  material?: string | null;
  preference?: "quiet" | "price" | "price_desc" | null;
  equalPriorityGroups?: ("quiet" | "price")[][];
};
export type SpecChip = { key: string; label: string; filter?: Criteria };
export type CoreSpec = {
  labelZh: string;
  value: string | number | boolean | null;
  raw: string | null;
  unit: string | null;
  unknown: boolean;
};
export type AudioClip = {
  id: string;
  label: string;
  url: string;
  durationSec: number | null;
  sourceBvid: string | null;
  startSec: number | null;
  endSec: number | null;
};
export type Narrative = {
  text: string;
  quote: string | null;
  sourceBvid: string | null;
  sourceTs: string | null;
};
type EvidenceSource = {
  inherited_from_model: 0 | 1;
  source_bvid: string | null;
  source_ts: string | null;
  quote: string | null;
};
export type MatchedEvidence = {
  attributes: (EvidenceSource & {
    version_id: string;
    canonical_key: string;
    value_raw: string;
    value_norm_num: number | null;
    value_norm_num_max: number | null;
    value_norm_str: string | null;
    unit: string | null;
  })[];
  narratives: (EvidenceSource & { facet: string; text: string })[];
};
export type PriceBasis = "video_estimate" | "official_verified" | "unknown";
export type Item = {
  versionId: string;
  name: string;
  category: Category;
  color: string;
  subtotalFen: number | null;
  priceFen: number | null;
  units: number;
  packSize: number;
  source: "website" | "flagship" | PriceBasis | null;
  reason?: string | null;
  layout?: string | null;
  colorFamily?: string | null;
  switchName?: string | null;
  material?: string | null;
  wireless?: boolean | null;
  numpad?: boolean | null;
  quiet?: boolean | null;
  dba?: number | null;
  condition?: string | null;
  recording?: string | null;
  photo?: string | null;
  curve?: string | null;
  configuration?: string | null;
  coverage?: string | null;
  simulated?: boolean;
  verifiedAt?: string | null;
  modelId?: string;
  brand?: string;
  modelName?: string;
  variantLabel?: string;
  priceMinFen?: number | null;
  priceMaxFen?: number | null;
  priceBasis?: PriceBasis;
  coreSpecs?: Record<string, CoreSpec>;
  unknownCoreFields?: string[];
  longTailSpecs?: { key: string; value: string }[];
  narratives?: {
    soundImpression: Narrative[];
    pros: Narrative[];
    cons: Narrative[];
  };
  audioClips?: AudioClip[];
  appearance3d?: Appearance3D;
  studioRenderUrl?: string | null;
  realPhotoUrl?: string | null;
  photoLevel?: "color_match" | "model_ref" | "none";
  matchTier?: "confirmed" | "lenient_unknown";
  matchSummary?: string;
  matchedEvidence?: MatchedEvidence;
  unknownWarnings?: string[];
  [key: string]: unknown;
};
export type Highlight = {
  field: string;
  spanText: string;
  start: number;
  end: number;
  source: "explicit" | "inferred";
};
export type PreviewHandover = {
  criteriaRevision: number;
  criteria: Criteria;
  transcript: string;
  confirmed: boolean;
  inferredFields: string[];
};
export type RelaxationOption = {
  dimension: string;
  label: string;
  relaxedCriteria?: Criteria;
  matchCount: number;
  deltaSummary: string;
};
type JsonValue =
  string | number | boolean | null | JsonValue[] | { [key: string]: JsonValue };
export type PendingConfirmation = {
  proposalId: string;
  kind:
    | "switch_tradeoff"
    | "replace_handpicked"
    | "clear_category"
    | "select_version";
  expiresAtRevision: number;
  catalogRevision: string;
  payloadHash: string;
  status: "pending" | "accepted" | "rejected" | "expired";
  payload: Record<string, JsonValue>;
};
export type MemoryTurnSummary = {
  turnId: string;
  intent: string;
  resolvedVersionIds: string[];
  criteriaDiff: Record<string, JsonValue>;
  citedPassageIds: string[];
  summary: string;
};
export type MemoryLedger = {
  schemaVersion: 1;
  funnelStage:
    | "DISCOVERING"
    | "NARROWING"
    | "COMPARING"
    | "RESOLVING_TRADEOFF"
    | "DECIDED";
  rejectedVersionIds: string[];
  declinedTradeoffs: string[];
  confirmedTradeoffs: string[];
  askedClarifications: string[];
  negativeExclusions: {
    field:
      | "color"
      | "switchType"
      | "caseMaterial"
      | "mountStructure"
      | "layout"
      | "brand"
      | "versionId";
    value: string;
    reason: string;
  }[];
  pendingConfirmations: PendingConfirmation[];
  recentTurns: MemoryTurnSummary[];
  staleVersionIds: string[];
  stalePassageIds: string[];
  catalogRevision: string;
};
export type KnowledgeCardItem = {
  title: string;
  summary: string;
  category: string;
  sourceId: string;
  passageId: string;
};
export type KnowledgeCard = {
  query: string;
  spanStart?: number;
  spanEnd?: number;
  status: "ok" | "empty";
  simulated?: boolean;
  items: KnowledgeCardItem[];
};
export type VoiceAction = {
  actionKey: string;
  spanStart?: number;
  spanEnd?: number;
} & (
  | { kind: "play"; versionId: string; name: string }
  | { kind: "compare"; result: Result }
  | { kind: "clarify"; text: string }
);
export type Result = {
  memoryLedger?: MemoryLedger;
  relaxationOptions?: RelaxationOption[];
  status?: "ok" | "empty" | "coming_soon";
  categoryStatus?: "ready" | "coming_soon";
  catalogRevision?: string;
  knowledgeCard?: KnowledgeCard | null;
  voiceAction?: VoiceAction | null;
  highlights?: Highlight[];
  semanticPending?: boolean;
  hint?: string | null;
  tradeoff?: string;
  items: Item[];
  total: number;
  catalogSize?: number;
  criteria: Criteria;
  checked: number;
  alternative?: Item | null;
  difference: { priceFen: number | null; dba: number | null };
  excluded: Record<string, number>;
};
export type Message = {
  clarify?: string;
  text: string;
  result?: Result;
  refs?: { summary: string; sourceId: string; passageId: string }[];
};
export type Task = {
  memoryLedger?: MemoryLedger;
  query?: string;
  cart?: Item[];
  category: Category;
  c: Criteria;
  page: number;
  picks: string[];
  chosen?: string;
  history: Message[];
  keep: boolean;
  at: number;
  y: number;
  sessionId: string;
  compare: boolean;
};

export type FeatureFlags = {
  catalogMode?: "legacy" | "v3";
  mediaReview?: boolean;
  semanticPreview?: boolean;
  simulatedCatalog?: boolean;
  catalogRevision?: string;
  agent: boolean;
  voice: boolean;
  voiceMode: "local" | "cloud" | null;
  voiceModel: string | null;
  voiceLog: boolean;
};
export type Proposal = Result & {
  pendingConfirmation?: PendingConfirmation;
  confirm: {
    old: string;
    new: string;
    difference: Result["difference"];
    newQuiet: boolean;
  };
};
export type FeedbackKind = "missing" | "playback" | "correction";
