const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const os = require("node:os");
const path = require("node:path");
const update = require("../learn/progress.js");

// 在独立临时目录中验证，绝不改写学习者的真实进度。
function setup(t) {
  const folder = fs.mkdtempSync(path.join(os.tmpdir(), "keymind-progress-"));
  t.after(() => fs.rmSync(folder, { recursive: true, force: true }));
  const file = name => path.join(folder, name + ".md");
  const write = (name, value) => fs.writeFileSync(file(name), value);
  const read = name => fs.readFileSync(file(name), "utf8");
  write("README", "页首\n<!-- board:start -->\n<!-- board:end -->\n页尾");
  write("PY", "# Python\n- [ ] PY-01 **预算** 练习\n- [ ] PY-02 **排序**\n\n- [我的笔记](example.md)\n");
  write("WEB", "# 网页\n- [ ] WEB-01 **输入**\n");
  return { read, write, run: (...args) => update(folder, args) };
}

test("多条主线独立推进，支持跳选、勾选、重置并保留笔记", t => {
  const { run, read } = setup(t);
  const old = read("PY");
  run("start", "PY-02");
  run("start", "WEB-01");
  assert.match(read("README"), /0\/2 .*进行中.*PY-02/);
  assert.match(read("README"), /0\/1 .*进行中.*WEB-01/);
  run("done", "PY-02");
  assert.match(read("README"), /1\/2 .*可继续.*PY-01/);
  run("done", "PY-01");
  assert.match(read("README"), /2\/2 .*已完成/);
  assert.throws(() => run("start", "PY-01"));
  run("reset", "PY-01");
  run("reset", "PY-02");
  assert.equal(read("PY"), old);
  assert.match(read("README"), /^页首[\s\S]+页尾$/);
});

test("手动勾选和新增主线后可刷新，代码示例不计入进度", t => {
  const { run, write, read } = setup(t);
  run();
  write("PY", read("PY").replace("[ ]", "[x]"));
  write("UX", "# 设计\n- [ ] UX-01 **空状态**\n~~~markdown\n- [x] UX-02 **示例**\n~~~\n");
  assert.throws(() => run("--check"));
  assert.equal(run().length, 3);
  assert.match(read("README"), /1\/2 .*PY-02/);
  assert.match(read("README"), /0\/1 .*UX-01/);
  run("--check");
});

test("错误编号和重复编号均不修改记录", t => {
  const { run, read, write } = setup(t);
  const old = read("PY");
  assert.throws(() => run("done", "PY-99"));
  assert.equal(read("PY"), old);
  write("WEB", read("WEB").repeat(2));
  assert.throws(() => run("done", "PY-01"), /重复/);
  assert.equal(read("PY"), old);
});
