# KeyMind｜从一份需求到一个能长期修改的网站

一个可离线运行的机械键盘选购教学站。用六条模拟商品练习预算筛选、静音排序和双款对比。当前 v0.1 采用原生 HTML、CSS 和 JavaScript，AI 功能列入后续学习路线。

**快速体验**　下载或克隆仓库后双击 `public/index.html`。勾选“带数字区”，观察结果从四款变成一款。把预算改成 300 元，再取消“支持无线”，观察零结果如何恢复。

## 项目目录树

```text
keymind-site/
├── README.md            建站实操、目录与入门练习
├── PRD.md               用户需求和验收标准
├── 技术设计与架构.md      当前数据流与未来 AI 架构
├── 七阶段学习路线.md      12 周学习计划与 Globex 源码导读
├── 上线与维护.md          预览、发布、故障定位与回退
├── AGENTS.md            人工与 AI 开发协作约定
├── TASKS.md             开发任务和完成条件
├── CHANGELOG.md         版本变更记录
├── public/              网页发布目录
│   ├── index.html       页面和筛选表单
│   ├── style.css        桌面与手机布局
│   ├── catalog.js       六条模拟商品
│   ├── search.js        条件过滤与排序
│   └── app.js           交互、卡片和对比弹窗
├── tests/
│   └── search.test.js   数据校验与筛选回归测试
├── netlify.toml         测试命令与发布目录
└── .gitignore           本地配置与依赖排除规则
```

**开始维护**　先看 [协作约定](AGENTS.md)，从 [任务清单](TASKS.md) 选择一个改动，按 [PRD](PRD.md) 验收后更新 [变更记录](CHANGELOG.md)。

**从需求找到代码**　[技术设计与架构](技术设计与架构.md) 用预算从 500 元改到 499 元的例子说明数据流，列出需求、文件和测试的对应关系，并单独标明未来 AI 版的设计。

**从零学 Globex**　打开 [七阶段学习路线与 12 周计划](七阶段学习路线.md)，从 Python 筛选练习开始。每个阶段都有技术清单、Globex 源码位置、KeyMind 练习和验收任务。

第一次跟练用 3 个文件。打开 [PRD.md](PRD.md) 看网站要满足什么，双击 [public/index.html](public/index.html) 看效果，完成本页的改版练习后按 [上线与维护手册](上线与维护.md) 发布。所有命令都在本项目目录内执行，使用 Windows PowerShell。

**先理解三件事。** PRD 保存产品决策。代码把决策变成网页。部署平台把测试通过的网页发布到网址。仅修改 PRD 不会改变网站行为。配置好自动发布后，合并代码才会触发上线。

## 1. 一个网站从需求到上线要经过什么

| 步骤 | 你要亲手做什么 | 做到什么算完成 |
|---|---|---|
| 01 发现问题 | 找朋友复盘上一次买键盘的过程，观察他如何比较两款键盘 | 记下具体困难、现有办法和证据，把猜测单独标明 |
| 02 确定范围 | 写 [PRD 第 1、2 节](PRD.md)，只留一条用户能做完的任务 | 能一句话说明给谁用、解决什么、这版不做什么 |
| 03 画流程和原型 | 纸上画条件栏、商品卡、对比框，再画零结果和非法输入 | 请朋友指出如何选两款、如何修改条件、如何返回 |
| 04 定义验收 | 给每条需求编号，先手算小样本的预期结果 | 另一人能按 PRD 第 5 节判断通过或失败 |
| 05 设计实现 | 确定数据放哪、判断逻辑放哪、页面如何拿到结果 | 能解释为什么 500 元能看到 K04，499 元看不到 |
| 06 拆开发任务 | 每个任务写用户动作、相关文件、验收例子，单独开分支开发 | 一次只做一个改动，提交前能说清影响范围 |
| 07 本地开发 | 页面 → 样例数据 → 筛选和排序 → 交互 → 样式 | 不依赖公网即可完成选购与对比 |
| 08 测试与预览 | 跑自动测试，用手机和桌面检查界面，再用预览链接验收 | 正常、边界、异常和旧功能均符合 PRD |
| 09 发布 | 合并已确认的代码，查看部署日志，在正式网址复测 | 能找到上线版本、访问地址和上一个可恢复版本 |
| 10 维护迭代 | 记录反馈，复现错误，先补失败测试再修复 | 旧问题能被测试发现，新需求重新进入第 2 步 |

## 2. 先运行，再拆开看

用 VS Code 打开仓库根目录，按 Ctrl + 反引号打开终端。第一次可以直接双击 public 下的 index.html。想练习本地网站服务，可使用电脑已有的 Python 3。

~~~powershell
python -m http.server 8080 --bind 127.0.0.1 --directory public
~~~

浏览器打开 [http://127.0.0.1:8080](http://127.0.0.1:8080)。保存文件后刷新页面。终端按 Ctrl+C 关闭服务。端口被占用可将命令和地址里的 8080 一起改成 8081。服务只用于本机练习。

另开一个终端测试。项目没有 npm 依赖，运行测试需要 Node.js，建议使用 22 或 24。

~~~powershell
node --version
node --test tests/search.test.js
~~~

v0.1 应看到 6 项通过。测试验证数据和规则，页面交互仍需按 PRD 手动检查。

## 3. 从空白搭一遍的顺序

可以在旁边新建一个空的练习目录，分步复现。每做完一步就在浏览器确认一次，不必先学完所有语言。

| 顺序 | 参照文件 | 跟练动作 |
|---|---|---|
| 1 | [index.html](public/index.html) | 先写标题、一个金额输入框和空的结果区，理解网页结构 |
| 2 | [catalog.js](public/catalog.js) | 只抄两件商品，把它们放进数组，理解一条数据对应一个具体规格 |
| 3 | [search.js](public/search.js) | 写一个函数，接受商品数组和预算，返回价格小于等于预算的商品。先用 399、398 两个输入测试 |
| 4 | [app.js](public/app.js) | 读取输入，调用上一步函数，用循环把结果变成商品卡。为输入框绑定 input 事件，输入变化时重画 |
| 5 | [style.css](public/style.css) | 给结果区加网格，宽屏两列、小屏一列。用浏览器开发者工具切换手机尺寸 |
| 6 | [search.test.js](tests/search.test.js) | 把预算边界写成断言。试着把小于等于暂改成小于，确认 T01 失败，再恢复并复测 |

**一次输入怎样变成页面变化？** 浏览器载入 HTML，依次执行数据、检索和界面脚本。当你把 500 改成 499，app.js 的 render 读取表单，把数据传给 searchKeyboards。search.js 排除 K04，app.js 根据返回值重建卡片并清空对比，CSS 决定排版。这个过程全在浏览器发生。

按 F12 打开开发者工具。Console 查看报错，Network 刷新后检查 5 个静态文件是否加载，Sources 在 searchKeyboards 的第一行打断点。改预算后观察 budget、items 和 rows，再按 F8 继续。这是学习读代码最快的一次练习。

## 4. 亲手做一次小改版

### 练习 A · 默认预算改成 400 元

1. 先在独立副本中练习。把 PRD 的 R01 改为默认 400。T01 改成默认 K01、K03，手动输入 500 后才回到原四款。同步注明 T02、T04、T06 等依赖旧默认值的测试应先输入 500。
2. 打开 public/index.html，找到 name="budget" 对应的 value="500"，只改这一处为 400。保存并刷新。点恢复默认确认数字回到 400。
3. 测试文件里的 defaults 此时仍然模拟 500。可将其重命名为 scenario500，保留原有 500 元测试，再新增一条 400 元用例。实际 HTML 默认值要另外在浏览器检查。
4. 这一步可以体会为什么规则测试全绿，网页默认值仍可能写错。完成后恢复练习副本，或按新规则完整调整 PRD 和验收清单再发布。

### 练习 B · 让用户按配列筛选

对应 [PRD 的 C01](PRD.md)。这是留给你做的下一次改版，当前网页没有这个功能。

**先写测试。** 在 tests/search.test.js 文件末尾加入以下测试。此时运行测试应失败，因为搜索函数还不认识 layout。

~~~js
test("T09 配列和数字区取交集", () => {
  assert.deepEqual(ids({ layout: "75%" }), ["K01"]);
  assert.deepEqual(ids({ layout: "75%", numpad: true }), []);
  assert.deepEqual(ids({ layout: "98%", numpad: true }), ["K02"]);
});
~~~

**再改规则。** 在 search.js 函数的参数解构中加入 layout，把下面的判断和现有的无线、数字区条件用 && 连接。再次运行测试，确认 7 项均通过。

~~~js
(!layout || item.layout === layout)
~~~

**最后加页面入口。** 在 index.html 的 filters 表单内、恢复默认按钮前加入下面的标签。app.js 已使用 FormData 读取带 name 的表单字段。建议把 style.css 中的手机布局也检查一遍。

~~~html
<label>配列
  <select name="layout">
    <option value="">不限</option>
    <option>65%</option><option>75%</option>
    <option>TKL</option><option>98%</option>
  </select>
</label>
~~~

**验收。** 在浏览器重复 T09，特别检查更改配列会清空对比、恢复默认后回到不限。把改动和测试放在同一个提交中。

如果用 Codex 辅助开发，可以复制这段，再要求它逐个文件解释修改。

> 请阅读 PRD.md，仅实现 C01 配列筛选。先说明受影响的文件，再添加并运行 T09，确认失败原因后修改实现。保留现有规则，运行所有测试，并检查手机布局、空结果和恢复默认。告诉我每个文件为什么要改，以及如何亲手复测。先不要发布。

## 5. 后续哪些内容应该迁回 Globex

| 出现的真实需求 | 架构变化 | 原项目可参考位置 |
|---|---|---|
| 商品经常更新，需要多人维护 | 用数据库保存 SKU，FastAPI 提供商品查询，浏览器从接口取数据 | app/application/usecases/catalog_search.py |
| 页面越来越多，多个页面共用状态 | 将筛选栏、卡片、对比框拆成 React + TypeScript 组件 | frontend/src/components |
| 用户希望直接描述需求 | Agent 把自然语言转换成结构化参数，服务端继续严格检查价格和规格 | app/application/tools/product_search_tool.py |
| 用户要了解轴体差异及资料来源 | 引入可追溯知识库，记录证据与未知项 | app/application/tools/category_insight_tool.py |
| 上线后偶发请求失败 | 增加服务端日志、请求跟踪、超时和降级，保留普通筛选入口 | app/infrastructure/tracing.py |

迁移时先保留 T01 至 T05 作为行为基准。让前端和 Agent 调同一个后端检索服务，避免维护两套预算规则。完整 Globex 还需要 Commerce、Knowledge、模型配置和持久化服务。当前静态发布流程仅覆盖本教学站。

## 6. 推荐学习顺序

1. [Datawhale Easy-Vibe 源码](https://github.com/datawhalechina/easy-vibe) 配合中文章节 [需求访谈](https://datawhalechina.github.io/easy-vibe/zh-cn/stage-1/appendix-mom-test/)、[交互原型](https://datawhalechina.github.io/easy-vibe/zh-cn/stage-1/building-prototype/)、[全栈开发与部署](https://datawhalechina.github.io/easy-vibe/zh-cn/stage-2/)。每读一章，就对照本项目交付一个东西。
2. [Markdown PRD 模板](https://github.com/todd-valentine/ProductRequirementsDocumentSample) 适合对照检查目标、范围、用户故事和验收。
3. [GitHub Skills 入门](https://github.com/skills/introduction-to-github) 练分支、提交和合并，再做本页练习 B。
4. [Full Stack Open 中文课程](https://fullstackopen.com/zh/) 学习 React 与前后端通信。[FastAPI 中文教程](https://fastapi.tiangolo.com/zh/tutorial/) 学 Python 接口。[FastAPI 全栈模板](https://github.com/fastapi/full-stack-fastapi-template) 用来参考工程目录，等需要后端时再研究。
