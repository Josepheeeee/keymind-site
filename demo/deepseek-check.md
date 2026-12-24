# DeepSeek 导购联调记录

## 1.4 听懂再选 · 桌面试用

[20 · 主页面、转写和录音诊断](../docs/technical/20-主界面导购与录音诊断.md) · [21 · 实时语音调度](../docs/technical/21-实时语音调度与选型.md)

沿用官方分段 ASR 和 deepseek-flash。按 Globex 工具分工接入主服务，固定文字对照从 20/24 提高到 24/24。合成麦克风 8 段逐条核对。默认按 700 毫秒停顿或 15 秒上限分段，已提交录音在同一浏览器保留 7 天，可关闭。尚无独立真人结论。下文的配置和数据限对应版本。

## 1.3 随问随选 · 桌面试用

[语义与录音对照、失败样本和复现命令](../docs/technical/18-桌面导购意图与语音对照.md) · [模块与验收边界](../docs/technical/19-Globex导购能力接入与验收.md)

当前在独立仓库 codex/keymind-context-guide 分支维护。1.2 快照为 4b8d7e7。五个入口使用同一台本机服务，只有主动输入才会触发。真实 DeepSeek 分段语音跑通查分贝、按两边选款和对比。文字与模拟转写在 1440、1280 像素宽 Chrome 复测，包含空结果、颜色重置、换位澄清、取消、未选购保存和到时尾句。未验证独立真人和账单。下文保留早期结果。

## 历史联调基线

本次使用本机 1,000 条模拟键盘、Chrome 159 和 Python 3.12，未发布。之前 [Demo 1.1 实验](report.md)的语音数据和费用记录保持原样。这里只记录新接入的路径。

## 用到的开源参考

- [MiniSkydive 的评测说明](https://github.com/MiG-NJU/MiniSkydive/blob/1d828838ad9a9900a343149898f28bd771608701/README.md#L79)列出 DeepSeek V4.1 Flash。[提前处理临时语音的代码](https://github.com/MiG-NJU/MiniSkydive/blob/1d828838ad9a9900a343149898f28bd771608701/src/skydive_agent/agent/runtime.py#L622-L696)在忙时保留新输入。KeyMind 会把未处理完的改动合并，再结合已经生效的条件理解。
- [Open Skydive 的模型配置](https://github.com/Valen-Team/open-skydive/blob/ad958290c9bb0911db3220ad885423605a561609/README.md#L92)列出 DeepSeek 路径默认的 `deepseek-flash`。[插话处理](https://github.com/Valen-Team/open-skydive/blob/ad958290c9bb0911db3220ad885423605a561609/desktop/duplex.mjs#L423-L467)在语音修订时中止旧判断。KeyMind 限制操作为可撤销的站内预览，忽略已取消轮次的回包。
- 本次只借鉴交互和调度。用 [DeepSeek 官方托管接口](https://api-docs.deepseek.com/zh-cn/quick_start/pricing)完成语音分段转写和选购条件理解。不需要本地模型、桌面画面或鼠标控制权限。独立的 HTML 入口仍用原来的规则演示。

## 浏览器连接真实服务

按[试用说明](README.md#deepseek-云端导购)启动服务。以下是 [check_intent.py](tests/check_intent.py) 末次执行的 12 步。用例用于调试，不能推算真人成功率。

| 输入 | 观察结果 |
|---|---|
| 预算五百，平时在办公室用，想要无线的 | 310 款 |
| 右边的数字键我用不上，帮我找不带的吧 | 208 款 |
| 再便宜五十，有线的也行 | 350 款，450 元内、无数字区 |
| 我还要个能连蓝牙的 | 追问，保持 350 款，不写入筛选历史 |
| 预算500元，必须无线，不能带数字区 | 208 款 |
| 五百块以内，必须带数字区和无线 | 102 款 |
| 预算500元，必须是静音轴 | 212 款 |
| 价格低于400 | 405 款，价格上限 399.99 元 |
| 只看75%配列 | 167 款 |
| 预算500元，只看98键 | 106 款 |
| 预算500元，只要蓝牙连接 | 追问，不展示新推荐 |
| 那就只要求无线吧，预算不变 | 保留 500 元，310 款 |

前四句连续执行，第五至十一句分别从新会话开始，最后一句接上一条追问。首次验证最后一句只保留了无线，返回 602 款。调整后把还未生效的原话与追问一并传给模型，末次复测返回 310 款。模型输出仍可能有语义偏差，界面上应核对条件标签。

**音频路径**　使用 macOS Tingting 合成两句普通话，转换为单声道 16 kHz PCM16，经 Chrome 模拟麦克风送入真实 DeepSeek ASR。先说“预算五百，想买个无线键盘”，再说“还是便宜点吧，最多四百五十块钱”。录音未结束时观察到 310 → 241，结束后历史一条。按停顿更新，未验证无停顿逐词反馈。没有录制用户声音，未做独立真人测试、端到端 P95 或账单核对。

## 复测与回退

前两组只使用本机数据。浏览器检查需在测试环境安装 Playwright 和 Chrome。创建新环境时可用 `python3 -m pip install playwright`。不要把密钥、音频或依赖放进项目。

```sh
node --test tests/search.test.js
node --test tests/*.test.js demo/tests/*.test.js
python3 -B -m unittest discover -s demo/tests -p 'test_*.py'
python3 -B demo/tests/check_intent.py
```

- JavaScript 61 项通过，其中基础检索 9 项通过，新增 2 项。Python 15 项通过，缺旧版语音样本跳过 1 项。修正了 macOS 临时目录别名导致的测试误报。
- 本机替身在 1440 和 390 像素宽度核对正常输入、失败保留、取消、空结果、重置、K05 / K02 手选与历史。手机宽度只测交互，未做移动端适配。原有 check_store、check_ui、check_sound、check_concurrency、check_recovery 通过。

以下命令会通过已启动的本机服务向 DeepSeek 发送固定文字，按实际用量计费。

```sh
python3 -B demo/tests/check_intent.py --live-port 8766
```

按 Ctrl+C 停止服务，打开 [静态演示](index.html) 即可回退。没有数据库迁移或部署变更。
