# KeyMind 领域词汇表

KeyMind 是面向机械键盘、键帽与轴体的选购工作台，以实时语音「边说边筛」、受控嵌入式导购与可核验双列对比为核心闭环。本文档定义仓库内统一的领域概念与禁用同义词，不包含任何实现细节。

## 商品与筛选

**Catalog Version（商品版本）**:
商品目录中可独立核价、参数比对与试听的最小实体，以稳定编号 `versionId`（如 `K01`）标识；下架或快照变更后视为不可用。
_Avoid_: Item, Product, Row

**Filter Criteria（筛选条件）**:
用户在当前品类下生效的结构化硬约束集合（如预算上下限、配列、无线、静音轴、整包颗数与偏好）。
_Avoid_: c, filters, query

**Voice Draft（语音草稿）**:
开麦期间由实时语音转写与预览生成的临时 **Filter Criteria** 与候选快照；只读展示，不写入本机历史，也不覆盖用户本轮手动锁定的字段。
_Avoid_: preview, active, draftList

## 对比与选购

**Handpicked Pair（手选对比）**:
用户主动挑入对比栏的最多 2 个 **Catalog Version**，用于全屏双列核对，对智能体严格只读。
_Avoid_: picks, pair, compare

**Temporary Pair（临时对比）**:
单次对话或局部指令内生成的双列对照结果，用于辅助取舍，须经用户显式确认后才可写入 **Handpicked Pair**。
_Avoid_: pair, compare card

**Chosen Version（选定版本）**:
用户最终拍板选中的单个 **Catalog Version**。
_Avoid_: pick, selected

**Shopping Cart（参考购物车）**:
用户暂存意向 **Catalog Version** 及其入车时刻参考价的本机清单，不承担下单与支付结算。
_Avoid_: order, bag

## 会话与证据

**Workspace Session（本机工作区）**:
浏览器本地持久化的选购容器，保存当前品类、**Filter Criteria**、**Handpicked Pair**、**Chosen Version**、**Shopping Cart** 与对话记录，默认保留 90 天。
_Avoid_: Task

**Conversation Turn（对话轮次）**:
由一次用户输入及其对应的助手回复、**Evidence Reference** 或 **Temporary Pair** 构成的完整交互单元。
_Avoid_: turnId（单次请求标识统一称 RunId）

**Evidence Reference（知识出处）**:
支撑导购参数解释的可回查知识库条目引用，失效或撤销时不再复述旧摘要。
_Avoid_: citation, doc, source
