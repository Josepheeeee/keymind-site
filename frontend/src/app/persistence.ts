import type { Category, FeatureFlags, Task } from "../features/catalog/types";
import { parseLedger } from "./ledger.ts";

const VALID_CATEGORIES: ReadonlySet<string> = new Set<Category>([
  "keyboard",
  "keycap",
  "switch",
]);

export const fresh = (): Task => ({
  category: "keyboard",
  c: {},
  page: 1,
  picks: [],
  history: [],
  keep: false,
  at: Date.now(),
  y: 0,
  sessionId: crypto.randomUUID(),
  compare: false,
});
type CatalogMode = FeatureFlags["catalogMode"];
const storageKey = (mode: CatalogMode) =>
  mode === "v3" ? "keymind.v3" : "keymind.v2";
const MAX_AGE_MS = 90 * 86400000;

function isValidTask(value: unknown): value is Task {
  if (!value || typeof value !== "object") return false;
  const task = value as Record<string, unknown>;
  return (
    typeof task.category === "string" &&
    VALID_CATEGORIES.has(task.category) &&
    !!task.c &&
    typeof task.c === "object" &&
    !Array.isArray(task.c) &&
    typeof task.page === "number" &&
    Number.isInteger(task.page) &&
    task.page >= 1 &&
    Array.isArray(task.picks) &&
    Array.isArray(task.history) &&
    (task.cart === undefined || Array.isArray(task.cart)) &&
    typeof task.keep === "boolean" &&
    typeof task.at === "number" &&
    Number.isFinite(task.at) &&
    typeof task.y === "number" &&
    Number.isFinite(task.y) &&
    typeof task.sessionId === "string" &&
    task.sessionId.length > 0 &&
    typeof task.compare === "boolean"
  );
}

function withCompactLedger(task: Task): Task {
  if (task.memoryLedger === undefined) return task;
  const { memoryLedger, ...rest } = task;
  const ledger = parseLedger(memoryLedger);
  return ledger ? { ...rest, memoryLedger: ledger } : rest;
}

export function restore(mode?: CatalogMode) {
  const key = storageKey(mode);
  try {
    // 旧任务的当前条件和历史结果都可能带有已下线的实录筛选。
    const task: unknown = JSON.parse(
      localStorage.getItem(key) || "null",
      (key, value) => (key === "hasAudio" ? undefined : value),
    );
    if (isValidTask(task) && (task.keep || Date.now() - task.at < MAX_AGE_MS))
      return withCompactLedger(task);
    localStorage.removeItem(key);
  } catch {
    // 忽略受限存储或损坏缓存，安全退回初始工作区。
  }
  return fresh();
}

export function persist(task: Task, mode?: CatalogMode) {
  localStorage.setItem(
    storageKey(mode),
    JSON.stringify(withCompactLedger(task)),
  );
}
export function persistScroll(y: number, mode?: CatalogMode) {
  const key = storageKey(mode);
  try {
    const raw = localStorage.getItem(key);
    if (!raw) return;
    const saved = JSON.parse(raw);
    if (saved && typeof saved === "object" && saved.y !== y) {
      localStorage.setItem(key, JSON.stringify({ ...saved, y }));
    }
  } catch {
    // 被动滚动写入失败不影响前台交互。
  }
}
export function forget(mode?: CatalogMode) {
  localStorage.removeItem(storageKey(mode));
}
