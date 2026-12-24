"""单进程隔离 MiniSkydive，仅接收实验管道的合成转写。"""
import asyncio
import contextlib
import json
from pathlib import Path
import sys
import tempfile

sys.path.insert(0,str(Path(__file__).resolve().parent))
from mini_skydive_replay import prepare, forbid_io, ScriptedLLM


class FollowUpAdapter(ScriptedLLM):
    """上游在第二次请求时使用 New user request，沿用同一个只读替身。"""
    async def stream_fast_action(self,messages):
        last=messages[-1]
        content=last['content'].replace('New user request (voice): ','User request (voice): ',1)
        async for item in super().stream_fast_action([*messages[:-1],{**last,'content':content}]):
            yield item


async def run(work):
    from skydive_agent.actions.executor import DryRunExecutor
    from skydive_agent.agent.runtime import SkyDiveRuntime
    from skydive_agent.audio.asr import MockASR
    from skydive_agent.config import AppConfig, VADConfig
    cfg=AppConfig(vad=VADConfig(backend='energy'))
    cfg.context.runs_dir=str(work/'events')
    cfg.agent.allow_slow_bash=cfg.agent.auto_capture_screen=False
    cfg.agent.early_action_on_partial=cfg.agent.dry_run=True
    llm=FollowUpAdapter(False)
    runtime=SkyDiveRuntime(cfg,llm=llm,asr=MockASR(),executor=DryRunExecutor())
    accepted=[]
    def listen(event):
        if event.type=='input.accepted':
            accepted.append(event.data['text'])
    runtime.on_event(listen)
    print('ready',file=sys.__stdout__,flush=True)
    try:
        for line in sys.stdin:
            final,text=json.loads(line)
            accepted.clear()
            llm.prompts.clear()
            if final:
                result=await runtime.submit_text(text,source='voice',wait=True)
                output=accepted
            else:
                result=await runtime.submit_partial_speech(text,allow_instant_match=False,wait=True)
                output=llm.prompts
            if result['status'] not in ('early_noop','completed'):
                output=[]
            print(json.dumps([output,result['status']]),file=sys.__stdout__,flush=True)
    finally:
        await runtime.aclose()


if __name__=='__main__':
    sys.addaudithook(forbid_io)
    with tempfile.TemporaryDirectory() as tmp,contextlib.redirect_stdout(sys.stderr):
        prepare(Path(sys.argv[1]),Path(tmp))
        asyncio.run(run(Path(tmp)))
