import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { createRequire } from "node:module";
import { test } from "node:test";
import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import ts from "typescript";

// 只在内存中暴露 Reference，用已回查的状态渲染真实 JSX。
const file = new URL("./src/features/agent/MessageBubble.tsx", import.meta.url);
const require = createRequire(file);
const { outputText } = ts.transpileModule(
  readFileSync(file, "utf8") + "\nexport { Reference };",
  {
    fileName: "MessageBubble.tsx",
    compilerOptions: {
      target: ts.ScriptTarget.ES2023,
      module: ts.ModuleKind.CommonJS,
      jsx: ts.JsxEmit.ReactJSX,
    },
  },
);

function render(body) {
  const evidence = { summary: "摘要", claimIds: ["C1"], body };
  const exports = {};
  const react = { ...require("react"), useState: () => [evidence] };
  new Function("exports", "require", outputText)(exports, (id) =>
    id === "react" ? react : id.startsWith(".") ? {} : require(id),
  );
  return renderToStaticMarkup(
    createElement(exports.Reference, { sourceId: "S1", passageId: "P1" }),
  );
}

test("知识正文始终以可见纯文本展示，来源与依据仍可展开", () => {
  const html = render("仅限 30 cm <em>实测</em>");
  assert.match(html, /摘要.*仅限 30 cm &lt;em&gt;实测&lt;\/em&gt;.*<details/s);
  assert.match(html, /<summary>.*S1.*<\/summary>.*P1.*C1/s);
});

test("缺失、空白或重复的正文不增加段落", () => {
  for (const body of ["", "  \n", "  摘要  "]) {
    assert.equal(render(body), render(undefined));
  }
});
