# 大模型与工具调用

[← 学习看板](README.md) · [接口草案](../docs/技术设计与架构.md) · [检索规则](../public/search.js)

**目标**　让模型理解选购意图，并能追溯每个推荐结果。

## 任务

- [ ] AGENT-01 **拆解一句选购请求**　给“必须无线”和“最好无线”各写一份结构化参数，说明哪些字段需要追问。
- [ ] AGENT-02 **定义商品工具**　写出工具的参数、返回值、错误示例和缺省值。使用模拟数据验证不会擅自放宽硬条件。
- [ ] AGENT-03 **追踪一次工具调用**　沿 Globex 的 MainAgent 找到商品检索工具的注册与执行位置。画出参数和结果流向。
- [ ] AGENT-04 **完成一次选购对话**　先用模拟工具跑通，再接模型。保存脱敏的输入、工具参数、返回编号和回答，逐项比对价格。
- [ ] AGENT-05 **检查异常和追问**　模拟无结果、工具失败与要求不存在的型号。确认回答不虚构商品，且能提出明确的下一步。

## 我的证据

在这里记录任务编号、自己的解释、练习文件或可复现的结果。卡住时也可以先写下具体问题。

## 参考资料

先把筛选函数包装成工具，再让模型决定何时调用。

| 技术 | 需要理解什么 |
|---|---|
| LLM API | 如何调用大模型 |
| Token | 模型如何计算输入输出长度 |
| Prompt Engineering | 如何设计系统提示词 |
| Structured Output | 如何让模型输出指定 JSON |
| Function Calling | 如何让模型调用函数 |
| Tool Calling | 如何让模型使用外部工具 |
| ReAct | 模型如何交替进行推理和行动 |
| AgentScope | 如何构建和运行智能体 |
| Multi-Agent | 如何让多个智能体分工协作 |
| Workflow | 如何组织固定的任务执行流程 |

下面是一条可以实现的选购流程。

```mermaid
flowchart TD
    A["用户：500元以内有没有安静的键盘？"] --> B["MainAgent 理解需求"]
    B --> C{"需求是否充分？"}
    C -->|否| D["主动追问配列与使用场景"]
    D --> B
    C -->|是| E["调用键盘检索工具"]
    E --> F["查询商品数据库"]
    F --> G["返回候选键盘"]
    G --> H["大模型分析候选商品"]
    H --> I["生成推荐理由与商品卡片"]
```

**练习目标**　实现一个可以通过聊天推荐键盘的 AI 助手。

**接口草案**　字段随商品数据能力逐步增加。现有静态样例尚未采集结构、热插拔等字段。下方只展示函数签名，省略号表示实现待写。

```python
async def keyboard_search_tool(
    query: str,
    price_max: float | None = None,          # 预算上限
    layout: str | None = None,               # 键盘配列
    switch_type: str | None = None,          # 轴体类型
    mount_type: str | None = None,           # 键盘结构
    connection: str | None = None,           # 连接方式
    noise_level: str | None = None,          # 声音偏好
    hot_swappable: bool | None = None,       # 是否支持热插拔
    top_k: int = 5,                   # 返回商品数量
):
    ...
```

**读源码**　`app/application/agents/main_agent.py`、`app/application/agents/search_agent.py`、`app/application/tools/product_search_tool.py`

**改到 KeyMind**　先把“500 元以内，必须无线，最好安静”转成结构化参数。用一次工具调用获取候选。需要澄清时再追问，有分工需求时再考虑子 Agent。

**独立验收**　推荐的每个 SKU 都在本轮工具结果中。用户补充必须带数字区后，只剩 K02。
