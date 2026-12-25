# KeyMind 离线视频采集

在仓库根目录使用 Python 3.11+。所有素材、队列、复核意见和缓存仅存于 `.local/intake/`，以下路径除命令外均相对此目录。单进程运行，避免两个进程同时写入状态。工作流不连接发布库。

## 合集优先的本地工作台

凯华两条的批处理命令如下。从仓库根目录启动。浏览器导出仍需用户正常触发，批量按钮若显示整页下载，不要下载无关推荐。哔晓晓可选“作者_标题_作品ID”及默认 480p，实际文件仍可能为 UUID。

```powershell
python -B -X utf8 -m pipelines.video_intake.workbench --from-dir "$HOME/Downloads" --watch 3600 --pair-bv BV15s4y1J7mT_p1 BV1sL4y1c7NS_p1
```

去掉 `--watch 3600` 可单次处理。额外选项 `--pair-bv` 依赖本机 OpenCV 和 rapidocr_onnxruntime。仅在同一目录内取相隔半小时内的 UUID MP4 与带 BV 的 SRT，按分散时间点读取底部画面字幕，至少 4 句命中且跨度不小于 20 秒才允许唯一配对。遇相似合集、多候选、无字幕或分 P 不明保留原件待核。匹配证据在 `采音/画面匹配.json`，只用文件时间缩小范围。若无原生 SRT，可用 `python -B -X utf8 -m pipelines.video_intake.workbench --screen-srt BV15s4y1J7mT_p1 122 390 52` 识别前 122 秒画面中按 480p 计自第 390 行起的 52 像素字幕带。辅助稿保存在 `采音/ocr_aux/`，每 100 ms 采样，不能当作原始字幕。其他版式应先核对字幕位置。

桌面导出时可运行 `python -B -X utf8 -m pipelines.video_intake.workbench --from-dir "$HOME/Downloads" --watch 3600`，监听一小时。两次检查间隔 5 秒，文件稳定后才归档。已处理文件按名称、归档键、长度和修改时间跳过。不要同时运行第二个导入进程。视频若为随机名，先核对画面和时长，再在本地 `浏览器映射.json` 以文件名为键填写 `BV号_p1`，不能按下载时间猜配对。

字幕助手关闭“合并过短的相邻字幕”，重新提取后在导出面板只勾 SRT，文件名选“标题 + BV号”。检查每条起止毫秒、顺序和时长。TTC 合集 `BV1Bz4y1Y7C7_p1` 实测由 71 条恢复到 159 条中文自动字幕。字幕结束于 293340 ms，后续试轴段按画面红线和参数卡核对。13 段对应 10 个目录 ID，14 个绑定 WAV 涉及 9 款，仍待人工验听。试轴板带帽独立标记。全库视频目标为 80%，声音核验目标仍为 90%。

在仓库根目录运行 `python -B -X utf8 -m pipelines.video_intake.workbench`，用桌面 Chrome 打开 `.local/intake/采音工作台.html`。无需服务端。HTML 中的工作台数据是生成时的快照，运行后刷新。先看合集，再按品牌查全系横评。点击只打开公开页，用户在有权保存时自行导出。遇验证或登录暂停。单款首选纯音轨，多款可用最低清 MP4 核对指位。不自动抽帧。

1. 已列出的 BV 可直接归档。新视频在回填区每行粘贴 BV 或带分 P 的公开地址、标题、时长，用竖线或 Tab 分隔。时长未知可留空。多 P 文件明确标注 `BV号_p2` 等，禁止猜分 P。
2. 仓库终端运行 `python -B -X utf8 -m pipelines.video_intake.workbench --from-dir "$HOME/Downloads"`。命令复用 browser_import 的校验，仅向临时目录复制白名单内完成下载的文件，下载目录原件不删除。要回填时先把命令加上 `--paste` 放进终端，点击网页“复制回填和验听结果”，再按回车。只读取这一次明确复制的 JSON，别在中途复制其他内容。
3. 对照上下文和未绑定试听区间，输入 `BV号_p1 | 开始毫秒 | 结束毫秒 | 原表ID | 上机或裸按 | 具体配置 | 键帽工艺`。工艺仅键帽必填。可一次提交同片多行。工作台向本地 `rules.json` 合并不重叠的区间，保留其他规则。运行带回填的导入命令重切。手录 BV 仅加入本地归档白名单，标题或全片不可代替区间证据。
4. 试听区核对配置、错版、人声、配乐及杂音，勾选确认后也需复制回填。每次运行校验文件和 PCM 哈希，同一目录 ID 只计一次。候选包含商品页归属线索，可能错版。核验按具体来源、区间、配置与 WAV 记录。无区间的 BV、无实装工艺的键帽、损坏或缺失文件不入覆盖。验听不代表授权或通过 V09。

公开试听采集运行 `python -B -X utf8 -m pipelines.video_intake.collect --limit 10`。允许检索时可添加 `--search "品牌 keyboard"`。仅解析公开播放器明示的 MP3，不跟随跳转，不获取登录下载。遇限制记录到 `采音/暂停.json`，主机暂停期间仅复用已缓存页面。当前 Freesound 搜索主机返回 403，已暂停。MechStock 和 Freesound 的许可及作者描述保存在 `采音/复核索引.json`。页面试听可能有损或已由作者调音，不作响度对比。原始 MP3、解码 PCM、参数和静态图索引在 `采音/`，哈希 WAV 仍在 `试听/`。

本机已有 NumPy 和 ONNX Runtime，使用本地 Silero VAD 6.2.0。重建模型目录时先按下方设置 TEMP、TMP，运行 `python -m pip install --no-deps --target .local/intake/采音/vad silero-vad==6.2.0`。已有解码缓存可用 `python -B -X utf8 -m pipelines.video_intake.collect --aux 缓存键`。仅生成标有 `asr_aux` 的疑似语音时间段，不生成字幕。原音轨有变或已有其他辅助轴时不会覆盖。

本轮两批 20 条新录音获得 200 个新增去重 WAV，均为 3–8 秒，涉及 7 款键盘和 7 款轴体。20 条均未触发 VAD 避让，不能据此认定无口播。原直链和新来源合计 281 个不同 WAV 进入候选池，另有 4 个目录内未关联 WAV 不计入。三品类均未达到 90% 验收线。

## 本机命令

```powershell
$env:TEMP = $env:TMP = (New-Item -ItemType Directory -Force .local/tmp).FullName
python -m unittest discover -s pipelines/video_intake -v
python -m pipelines.video_intake
$env:PYTHONPATH = (Resolve-Path .local/intake/deps).Path
python -m pipelines.video_intake --direct
python -m pipelines.video_intake --direct --pass2
```

本机独立依赖已装到 deps。新机器先设置上述 TEMP 和 TMP，再执行 `python -m pip install --target .local/intake/deps -r pipelines/video_intake/requirements.txt`。仅跑单测或无媒体的字幕导入不需要安装依赖。解码优先用 FFMPEG 环境变量指定的可执行文件，其次查 PATH，最后使用 imageio-ffmpeg。用 FFmpeg 完整解码核对时长，无需单独安装 ffprobe。Windows 终端乱码可在 python 后加 `-X utf8`。

## B 站按型号分批

本轮只处理本地表和桌面 Chrome 导出的文件。下面的命令均从仓库根目录运行，先按上方设置 TEMP、TMP 和 PYTHONPATH。

1. 运行 `python -m pipelines.video_intake.bili_search`。先看 `.local/intake/首批50款.csv`，其中 10 条回归、20 款已有候选 BV（11 款待核时长）、20 款待搜索。后者的链接是搜索页，不能直接用作录音来源。回归条目含一个键帽样本，新增检索限轴体与键盘。
2. 在 `平台/B站检索/` 按 `检索-001.csv` 等文件逐款搜索。排除已有回归入口后，703 款缺口中有 77 款轴体、626 款键盘，分 15 批，每批 46–47 款。先搜中文主词，如“佳达隆 莫兰迪轴”，再试备选词“Gateron 莫兰迪轴”。501 款有备选词。关键词列另附“打字音”或“试听”（型号不含轴时补“轴体”），原品牌和型号列保留原文。首批 50 项中的待搜索型号与检索包有交集，按原表 ID 去重。检索链接仅供人工打开。
3. 复制 `候选模板.csv` 到同目录的 `候选输入/`，每批一个 UTF-8 CSV。表头为 `原表ID,BV,标题,时长,UP主,分P`。时长可填整数秒、MM:SS 或 HH:MM:SS。分 P 列可省略，默认 1。合集每个关联型号各填一行。保留历史输入，重新运行第 1 步会合并所有输入并刷新输出。不要直接编辑生成的清单。
4. 查看 `待导出.csv`、`待导出.json` 和 `待核与排除.json`。09 表 54 个 BV 中 44 个可导出，其中 28 个标为“待核时长/可导出”。可留空时长，核实后补填。低于 60 秒、明显水视频、标题未命中具体型号的条目剔除。长直播和时长冲突留待核实。名称匹配不证明同版。
5. 桌面 Chrome 逐条慢速导出。单款优先纯音频，无法单独保存时取最低清 MP4；多款、对比或指位取证优先 360p，无该档时取最低可用画质。仅在有权保存时操作，遇登录、验证或风控停止该条。保留原始 SRT 分条与时间码。保存到 `浏览器导出/` 后运行下方一键命令。

```powershell
python -m pipelines.video_intake.browser_import --process
```

仅重跑已登记样本用 `python -m pipelines.video_intake --browser`。如需定向调整，在 `浏览器/pass2.json` 配置后运行 `python -m pipelines.video_intake --browser --pass2`。复核索引、声音分类及待验听清单在 `浏览器/`，不覆盖默认回归报告。合集按原表保留多条候选引用，只有显式分段才绑定配置。保存视频不会自动抽帧。

### 无字幕与本地 ASR

无原始 SRT 时自动进入二轮，按能量、短时突升和削波比例筛选候选，仍需验听。已有 SRT 损坏时暂停切片。可选的 Zipformer 等本机离线模型只通过文件接入，当前命令不会加载模型或发起转写。将模型输出转换为 `asr_aux/<BV>_p<N>.json`，使用整数毫秒，例如

```json
{"source":"asr_aux","segments":[{"start":1200,"end":3100}]}
```

只用时间段避让人声，前后各留 250 ms。辅助文本不进入参数、标签或原始 SRT 数量。标记缺失、区间倒序或越界会暂停该条切片。请勿将自动转写放进原字幕目录。38 项离线测试通过，模型权重和真实插件批量下载未测。

## 接收浏览器导出

[browser_import.py](browser_import.py) 只读取本地文件。默认扫描 `.local/intake/浏览器导出/` 的顶层，也可指定下载目录。

```powershell
python -m pipelines.video_intake.browser_import --from-dir "$HOME/Downloads" --process
```

**成功归档且复核摘要相同后，会删除下载目录中对应的副本。** 需要保留下载原件时，把副本放进默认收件目录并省略 `--from-dir`。未匹配的文件和未完成下载不处理，发生冲突或校验失败时保留原件。逐文件结果见 `浏览器导入.json`。

| 文件名或条件 | 归档规则 |
| --- | --- |
| `视频标题_BV1vZ4y1r7JJ.mp4` 或 `BV1vZ4y1r7JJ.srt` | 仅出现一个完整 BV，且该 BV 在白名单里只有 `_p1` 时，自动归首 P |
| `标题_BV1vZ4y1r7JJ_P02.srt` | 按明确标记匹配 `_p2`，仍须在白名单内 |
| 同一 BV 有多个分 P、仅有非首 P 且文件未标 P，或出现多个 BV | 停止自动归档，核对后补标记或填写显式映射 |

白名单合并 10 条回归、`queue.json`、`浏览器分P.json`、平台统一队列中的 BV 及新清单中通过初筛的 BV。归档权限不等于相关性或版本确认。仅标题的文件可在 `浏览器映射.json` 按完整文件名指定已核实的白名单编号，例如 `{"已核实标题.mp4":"BV1vZ4y1r7JJ_p1"}`。映射优先于文件名推断。

单文件上限 500 MiB。纯音频支持 WAV、MP3、M4A、AAC、FLAC、OGG、Opus、MKA 和可独立解码的 M4S，完整解码后原文件存为 `cache/<BV>_p<N>/audio.bin`。MP4 通过容器、音画解码和时长差不超过 1500 ms 的检查后进入同目录的 `source.mp4`。同时存在时优先处理独立音轨。SRT 进入 `视频补采/字幕/`，已有首 P 旧文件时比较原文件，内容不同时不覆盖。

## 分批与验收

- `python -m pipelines.video_intake --plan` 只生成优先队列。默认回归、`--pilot 5` 平台样本和 `--direct` 直链分别写入根目录、`平台/` 和 `直链/`。各批的 `待验听.json` 保留时间段，`声音分类.json` 保留来源引用。
- 读取 25 张研究表中的相关字段，优先关联 784 张参考图和 05 表图片，按 03 表渠道选项关联 04 表参数。页面示意图和同版实拍分开记录。单下划线或双下划线后的来源 ID 均可识别。仅无静态线索、需核指位或存在冲突时安排画面取证。
- 直链 37 条，原有 4 条。余下 33 条分四批用时 137.421 秒，新增 24 条有效音轨，9 条未能提取。累计 28 条有音轨，24 条产出 90 个候选时间段，去重后 81 个 WAV，均待验听。重跑本地缓存用 `python -m pipelines.video_intake --direct`，逐条查看 `直链/音轨复查.json`。
- 统一队列共 548 条，含 54 个 BV、457 个 YouTube 视频及 37 条直链。另选的平台小批中，5 个 BV 返回 412，5 个 YouTube 要求登录或验证，未取得新音轨。原 10 条回归单列，已有 6 份 SRT 共 591 条，4 份待补，未导入真实回归 MP4。
- 原 21 项离线测试通过，新增 4 项导入测试后共 **25 项通过**。另用已缓存商品视频的隔离副本实测 FFmpeg 导入和重复文件清理。插件批量导出仍待实测。
- `python -m pipelines.video_intake.draft` 只生成 `v09_draft/` 草案。只读运行 `python -m backend.release check .local/intake/v09_draft/frozen.json .local/intake/v09_draft/evidence.json`。本轮三款轴体被逐版阻断，未完成三品类验收。

## 输入与断点

- 默认从[方案 11](../../docs/technical/11-商品视频批量采集方案.md)读取 BV 链接。可用 `queue.json` 替换，例如 `[{"id":"BV1J1421R7iT","p":1,"原表ID":"","versionId":"","configuration":"","型号":"提拉米苏轴"}]`。多个引用可共用编号。AV 必须先在 `aliases.json` 给出经核对的 AV 到 BV 字典。未核实的配置留空。
- `视频补采/字幕/BV号_p1.srt` 优先，首 P 兼容 `BV号.srt`。支持从同名 ZIP 补入缺失的平铺 BV 字幕，不覆盖已有文件。保留 UTF-8 SRT 时间轴，拒绝重叠或越界。未提供媒体时仅校验字幕内部顺序。SRT 原始分条未必对应自然语言完整句子。
- 浏览器导出的视频保存到 `cache/BV号_p1/source.mp4`，也可将分轨文件分别命名为 `video.bin`、`audio.bin`。再次执行默认命令即可。单条状态在 `cache/编号/state.json`，按输入摘要、处理版本和产物摘要决定是否重跑。源文件损坏时先隔离坏文件，再补放正确文件。保留一轮和二轮各自的索引副本。
- 默认不联网。仅有权保存时使用 `--pilot 5 --fetch audio` 探测双平台各 5 条并优先取低码率纯音轨。视频仅在 `--pass2 --fetch video` 且有取证理由和指定帧时间时补取。`restricted.json` 按编号记录失败，412 跳过单条，429 另按主机暂停。只在限制解除后人工移除对应记录。不读取浏览器凭据。
- `--direct` 从 01、02、05、07、25 表建队，默认仅接受 cdn.shopify.com、assets2.razerzone.com 上有媒体后缀的 HTTPS 链接。加 `--limit 10` 最多尝试 10 条缺失直链，单文件上限 80 MiB。优先音频，视频直链下载后默认只留音轨。版本和配置按原表 ID 与版本编号联合匹配，页面级来源不继承试听装机参数。
- 一轮按相邻字幕和末句到片尾划窗，从窗口前最多三条字幕识别引导词。两端各留 250 ms，长间隙也可进入能量筛选。按绑定边界拆窗后逐段扫描 3–5 秒，拒绝一段仍继续后续扫描。余量 6–8 秒时给末段至少留 3 秒，不足 3 秒的零头舍弃。按 PCM 内容和采样格式去重。无字幕默认进入二轮。无禁区或分段约束的独立直链试听音频在 2–10 秒时免扣头尾，超过 8 秒分两段。普通无字幕音轨零命中时，在没有避让或绑定区间的前提下用 3 秒窗每 250 ms 复查，至少 3 次突升才可能入选。复查段标记 retry，仍须验听。能量无法可靠鉴别人声、配乐或跨轴，须人工验听。
- 选择复筛条目写入 `pass2.json`，例如 `{"BV1Li4y167aZ_p1":{"frames":[114000],"threshold":60,"blocked":[[5000,9000]],"notes":"核对定位板"}}`。时间单位为毫秒，threshold 为 PCM16 的 50 ms 均方根门槛。运行 `python -m pipelines.video_intake --pass2`，只处理列出的编号，不下载。直链使用 `直链/pass2.json` 并同时指定 `--direct --pass2`。无字幕搜索整轨时需人工指定禁区，不能把候选视为已核验。
- 输出含复核索引、标签、缺项、二轮队列、待提取 JSON 和 batches.jsonl。直链报表另存于 `直链/`。最近执行的阶段刷新对应条目，先跑一轮再跑二轮可恢复二轮视图。音频缓存命中率以本次处理条目数为分母。试听与画面按索引回查，原始音量不调整，不推算声级。

## 本地规则与分类

[默认词表及来源](rules.json)随代码保存。可在 `.local/intake/rules.json` 仅写需要覆盖的字段。`tags`、`suspects` 和 `hosts` 各自整项替换，`videos` 按视频编号逐字段合并。禁区用 `blocked`，核对提示用 `frameHint`，不会自动改写字幕。复筛计划的禁区与视频禁区取并集，计划提供的 segments 替换该条默认分段。调整规则后先重跑一轮，再运行定向复筛。

以下为格式示例，时间单位为毫秒，区间含起点、不含终点。请只绑定有证据的配置。时间倒序、交叉或缺原表编号会报错。

```json
{
  "videos": {
    "BV0000000000_p1": {
      "segments": [
        {"start": 10000, "end": 20000, "原表ID": "示例", "versionId": "零售版示例", "品类": "轴体", "品牌": "示例", "型号": "示例", "方式": "裸按", "键位": "待核"},
        {"start": 20000, "end": 35000, "原表ID": "示例", "configuration": "自装示例", "方式": "上机", "键位": "空格", "授权状态": "待核"}
      ]
    }
  }
}
```

`声音分类.json` 按来源引用逐行记录分类路径、配置、方式、键位、起止毫秒、上下文、授权状态和 WAV 文件名。明确绑定的区间只列对应配置，未绑定的片段列出来源候选。未核信息保持待核，文件数按 file 去重。仅改词表会刷新提取结果，修改禁区或绑定会重新切片，均不触发下载。

## 回退

停止运行即可停用。保留本地素材与既有工作，移除本次新增的工作流目录并撤回对应文档增量即可回退。未核实官方价格、同版图、站内实播、实测 dBA、适用曲线与授权前，不得交付 [V09](../../backend/release.py) 发布。
