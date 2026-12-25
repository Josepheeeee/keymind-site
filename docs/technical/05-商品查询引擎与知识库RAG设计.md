# 05 · 商品查询引擎与知识库 RAG 设计

[返回架构总纲](../技术设计与架构.md) · [02 多智能体编排](02-多智能体编排设计.md) · [04 Harness 护栏](04-Harness与安全护栏设计.md)

本章定义两大专家子智能体底层依赖的**确定性事实引擎**与**只读权威数据层**。核心铁律：**智能体负责理解与表达，确定性引擎负责算价、资格与出处核验。**

---

## 1. 确定性商品查询引擎（服务 `QueryAgent` 与手动总览）

手动总览、D 版双列对比与 `QueryAgent` **共用同一套 `CatalogQueryUseCase`**，确保用户在网站手选和在对话中提问永远看到完全一致的口径与计数。

### 1.1 五个只读查询能力

| 方法 | 调用方 | 职责与不变式 |
| :--- | :--- | :--- |
| `browse(category, criteria, page)` | 网站总览 | 按品类分页浏览，保留未知字段标记；启用预算时，“待核价”不命中 |
| `get_versions(version_ids)` | 详情、手选对比、`QueryAgent` | 按请求顺序返回指定版本的规格、官方参考价与同版证据；下架/缺价/超预算仍保留占位并说明状态 |
| `recommend(category, criteria)` | `QueryAgent` | 锁定同一 `catalogRevision` 遍历整个品类 → 硬条件过滤 → 偏好排序 → 返回合格总数、至多两款并排候选与 1 款备选 |
| `find_alternative(category, criteria, excluded_ids)` | `QueryAgent`（从手选两款进入） | 在同一快照内排除原两款与重复版本，按最新条件查找同类备选 |
| `compare_versions(left_id, right_id)` | D 版对比、`QueryAgent` | 按同一计价单位计算精确差价与字段级差异；缺一侧证据不算差值 |

### 1.2 核心领域规则（严禁在 Prompt 或前端重复实现）

1. **官方参考标价优先级（`PricePolicy`）**：
   - 所有金额统一以**人民币整数分（`Money`）**存储与运算，彻底避免浮点误差。
   - 同一 `versionId` **优先取品牌自有官网公开标价**；仅当已核实官网无该版本报价时，才采用经核验的品牌官方旗舰店公开标价。第三方报价不入库、不展示。
   - **整包计价**：轴体按 `ceil(required_qty / pack_size) * pack_price_fen` 计算参考小计；**运费不参与预算筛选**。
   - 过期、缺货、核价失败或缺少有效来源时标为 `待核价`，暂停参与正式推荐。
2. **硬条件资格检查（`Eligibility`）**：
   - 预算（`min_fen / max_fen` 含端点）、连接方式（`wireless: must / wired_only`）、独立数字区、配列、色系多选、静音轴硬要求取交集。
   - **缺失即未知**：任何硬条件字段为 `null`（未知）均视为不满足硬筛选，绝不把 `null` 视作 `0` 或通过。
3. **同级偏好排序（`Ranker`）**：
   - 仅在通过硬条件过滤的合格版本内排序，高偏好分不能抵消硬条件不达标。
   - 支持 **`equalPriorityGroups`**（例如 `[["quiet", "price"]]`）：用户同时要求“安静和便宜都要”时，禁止隐式加权，分别选取安静最优与价格最优的合格版本并排展示取舍，并输出可复核的同条件 dBA 与价差依据；无同条件实测声级时明确说明不可比。

---

## 2. 知识库与 RAG 检索设计（服务 `RAGAgent`）

`RAGAgent` 专门处理术语解释、轴体/键帽工艺、声级测试方法与站内规则追问，与商品查询引擎物理/逻辑解耦。

### 2.1 分层检索链路

```mermaid
flowchart LR
    Q["RAGAgent 查询\nquestion + category + term_hint"] --> Filter["元数据硬过滤\n状态=已发布 / 未撤销 / 有效期内"]
    Filter --> Card["1. 审核词卡精确/别名匹配\n（高频术语低延迟命中）"]
    Filter --> Hybrid["2. 混合召回（BM25 关键词 + Qdrant 向量）\n+ 可选重排（Rerank）"]
    Card --> Merge["去重合并（Top-K ≤ 3 完整条款）"]
    Hybrid --> Merge
    Merge --> Cite["RAGAgent 基于片段生成解释\n强制绑定 sourceId / passageId / claimIds"]
    Cite --> Verify["服务端引用核验\n确认编号有效、未撤销、未越界推论"]
```

[共享检索原语](../../backend/infrastructure/retrieval.py)只在知识检索接入。双参数调用保留品类限制，RAGAgent 传入 `cross_category=True` 后，对三品类的标题、关键词、摘要和正文检索。陌生英数编号不得借相似度命中。BM25 重合词、别名、余弦相似度（最低 0.62）各自筛选后，按各路名次从 1 起累加 `w/(60+rank)`，权重分别为 1、1.2、1。当前品类从已召回结果按融合次序抽出一列，权重 0.05。阈值和权重只经离线回归，需用真实模型校准。

向量通道限时 4 秒，失败时保留词法结果。按来源和段落去重后，最多取前 10 条交给可选重排，限时 1.5 秒，失败保留融合次序。每次外调后重新核验有效期、状态与撤销，最终交付最多 3 条。缓存仅存向量，按地址、模型、有效文本序列计算指纹，每次启动在内存重建 Qdrant 集合。

### 2.2 知识问答的四条安全底线

1. **知识库不覆盖商品事实**：若某篇评测文章提到旧价格或某把键盘很安静，绝不能覆盖自有商品库中的实时参考价或“缺实测声级”标记。
2. **强制出处与拒答**：每条断言须回指本次召回的 `sourceId / passageId`；无相关资料或两份有效资料冲突时，直接返回“库内暂无依据”或“资料存在分歧”，绝不编造或触发外站搜索。
3. **实时撤销生效**：资料发现错误时先写独立撤销记录，检索与展示前双校验撤销状态，确保被撤回的旧结论不会通过缓存或历史索引复现。
4. **严格只读与最小传输**：`RAGAgent` 无条件修改、无页面操作权限；单次仅传短问题与最多 3 段获准摘录，不传整段聊天历史或用户隐私信息。

---

## 3. 权威数据模型与离线维护边界

在线查询**严格只读**已发布的目录快照与知识快照，后台维护独立运行并通过门禁原子发布：

| 数据集合 | 核心实体与稳定主键 | 离线维护与发布门禁 |
| :--- | :--- | :--- |
| **自有商品目录库** | `CatalogSnapshot(catalog_revision)` → `Version(version_id, category)` → `OfficialOffer(offer_id, source_type, price_fen, verified_at)` + `MediaEvidence(evidence_id, kind, test_condition)` | 人工/授权采集 → 同版核价与站内实播测试 → **首发全量核验门禁**（任一首发版本缺字段、缺官方价、错版录音或混入虚构样本均阻断发布）→ 授权后原子切换发布快照，保留回退版本 |
| **已审核知识库** | `KnowledgeSnapshot(knowledge_revision)` → `Document(source_id, source_revision)` → `Passage(passage_id, category, text, revoked)` + Qdrant 向量索引 | 登记来源与适用范围 → 按完整条款切分（保留单位、例外与测试条件）→ 构建索引并跑引用回归 → 原子切换发布指针 |

---

## 4. 正式快照接入与回退

[离线构建器](../../backend/release.py) 独立核对冻结清单、三品类证据和审核摘录。按原始版本编号写入 SQLite，保留官网和旗舰店报价，由 Version.quote 统一核价。实物图、录音、轴体曲线按内容摘要命名，声级条件同时绑定设备、距离、环境和配置。一个修订包含商品、知识、媒体和检查报告，构建失败不替换已有修订。输入格式和维护命令见[上线与维护](../上线与维护.md)。

[只读存储](../../backend/infrastructure/store.py) 在启动时读取 KEYMIND_SNAPSHOT_DIR 下的 current.json，校验目标修订与文件摘要后以只读方式加载。未配置时保留 .local/sample.db 联调模式。两种模式的 snapshot() 均返回 (revision, versions, passages)。[装配入口](../../backend/composition.py) 按同一 revision 绑定媒体目录，智能体和 Harness 沿用原契约。

切换和回退在维护锁内原子替换包含当前及上一修订的单个指针，重启后生效。独立撤销清单按 sourceId 生效，回退时不会覆盖。[知识检索](../../backend/infrastructure/knowledge.py) 在召回前后重读撤销状态，当前轮交付、SSE 重放和浏览器回查都需重新核对。Qdrant 内存索引随服务重建，已失效摘录不参与返回。真实首发资料及人工审核尚未完成。
