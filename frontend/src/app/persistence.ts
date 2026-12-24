import type { Task, Mode } from "../features/catalog/types";
import { id } from "../services/api";
export const fresh = (): Task => ({
  category: "keyboard",
  c: {},
  page: 1,
  picks: [],
  history: [],
  keep: false,
  at: Date.now(),
  y: 0,
  sessionId: id(),
  compare: false,
});
const key = "keymind.v2";
export function restore() {
  try {
    const task = JSON.parse(localStorage.getItem(key) || "null");
    if (
      task?.c &&
      Array.isArray(task.picks) &&
      Array.isArray(task.history) &&
      (task.keep || Date.now() - task.at < 90 * 86400000)
    )
      return task as Task;
    localStorage.removeItem(key);
  } catch {}
  return fresh();
}

export function persist(mode: Mode, task: Task) {
  if (mode === "normal") localStorage.setItem(key, JSON.stringify(task));
}
export function forget() {
  localStorage.removeItem(key);
}
