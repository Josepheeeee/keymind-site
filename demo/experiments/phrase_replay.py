"""macOS 合成语音。--live 在两种切段上限下送相同样本给 DeepSeek，按量计费。"""
import argparse
from pathlib import Path
import subprocess
import sys
import tempfile
import wave

sys.path.insert(0,str(Path(__file__).resolve().parents[2]))
from demo.asr import Utterance, BLOCK, deepseek_transcribe

CASES = [
    '这个分贝是什么意思',
    '我想买右边这把',
    '加',
    '我平常在办公室用键盘几乎每天都用主要是敲代码和写文档所以我想要一个五百元以内的无线键盘还要带独立数字区',
    '我想把这两把键盘放在一起比较一下因为我主要在公司用有时候要开会记录平时还要做很多表格但是先别帮我选右边这把',
]


def synth(folder, phrase):
    src = Path(folder)/'speech.aiff'
    dest = src.with_suffix('.wav')
    subprocess.run(['say','-v','Tingting','-r','155','-o',str(src),phrase],check=True)
    subprocess.run(['afconvert','-f','WAVE','-d','LEI16@16000','-c','1',str(src),str(dest)],check=True)
    with wave.open(str(dest)) as wav:
        return wav.readframes(wav.getnframes())


def run(key=None):
    with tempfile.TemporaryDirectory() as folder:
        for i,text in enumerate(CASES,1):
            audio = synth(folder,text)
            for maximum in (10,15):
                rec = Utterance(remote=lambda pcm: deepseek_transcribe(pcm,key) if key else '片段',max_seconds=maximum)
                results = []
                for n in range(0,len(audio),BLOCK):
                    results.extend(rec.accept(audio[n:n+BLOCK]))
                results.extend(rec.accept(b'',final=True))
                print(i, '秒',round(len(audio)/32000,2),'上限',maximum,'段数',len(results),
                      [row['text'] for row in results],flush=True)


if __name__=='__main__':
    import getpass
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--live', action='store_true')
    run(getpass.getpass('DeepSeek 密钥（不回显） ') if parser.parse_args().live else None)
