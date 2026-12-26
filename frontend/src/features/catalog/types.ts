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
  colors?: string[];
  material?: string | null;
  preference?: "quiet" | "price" | "price_desc" | null;
  equalPriorityGroups?: string[][];
};
export type Item = {
  versionId: string;
  name: string;
  category: Category;
  color: string;
  subtotalFen: number | null;
  priceFen: number | null;
  units: number;
  packSize: number;
  source: string;
  reason?: string;
  dba?: number | null;
  condition?: string;
  recording?: string;
  photo?: string;
  curve?: string;
  configuration?: string;
  coverage?: string;
  simulated?: boolean;
  verifiedAt?: string;
  [key: string]: unknown;
};
export type Highlight = {
  field: string;
  spanText: string;
  start: number;
  end: number;
  source: "explicit" | "inferred";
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
  alternative?: Item;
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
  confirm: {
    old: string;
    new: string;
    difference: Result["difference"];
    newQuiet: boolean;
  };
};
export type FeedbackKind = "missing" | "playback" | "correction";
