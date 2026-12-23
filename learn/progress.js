// 学习进度只保存在各主线的 Markdown 任务中。看板表格可以随时重新生成。
const fs = require("node:fs");
const path = require("node:path");
const order = ["PRODUCT", "PY", "WEB", "DATA", "AGENT", "RAG", "HARNESS", "EVAL", "OPS"];
const markers = /<!-- board:start -->[\s\S]*?<!-- board:end -->/;
const taskLine = /^- \[([ xX])\] ([A-Z]+-\d+) (▶ )?\*\*(.+?)\*\*/;

function loadTrack(folder, code) {
  const file = path.join(folder, code + ".md");
  const source = fs.readFileSync(file, "utf8");
  const lines = source.split("\n");
  const name = lines[0].match(/^# (.+)/)?.[1].trim();
  const tasks = [];
  let fence = "";
  lines.forEach((line, index) => {
    const marker = line.match(/^(`{3,}|~{3,})/)?.[1];
    if (marker) {
      if (!fence) fence = marker;
      else if (marker === fence) fence = "";
      return;
    }
    if (fence || !/^- \[[ xX]\] /.test(line)) return;
    const match = line.match(taskLine);
    if (!match || !match[2].startsWith(code + "-")) {
      throw new Error(code + ".md 第 " + (index + 1) + " 行的任务格式有误");
    }
    const [, checked, id, active, label] = match;
    if (tasks.some(task => task.id === id)) throw new Error("任务编号重复 " + id);
    tasks.push({ index, id, label, done: checked !== " ", active: !!active && checked === " " });
  });
  if (!name || !tasks.length) throw new Error(code + ".md 缺少标题或任务");
  return { code, file, lines, name, tasks };
}

function summary(track) {
  const { name, code, tasks } = track;
  const count = tasks.filter(task => task.done).length;
  const active = tasks.filter(task => task.active);
  const next = active.length ? active : tasks.filter(task => !task.done).slice(0, 1);
  const status = count === tasks.length ? "已完成" : active.length ? "进行中" : count ? "可继续" : "未开始";
  const escape = text => text.replaceAll("|", "&#124;");
  const action = next.map(t => t.id + " " + escape(t.label)).join("<br>") || "全部完成";
  const bar = "▰".repeat(count) + "▱".repeat(tasks.length - count);
  return "| [" + escape(name) + "](" + code + ".md) | " + bar + " " + count + "/" + tasks.length +
    " | " + status + " | " + action + " |";
}

function update(folder, args) {
  const [action, id] = args;
  const changing = ["start", "done", "reset"].includes(action);
  if (changing ? args.length !== 2 : args.length && !(args.length === 1 && action === "--check")) {
    throw new Error("用法：node learn/progress.js [--check | start 编号 | done 编号 | reset 编号]");
  }
  const codes = fs.readdirSync(folder).filter(f => /^[A-Z]+\.md$/.test(f) && f !== "README.md")
    .map(f => f.slice(0, -3));
  const tracks = [...new Set([...order, ...codes.sort()])].filter(code => codes.includes(code))
    .map(code => loadTrack(folder, code));
  const board = path.join(folder, "README.md");
  const current = fs.readFileSync(board, "utf8");
  if (!markers.test(current) || !tracks.length) throw new Error("看板缺少标记或主线");
  let changed;
  if (changing) {
    changed = tracks.find(t => t.tasks.some(task => task.id === id));
    if (!changed) throw new Error("找不到任务 " + id);
    const task = changed.tasks.find(t => t.id === id);
    if (action === "start" && task.done) throw new Error("该任务已完成，需要重做请使用 reset");
    task.done = action === "done";
    task.active = action === "start";
    const prefix = "- [" + (task.done ? "x" : " ") + "] " + id + " " + (task.active ? "▶ " : "");
    changed.lines[task.index] = changed.lines[task.index].replace(/^- \[.\] \S+ (▶ )?/, prefix);
  }
  const rows = tracks.map(summary);
  const table = ["<!-- board:start -->", "| 主线 | 已完成 | 状态 | 继续 |", "|---|---|---|---|",
    ...rows, "<!-- board:end -->"].join(current.includes("\r\n") ? "\r\n" : "\n");
  const result = current.replace(markers, () => table);
  if (action === "--check" && result !== current) throw new Error("看板需要刷新，请运行 node learn/progress.js");
  if (changed) fs.writeFileSync(changed.file, changed.lines.join("\n"));
  if (result !== current) fs.writeFileSync(board, result);
  return rows;
}

if (require.main === module) {
  try {
    console.log(update(__dirname, process.argv.slice(2)).join("\n"));
  } catch (error) {
    console.error(error.message);
    process.exitCode = 1;
  }
}
module.exports = update;
