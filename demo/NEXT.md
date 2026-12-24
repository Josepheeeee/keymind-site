# 换电脑后从这里继续

**本机 1.4.1 实验候选**　基线 `3b8f92e`，分支 `codex/keymind-context-guide`。见[总表](../docs/experiments/03-语音实验总表与开源调度复核.md)、[耗时](../docs/technical/22-长句预览与疑词确认.md)和[验收](../docs/experiments/02-多条件语音选购验收.md)。GitHub 的 1.3 快照不含 1.4 和本轮实验。交付目录中的增量 bundle 包含二者，具体提交见随包清单。在含 53cf2bd 的独立库验证并 fetch 该 bundle 后，使用 `git worktree add --detach ../keymind-candidate FETCH_HEAD` 查看，`git worktree add --detach ../keymind-v1.4 3b8f92e` 回退。仅关闭前缀可直接刷新页面。下方为历史交接。

[体验入口](README.md)　·　[实测报告](report.md)　·　[逐项清单](experiments/plan.md)　·　[产品任务](../docs/TASKS.md)

**1.4.0 交接状态**　电脑端内部评审分支 `codex/keymind-context-guide`。主分支与公开网站未更新。本机版本为 1.4「听懂再选」，远端 1.3 快照为 53cf2bd。先在「录音诊断」按需删除旧录音，回退时在已取得基线提交的独立仓库执行 `git worktree add --detach ../keymind-v1.3 53cf2bd`，从该目录重新启动。使用 `--no-globex` 单独恢复上一版路由，使用 `--max-seconds 10` 单独恢复切段。旧版本不会清理新录音库。

**后续更新**　[DeepSeek 云端导购](README.md#deepseek-云端导购)已接入并完成真实接口小样验证。下方的付费请求与实验状态为 Demo 1.1 历史基线，新记录见[本次复测](deepseek-check.md)。

## 版本记录

| 版本 | 基线与改动 | 证据 |
|---|---|---|
| 设计稿 7ecd9e3 | 原设计分支，包含 main 3bf77ac | 保留原文档与学习看板 |
| 目录 6115982 | public、tests 的千款目录、配色与分页 | 检索回归 |
| 1.2 连续选购 4b8d7e7 | demo 下的 DeepSeek 服务、语音会话、手选、颜色、未选购对话保存，docs 中的技术设计与实验 | 合成语音可连续加入，单说“加”可能追问 |
| 1.3 随问随选 53cf2bd | demo/intent.py、server.py、asr.py 处理接口与停顿。app.js、store.js、voice-control.js、chat-history.js 处理会话、操作与历史。guide.js、guide.css、knowledge.js、index.html 处理查词、核价与输入框上方短答。demo/tests、demo/experiments/desktop.py、技术文档 18、19 记录测试 | [结果和已知限制](deepseek-check.md) |
| 1.4.1 实验候选 | demo 的长句草稿和待确认条件，tools 生成词卡读音，experiments 与 evaluation 保存实验 | [各项状态](../docs/experiments/03-语音实验总表与开源调度复核.md) |
| 1.4 听懂再选 3b8f92e | demo/globex_tools.py、intent.py、server.py 负责工具和授权。guide-flow.js、app.js、store.js、voice-control.js、guide.css、index.html 负责主页面。asr.py、speech.js、voice-journal.js、voice-journal.css、chat-history.js 负责切段、录音和会话。demo/tests、demo/experiments、技术文档 20 和 21 记录对照及选型 | [结果和限制](../docs/technical/20-主界面导购与录音诊断.md) |

用 `git log --oneline -- demo docs` 找到具体提交。用 `git diff --name-status 53cf2bd HEAD` 核查 1.4 的全部文件。不要在含未提交内容的目录做硬重置。

## 1　把整份项目带到另一台电脑

已有 Git 和仓库权限时在新目录执行。目录存在时请另选一个空目录。也可以在 GitHub 的对应分支下载 ZIP，完整解压后进入含 demo 和 public 的项目根目录。

```powershell
git clone --single-branch --branch codex/keymind-context-guide https://github.com/Josepheeeee/keymind-site.git KeyMind-review
Set-Location -LiteralPath './KeyMind-review'
git log -1 --oneline
```

| 入口 | 条件和预期 |
|---|---|
| `demo/index.html` | 双击打开。无需 Python 或密钥，可试商品、知识卡、对比、文字、脚本回放和模拟键音。保留相邻的 `public/catalog.js`。 |
| 云端语音与问答 | Mac 双击 start-deepseek.command，或使用 Python 3.12 运行 `python -B demo/server.py --mode deepseek --port 8766`。密钥只在终端输入。见[启动说明](README.md)。 |

不要复制旧电脑的虚拟环境、用户数据或密钥。浏览器里的对话、录音与手选不会随 Git 搬迁。GitHub 下载的是已推送版本，用 git log 核对版本。

## 2　五分钟自检

1.4 先在总览核对 DeepSeek 云端提示。问数字区含义应保持筛选，500 元内无线 310 款，追加数字区 102 款。说“选右边”“加”“左边也加上”“对比一下”“结束语音”。停录后打开「录音诊断」确认片段、转写和答案。使用共用电脑时请先核对是否需要关闭保存。

下方为早期版本的额外回归用例。

1. 查 K100 和 K1000，分别应出现极夜 104 和霜华·银灰 104。搜 PBT 查看知识卡。手选两款，进入对比再进入助手，确认顺序不变。
2. 播放示例，观察 620 → 310 → 241 → 513，取消无线时 450 元上限保留，右卡回到 K05。试听左侧、右侧并停止。示例是文字回放，真实语音需要单独点麦克风。
3. 说「五百元以内。必须无线。改到四百五十元以内。取消无线要求。」观察每一步，先不点击「说完了」。等待中应显示当前条件和检索状态。最后说「听听左边这款」「换右边听听」「停止试听」。
4. 以上若失败，先记设备、音频模式、原条件、预期和实际编号，附脱敏的失败编号。实验脚本与原始结果见[本轮报告](report.md)。

## 3　1.1 历史疑难项，后续验证见 20 号报告

| 编号 | 已有证据 | 下次要补的对照或判断 |
|---|---|---|
| D01 音源与语音准确性 | 开源合成组的正常操作大面积失败。操作不变也可能碰巧通过。系统音色组单独计分。 | 盲听检查输入可懂度及数字、否定词和停顿，复核 VITS 前端与 8 kHz 音源影响。按设备、真人和合成分别统计，原失败组保留。 |
| D02 冷启动 | 100 ms 间隔的冷轮中，Worker 仅 37/50 次按时显示双卡。 | 保留 100、250 ms 间隔，对照不同设备、冷暖与后台负载。分开首屏载入、条件计算、绘制与侧栏，不把迟到当成显示错误。 |
| D03 意图边界 | 「只看 75% 配列」被当成 75 元。「必须是静音轴」只影响偏好。「只要蓝牙连接」「必须支持热插拔」没有澄清。 | 将四句与「改到四百五」加入独立负例集，冻结应追问、拒绝放宽的标注。完整字段可用性与识别质量分开测。 |
| D04 取消与费用 | 取消可以阻止回写、清空本地会话，正在执行的阻塞识别仍可能继续。 | 测真实服务取消后耗时、计费、超时、幂等与断线重放。A05/A06 还需有目录修订、撤权与核价的业务接口。 |
| D05 撤销粒度 | 体验版按有效动作撤销。新版 R65 设计为整句话，点名恢复单项。 | 同句、分句和跨轮分别标注，评审明确适用版本。不要用旧断言覆盖新要求。 |
| D06 知识追问 | 已有 16 张本地卡。没有完成跨型号证据追问、失效撤回和正式临时模式。 | 按 [KG09–KG12](../docs/technical/08-知识库与RAG设计.md) 和 V12/V13 分开测基础卡、混合改价、迟到答案和来源隔离。 |
| D07 采集与证据 | 1,000 款为模拟数据，键音也由合成器生成。 | 正式商品、同版报价、键音授权、dBA 实测、键帽与轴体及首发验收另排。不要使用模拟键音做声级结论。 |
| D08 识别器覆盖 | 运行了本机 Zipformer 与 Vosk。此设备加载 sherpa-onnx 2.0.4 原生扩展时被系统应用控制拦截。 | 在允许该依赖的受控环境补 Paraformer、浏览器本地路径和[其他候选](../docs/technical/02-技术选型与决策.md)。不关闭系统防护。 |

## 4　费用与评审

- [ ] 已授权按实际使用量对账。1.4 已发付费请求，单独对照的 Token 见 20 号报告，尚未核对完整账单。密钥只在服务端或不回显的交互输入框中使用，曾暴露的密钥应及时轮换。
- [ ] 先运行 `python -B docs/technical/examples/02-deepseek.py` 检查离线契约。配置好以后，`--live flash` 只跑一条固定文本。`--live asr` 需要在合成样本目录用脚本绝对路径运行，只接受校验通过的 Huihui0.wav。模型实际标识、输入、缓存、输出、ASR 时长和前后账单分别核对，失败不自动重试。
- [ ] 按 [02](../docs/technical/02-技术选型与决策.md) 做 D0、D1、D2 与 A/B/C 配对。使用相同的商品快照、判分窗口和提示词。单次探测不能当作对照组结果。
- [ ] 收齐授权真人样本后按说话人隔离。标清每次改价、移除、撤销的音频终点，测到正确候选绘制。另测外放回声、噪声、弱网、临时模式和主动选定。报告中不得提交录音。
- [ ] 把真实对照按[模板](../docs/experiments/实验报告模板.md)写成新报告。准确性和硬条件达标后才比较含失败的改口 P95，速度接近再按每个正确完成任务的 Token 比较。正式评审之后再改实现和回归。

本轮没有合并授权。保留此分支和基线数据，下一次实验请把输出写到新的路径。
