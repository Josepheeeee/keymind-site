"""离线回放 MiniSkydive 的调度。只读已核对的本地源码，不读取音频。

python3 -I -B demo/experiments/mini_skydive_replay.py /path/to/MiniSkydive
Python 3.11+，使用上游 Python 依赖中的 Pillow、httpx、pydantic、Starlette、numpy、websockets。
输入均为合成样本。调度器来自上游，模型输出预设，不能评估语义正确率或识别耗时。
"""
import argparse
import asyncio
import hashlib
import json
from pathlib import Path
import sys
import tempfile


COMMIT = "1d828838ad9a9900a343149898f28bd771608701"
SOURCE_SHA256 = "a975a9ec05fe5a3f43b546806304bff6174211148c73ac06fb6ab6ef77f70350"


def prepare(root, work):
    """仅导入该提交的 Python 源码，排除本地字节码、动态库和用户配置。"""
    digest = hashlib.sha256()
    for path in sorted((root / "src/skydive_agent").rglob("*.py")):
        relative = path.relative_to(root)
        data = path.read_bytes()
        digest.update(relative.as_posix().encode() + b"\0" + hashlib.sha256(data).digest())
        target = work / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
    if digest.hexdigest() != SOURCE_SHA256:
        raise SystemExit(f"源码不匹配，请提供 MiG-NJU/MiniSkydive 的 {COMMIT} 版本")
    sys.path.insert(0, str(work / "src"))


def forbid_io(event, args):
    if event in {"socket.connect", "socket.getaddrinfo", "socket.sendto", "socket.bind",
                 "subprocess.Popen", "os.system", "os.exec", "os.posix_spawn"}:
        raise PermissionError(event)
    if event == "import" and args[0] in {"Quartz", "sounddevice", "onnxruntime", "sherpa_onnx"}:
        raise ImportError(args[0])


class ScriptedLLM:
    last_ttft_ms = None
    last_usage = {}

    def __init__(self, delayed):
        self.delayed = delayed
        self.started = asyncio.Event()
        self.cancelled = 0
        self.prompts = []

    async def stream_fast_action(self, messages):
        prompt = messages[-1]["content"]
        partial = "Trigger: partial_speech" in prompt
        prefix = "Partial utterance so far: " if partial else "User request (voice): "
        self.prompts.append(prompt.split(prefix, 1)[1].splitlines()[0])
        if not partial:
            yield 'say "收到定稿"\ndone "ok"\n'
        elif self.delayed:
            self.started.set()
            try:
                await asyncio.sleep(1)
            except asyncio.CancelledError:
                self.cancelled += 1
                raise
            yield 'say "过期草稿"\n'
        else:
            yield "noop\n"


async def replay(directory, label, drafts, final, *, delayed=False):
    from skydive_agent.actions.executor import DryRunExecutor
    from skydive_agent.agent.runtime import SkyDiveRuntime
    from skydive_agent.audio.asr import MockASR
    from skydive_agent.config import AppConfig, VADConfig

    cfg = AppConfig(vad=VADConfig(backend="energy"))
    cfg.context.runs_dir = str(directory / label)
    cfg.agent.allow_slow_bash = cfg.agent.auto_capture_screen = False
    cfg.agent.early_action_on_partial = cfg.agent.dry_run = True
    llm = ScriptedLLM(delayed)
    runtime = SkyDiveRuntime(cfg, llm=llm, asr=MockASR(), executor=DryRunExecutor())
    events = []

    def record(event):
        for key in ("text", "reason", "verb", "status"):
            if key in event.data:
                events.append((event.type, event.data[key]))
                break

    runtime.on_event(record)
    states = []
    try:
        for draft in drafts:
            result = await runtime.submit_partial_speech(draft, wait=not delayed)
            states.append(result["status"])
        if delayed:
            await asyncio.wait_for(llm.started.wait(), 2)
        if final is None:
            await runtime.stop_current(reason="user_stop")
        else:
            result = await runtime.submit_text(final, source="voice", wait=True)
            states.append(result["status"])
        accepted = [text for kind, text in events if kind == "input.accepted"]
        replies = [text for kind, text in events if kind == "assistant.reply"]
        print(json.dumps(dict(label=label, prompts=llm.prompts, states=states, events=events,
                              cancelled=llm.cancelled, accepted=accepted), ensure_ascii=False))
        expected = [final] if final else []
        assert llm.prompts == drafts + expected
        assert accepted == expected and llm.cancelled == int(delayed)
        assert replies == (["收到定稿"] if final else [])
        assert states == (["early_started"] if delayed else ["early_noop"] * len(drafts)) + (
            ["completed"] if final else []
        )
        actions = [value for kind, value in events if kind == "action.emit" and value != "noop"]
        assert actions == (["say", "done"] if final else [])
        if delayed:
            assert ("task.stopped", "superseded_by_new_input" if final else "user_stop") in events
    finally:
        await runtime.aclose()


async def run(work):
    first = "找一把纯有线键盘"
    second = first + "，配列七五，颜色白色"
    await replay(work, "连续补充", [first, second], second + "，轴体要静音轴")
    await replay(work, "延迟改口", ["帮我挑左边那款"], "改成右边那款", delayed=True)
    await replay(work, "取消", ["帮我把它加进对比"], None, delayed=True)
    # 两条合成口播的实际转写，仅保留按顺序出现的文本，不复刻真实耗时。
    draft = "帮我找一把办公室写报告用的。"
    await replay(work, "合成转写一", [draft, "帮我找一把办公室写报告用的键盘连接方式，只要有线的。配列选七五。"],
                 "帮我找一把办公室写报告用的键盘连接方式，只要有线的。配列选七五配列，外壳要白色的轴体，我想用静音轴。")
    await replay(work, "合成转写二", [draft, "帮我找一把办公室写报告用的键盘连接方式，只要有线的。排列选七五配。"],
                 "帮我找一把办公室写报告用的键盘，连接方式只要有线的。配列选七五配列，外壳要白色的轴体，我想用金银轴。")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path, help="已核对的 MiniSkydive 仓库根目录")
    args = parser.parse_args()
    if not __debug__:
        raise SystemExit("请关闭 Python 优化模式以启用断言")
    sys.addaudithook(forbid_io)
    with tempfile.TemporaryDirectory() as tmp:
        prepare(args.root.resolve(), Path(tmp))
        asyncio.run(run(Path(tmp)))
