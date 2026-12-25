# KeyMind 知识库维护

[站内规则](rule.json)记录测量和核价口径，[技术百科](official.json)解释原理和适配，[社区用语](community.json)只解释主观感受。所有条款（包括草稿）都在[来源台账](sources.json)登记。正文保留单位、条件和例外。词卡不能替代具体商品库的核价、实测或兼容清单。

## 登记与复核

1. 每个来源只登记一个稳定的 `sourceId`。填写 `publisher`、`sourceType` 和定位信息。站内资料用 `internal_rule` 与 `repoPath`（仓库相对路径加 #章节或卡号），外部用 `official_doc`、`authoritative_wiki` 或 `community_glossary` 与公开 HTTPS `url`。同一来源可用于多个段落。
2. 打开原文逐条核实。用 `evidenceExcerpt` 写支持结论的要点，`notes` 写版本、分歧或复核原因。记录 `verifiedAt`（YYYY-MM-DD）。核实通过用 `verified`，遇到拦截用 `blocked_or_403` 并记录尝试日期，待核用 `pending`。没有读到原文时证据留空，未尝试时日期留空。禁止用搜索摘要替代核实。
3. 新条款先写 `draft`。词卡的 `source` 与台账地址完全一致，其他依据放入 `supportingSourceIds`。主来源与补充来源全部核验后才可改为 `published`。以 `sourceId` 和 `passageId` 联合引用，`claimIds` 标识条款断言。社区摘要必须保留主观感受不能替代实测 dBA 或商品事实的说明。
4. 复核失效时先按[维护手册](../docs/上线与维护.md)撤销，再降为草稿并同步更新题集。离线校验检查字段、关联、状态、仓库路径和链接格式，不联网判定内容真实性。构建机需具备[采集规范](../docs/商品详细参数采集规范.md)等被引用文档。

## 本机复测

在仓库根目录用 PowerShell 执行。导出文件留在忽略目录，默认联调库保持原样。

```powershell
.venv/Scripts/python -m backend.knowledge_build
.venv/Scripts/python -m backend.knowledge_eval
# 显式使用 .env 中的真实向量模型评估全部题目（支持 --rerank 与 --eval-file 独立留出集）
.venv/Scripts/python -m backend.knowledge_eval --live
.venv/Scripts/python -m unittest backend.test_retrieval
```

[题集](eval.tsv)按页面品类、目标段落编号和问题分列，`-` 表示应拒答。每个正式段落至少有一个正例，评测要求段落编号在本题集中可唯一定位。正例按前三条含目标计分，拒答按负例返回空列表计分。旧线性路径限制页面品类且不索引正文，不能把全部差异归因于 RRF。词法向量替身 `OfflineVectors` 和词项重排替身 `OfflineRank` 仅用于回归，部分题目参与调参。真实向量和重排效果需配置密钥后另行实测。
