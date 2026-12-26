# E19 · 从桌面双工调度到多品类条件预览

> 下文的 E19 适配与提示体积探针记录 v1。上游固定提交保持不变。v2 已将单次返回扩展为逐字段流式发布，模型只返回原词，后端计算坐标。万字段分层提示、短超时和实测口径见 [v2 实验指南](README.md)。

一句话可以改写几十个条件，调度单位仍然是**一份完整的转写快照**。Open Skydive 给出何时停止试探、何时重新核准的依据。MiniSkydive 给出推理比转写慢时如何保留最新输入的办法。E19 把这两点用于只读语义预览，每份结果同时带条件和对应的原文坐标。

## 固定版本与核验范围

沿用[实验总表](../../archive/experiments/03-语音实验总表与开源调度复核.md)和[实时语音调度与选型](../../archive/technical-legacy/21-实时语音调度与选型.md)的提交。逐一读取 GitHub 固定提交下的原文件，以下行号从 1 开始，计入空行。

| 仓库 | 完整提交 | 版本和许可 |
| --- | --- | --- |
| Valen-Team/open-skydive | `ad958290c9bb0911db3220ad885423605a561609` | [package.json L1–6](https://github.com/Valen-Team/open-skydive/blob/ad958290c9bb0911db3220ad885423605a561609/package.json#L1-L6) 中的 0.6.4，[Apache-2.0](https://github.com/Valen-Team/open-skydive/blob/ad958290c9bb0911db3220ad885423605a561609/LICENSE) |
| MiG-NJU/MiniSkydive | `1d828838ad9a9900a343149898f28bd771608701` | [pyproject.toml L5–10](https://github.com/MiG-NJU/MiniSkydive/blob/1d828838ad9a9900a343149898f28bd771608701/pyproject.toml#L5-L10) 中的 0.2.0，[Apache-2.0](https://github.com/MiG-NJU/MiniSkydive/blob/1d828838ad9a9900a343149898f28bd771608701/LICENSE) |

原始 `desktop/duplex.mjs` 的 SHA-256 为 `7b334e48b4f4e502e567b6f62a88ec0bb5489aaff50c4bafd00b97edbaebb258`，与[归档校验记录](../../archive/experiments/06-上游调度复跑.md)一致。本次只核对源码，未重跑桌面应用、复用上游模型或移植其执行器。下两节为上游事实，之后为 KeyMind 的设计。

## Open Skydive 0.6.4 如何控制抢跑

1. **起音、打断和改口分开处理。** [duplex.mjs L162–170](https://github.com/Valen-Team/open-skydive/blob/ad958290c9bb0911db3220ad885423605a561609/desktop/duplex.mjs#L162-L170) 在起音时先保留输入控制权，单靠声音能量不会发请求或撤销正在运行的任务。进入 [SpeechTurns.partial L423–446](https://github.com/Valen-Team/open-skydive/blob/ad958290c9bb0911db3220ad885423605a561609/desktop/duplex.mjs#L423-L446) 后先更新字幕。判定分支识别到本地控制、取消或改口才中止判断、冻结流程、丢弃预查和取消草稿。若端点仍在等待替换词，[L403–420](https://github.com/Valen-Team/open-skydive/blob/ad958290c9bb0911db3220ad885423605a561609/desktop/duplex.mjs#L403-L420) 还会保留前缀，撤回旧判定，给补说留 1.2 秒。
2. **限制的是已结算的临时判定。** [duplex.mjs L11–13](https://github.com/Valen-Team/open-skydive/blob/ad958290c9bb0911db3220ad885423605a561609/desktop/duplex.mjs#L11-L13) 的上限为 4。[L447–473](https://github.com/Valen-Team/open-skydive/blob/ad958290c9bb0911db3220ad885423605a561609/desktop/duplex.mjs#L447-L473) 在流程尚未启动时优先比较候选前缀，同前缀只更新最新全文，未完句和等替换的片段不能发起新判断。[L496–545](https://github.com/Valen-Team/open-skydive/blob/ad958290c9bb0911db3220ad885423605a561609/desktop/duplex.mjs#L496-L545) 在有效返回或仍有效的异常分支才递增计数。被抢占的请求可能已发出却未计数，所以 4 不能直接当作供应商请求上限。
3. **远端判断、预查、放行动作各有条件。** [voice-flow.mjs L206–270](https://github.com/Valen-Team/open-skydive/blob/ad958290c9bb0911db3220ad885423605a561609/desktop/voice-flow.mjs#L206-L270) 中 `decisionPrefix` 只接受受限的第一条点击指令。`previewClause` 核对前序动作、焦点、分句边界和观察信号，每步至多试一次只读定位，键变化就撤回，回调还要核对原请求身份。[L393–432](https://github.com/Valen-Team/open-skydive/blob/ad958290c9bb0911db3220ad885423605a561609/desktop/voice-flow.mjs#L393-L432) 只对末尾未封口分句之前的可执行前缀计时，140 ms 后复查键和焦点。这个计时器控制步骤就绪，不能推导所有模型调用都有 140 ms 防抖。
4. **定稿重新授权。** [duplex.mjs L482–519](https://github.com/Valen-Team/open-skydive/blob/ad958290c9bb0911db3220ad885423605a561609/desktop/duplex.mjs#L482-L519) 将轮次标为已进入定稿，冻结临时流程并用全文重判，跳过临时次数限制。新判断先取消旧控制器，返回后还要核对取消信号和当前轮次，定稿可能等待声学守卫。[voice-flow.mjs L435–494](https://github.com/Valen-Team/open-skydive/blob/ad958290c9bb0911db3220ad885423605a561609/desktop/voice-flow.mjs#L435-L494) 再校验修订、焦点、已执行和进行中的步骤，拒绝不一致的序列。早期预查不能代替这一步。

## MiniSkydive 0.2.0 在哪里合并请求

| 层次 | 固定源码 | 忙时、取消与定稿行为 |
| --- | --- | --- |
| 输入 | [skydive_session.py L1175–1212](https://github.com/MiG-NJU/MiniSkydive/blob/1d828838ad9a9900a343149898f28bd771608701/src/skydive_agent/api/skydive_session.py#L1175-L1212) | 非实时桥接路径中，VAD 起音递增话段代号、重置次数、取消旧临时 ASR，必要时软暂停动作。句末再次换代、取消临时识别，拿整段 PCM 另起识别。 |
| 临时 ASR | [skydive_session.py L1048–1110](https://github.com/MiG-NJU/MiniSkydive/blob/1d828838ad9a9900a343149898f28bd771608701/src/skydive_agent/api/skydive_session.py#L1048-L1110) | 已有识别进行时直接跳过本次音频。识别返回复核代号和发声状态，去空、填充与重复。除即时命令外还检查完整度、长度、次数和增量。运行中的正式任务接收流更新，提前动作另走异步分发。 |
| 临时语义 | [runtime.py L622–696](https://github.com/MiG-NJU/MiniSkydive/blob/1d828838ad9a9900a343149898f28bd771608701/src/skydive_agent/agent/runtime.py#L622-L696) 和 [L1836–1844](https://github.com/MiG-NJU/MiniSkydive/blob/1d828838ad9a9900a343149898f28bd771608701/src/skydive_agent/agent/runtime.py#L1836-L1844) | 即时命令可按签名去重并执行。普通临时文本遇到 `early_acting` 的在途任务时覆写唯一的 `_pending_partial_text`。任务退出的 `finally` 只在提前执行且未取消时取走最新值、清槽并异步重提。单槽出现在这一层。 |
| 动作 | [runtime.py L1200–1227](https://github.com/MiG-NJU/MiniSkydive/blob/1d828838ad9a9900a343149898f28bd771608701/src/skydive_agent/agent/runtime.py#L1200-L1227) 和 [L1310–1334](https://github.com/MiG-NJU/MiniSkydive/blob/1d828838ad9a9900a343149898f28bd771608701/src/skydive_agent/agent/runtime.py#L1310-L1334) | 动作消费者检查暂停与取消事件，提前阶段只放行白名单动作，其他动作标记为延后。提前阶段可能实际操作桌面，软暂停也有超时。 |
| 正式任务 | [skydive_session.py L1112–1128](https://github.com/MiG-NJU/MiniSkydive/blob/1d828838ad9a9900a343149898f28bd771608701/src/skydive_agent/api/skydive_session.py#L1112-L1128)、[L992–1014](https://github.com/MiG-NJU/MiniSkydive/blob/1d828838ad9a9900a343149898f28bd771608701/src/skydive_agent/api/skydive_session.py#L992-L1014) 和 [runtime.py L556–620](https://github.com/MiG-NJU/MiniSkydive/blob/1d828838ad9a9900a343149898f28bd771608701/src/skydive_agent/agent/runtime.py#L556-L620) | 有效定稿启动正式任务。对正在执行的准备动作，先通过 `shield` 最多等 0.6 秒，再停止未结束的旧任务。正式文本入口清空待办文本、即时命令历史和流更新。 |

## E19 如何落到 KeyMind

[现有调度器](../../../frontend/src/voice.ts)区分筛选修订和手选视图修订，[现有后端预览](../../../backend/infrastructure/speech_preview.py)解析整轮语音，[前端](../../../frontend/src/features/voice/transcript.ts)再按字段寻找高亮词。E19 将条件和证据放在一次返回中，避免新增字段还要在浏览器重写一套词法规则。它止于语义结果，未接入商品查询、历史记录、购物车或对比操作。

### 一个请求在途，五帧继续说

| 时刻 | [调度器](scheduler.py)要做的事 | 防止的错误 |
| --- | --- | --- |
| 收到第一份有效文本 | 以 `segmentId` 替换当前话段全文，保留前段定稿。A、B 先走显式规则，B 遇未消费语义或否定再交模型，C 只走模型。 | 把累计式 ASR 帧当增量拼接，重复计入条件 |
| 第一次模型调用尚未返回 | 普通续说只保留最新快照。连续五次符合条件的修订最多留下一个待处理项。去重、跳过纯填充与未定数字，默认 180 ms 尾沿防抖，每段至多发起 2 次临时模型调用。 | 旧结果排在新结果前，逐帧重复发送同一份 Schema |
| 改口、手改或定稿 | 作废冲突请求及其待办。有效定稿跳过试探预算和防抖，按前段定稿加当前完整文本重新解析。B 的纯显式输入可由规则直接完成。 | 错把最早的预算或半句否定当最终条件 |
| 异步返回 | 复核请求归属、转写修订和 `criteriaRevision`，过滤 `lockedFields` 涉及的条件与高亮。即使传输层未及时取消，迟到结果也不能写回。 | 手改价格被慢响应覆盖，或移除标签后又被高亮 |

例如“500 以内必须无线 → 不对改到 450 取消无线 → 不要红色”，最终应把上限改成 45,000 分、清除无线要求并排除红色。**取消无线**解除限制，**不要无线**主动排除无线款。若用户在第二步手动把上限锁为 42,000 分，后续重算必须保留 42,000 分，也不能把“450”标为生效证据。补丁相对稳定的 `baseCriteria` 重算，避免根据上一份临时结果不断叠加。单槽仅合并可替换的转写快照，未来接入时应将独立加购、换位等有副作用的操作隔离。

在 [REAL-01](benchmark.json) 中，修订 7 的“975配列”到修订 10 被改成“75配列”，修订 15 又出现“75%”。修订 35 的“写金英”到修订 36 才改成“是静音轴”。因此即使前几次猜测都失败或已经用完预算，仍要给有效定稿留一次完整解析。按 `segmentId` 更新时应整体替换修订过的字串，高亮也应同步换版。修订 23 的“うん。”和修订 30 的“呃。”各自结束一个填充段，无需再花一次语义调用。

### 扩展到 50–100+ 字段时的成本

- **限制调用次数。** 设有 `S` 个有效话段，每段允许 `B` 次临时调用且有一份定稿。无重试时至多发出 `S × (B + 1)` 次语义调用。按发起计数可把取消也计入预算。以每段 2 次试探为例，[REAL-01](benchmark.json) 共 41 帧、6 份分段定稿，即使每段都有效也至多 18 次。实际次数还受填充段、去重、合并及组别影响。定稿在此指 ASR 分段结束，整轮商品任务另有提交条件。
- **限制每次输入。** [Schema](schema.py) 只渲染当前品类的紧凑字段说明、单位、可选值和推断提示。[解析器](parsers.py) 处理整轮当前文本，输出稀疏补丁与证据。无需逐字段问模型，也无需上送商品表、音频或每版历史草稿。增加品类不会扩大其他品类的提示，增加活动品类字段仍会增加单次输入。
- **分开看延迟与用量。** 设第 `i` 次调用的输入包含固定协议 `P`、活动品类 `D`、当时的转写与状态 `Tᵢ`，输出为 `Rᵢ`。总量近似 `Σ(P + D + Tᵢ + Rᵢ)`。单槽控制积压，不能消除长会话反复传全文的开销。对照首次有效结果和定稿到结果的 P95，另查每例调用数、取消数及供应商返回的 token。取消后没有 usage，仍可能计费。离线桩只能检验调度和计分，不能证明真实模型的延迟、语义质量或费用。
- **待验证的进一步优化。** 在真实长 Schema 上先量输入增长和召回变化，再评估固定前缀缓存、草稿按字段组缩减提示、定稿恢复完整 Schema。若裁剪，保留改口涉及的旧字段、排除项及单位关联，单独测跨组漏召回。未核验缓存命中前，成本按全量输入估计。

可以在仓库根目录启动项目 Python，在解释器里运行下方探针。它循环使用键盘字段定义并给字段名加序号，模拟相近的枚举与提示密度。输出为字段数与系统提示的 UTF-8 字节数，不包含转写和返回值。合成字段仅用于测量提示体积，不用于语义测试。相同的 100 字段提示若按 41 帧逐帧调用，要重复发送 41 份。按上述 18 次上限估算，这部分输入至少减少 56%，不能据此推算整次账单。

```python
from docs.experiments.E19.schema import CategorySchema, SCHEMA_REGISTRY, render_schema_prompt

keyboard = SCHEMA_REGISTRY["keyboard"]
items = list(keyboard.fields.items())
for count in (50, 100, 150):
    fields = {}
    for i in range(count):
        name, spec = items[i % len(items)]
        fields[f"{name}_{i}"] = spec
    prompt = render_schema_prompt(CategorySchema(keyboard.name, fields))
    print(count, len(prompt.encode("utf-8")))
```

本次探针测得 50、100、150 个字段分别为 4396、7897、11433 字节。REAL-01 实际回放时，B 和 C 发起 6 和 10 次调用，均低于上限。C 在首段过早耗尽试探额度。后续可在独立语料上对比固定额度和为改写保留一次额度的策略，检查首个有效条件是否提前，并记录新增调用。

### 高亮也是可撤回的依据

原文坐标绑定同一份转写快照，按左闭右开区间检查 `text[start:end] == spanText`。大小写转换、数字归一化或删口头语后的索引不能直接复用。多个推断可以共享同一段证据，例如“敲起来比较响”同时支持非静音与点击轴假设。二者都要标为 `inferred`，每个字段可单独点 × 移除并锁定。未来前端只需按字段显示来源、合并重叠区间和处理移除。若使用 JavaScript 字符串切片，须统一 Unicode 码点和 UTF-16 偏移，尤其要覆盖含表情的输入。

推断表达的是本轮试验对需求的猜测。颜色与人群、音色与结构、低延迟与回报率没有必然对应关系。进入生产前还需把试验字段映射到[真实查询契约](../../../backend/domain/catalog.py)，按[采集规范](../../商品详细参数采集规范.md)核对同一版本、连接模式与单位。没有商品证据的字段保持未知，轴体整包计价和配件兼容性继续由确定性业务逻辑复核。真人改口到正确候选绘制仍按 [V04](../../PRD.md) 单独验收。
