"""按录音原文提名型号。VAD 只标注疑似语音，不作字幕或事实来源。"""
import re
from . import media

# 只匹配目录中有明确对应的名称，不把泛称映射到具体代次。
RULES = {
    "KM0271": r"keychron k2(?: pro| max)?\b(?! he)",
    "KM0275": r"keychron k10(?: pro| max)?\b",
    "KM0422": r"keychron k3(?: pro| max)?\b",
    "KM0424": r"keychron k7 (?:pro|max)\b",
    "KM0256": r"keychron q2\b(?! he)",
    "KM0313": r"leopold fc660m\b",
    "KM0318": r"leopold fc980m(?: ?pd)?\b",
    "KM0704": r"logitech k120\b",
    "KM0711": r"apple magic keyboard\b(?! 2| with| for)",
    "KM0820": r"cherry (?:mx )?reds?\b",
    "KM0821": r"cherry mx blacks?\b",
    "KM0822": r"(?:cherry mx|leopold fc660m, mx) browns?\b",
    "KM0823": r"cherry mx blues?\b",
    "KM0824": r"cherry mx clears?\b",
    "KM0860": r"kailh box white v2\b",
    "KM0862": r"kailh box (?:jade|navy)\b",
    "KM0932": r"\b(?:sakurios?|ros[eé]lios?)\b",
}


def identify(item, rules=None):
    text=" ".join((item["title"]+" "+item["description"]).split())
    if re.search(r"\b(?:synthesized|simulator|remix|music|song|mouse|keychain|various kinds|background noises)\b",text,re.I):
        return []
    if not re.search(r"typ(?:ing|e)|keyboard|keystrokes?|switches|轴体试听|leopold fc|fox leaf|裸按|上机",text,re.I):
        return []
    installed=re.search(r"keyboard|\btyping\b|fox leaf 60|leopold fc|上机",text,re.I)
    bare=re.search(r"裸按|unmounted|off.board",text,re.I)
    method="待核" if bool(installed)==bool(bare) else ("上机" if installed else "裸按")
    result=[]
    for pid,pattern in {**RULES,**(rules or {})}.items():
        match=re.search(pattern,text,re.I)
        if match:
            result.append(dict(原表ID=pid,命中=match[0],方式=method,versionId="",
                               configuration=text[:320],记录类型="试听配置待核"))
    return result


class Vad:
    def __init__(self, model):
        import onnxruntime as ort
        options=ort.SessionOptions()
        options.intra_op_num_threads=1
        options.inter_op_num_threads=1
        self.session=ort.InferenceSession(str(model),options,providers=["CPUExecutionProvider"])

    def detect(self, wav, duration):
        import numpy as np
        # 仅模型输入重采样，切片读取原 PCM。
        data=media.run("-i",wav,"-ac","1","-ar","16000","-f","s16le","pipe:1")
        signal=np.frombuffer(data,dtype="<i2").astype("float32")/32768
        state=np.zeros((2,1,128),dtype="float32")
        context=np.zeros(64,dtype="float32")
        segments=[]
        for n in range(0,len(signal),512):
            frame=signal[n:n+512]
            x=np.concatenate([context,np.pad(frame,(0,512-len(frame)))])
            prob,state=self.session.run(None,{"input":x[None,:],"state":state,"sr":np.array(16000,dtype="int64")})
            context=x[-64:]
            if prob.item()>=0.5:
                ms=n//16
                start,end=max(0,ms-160),min(duration,ms+192)
                if segments and segments[-1]["end"]>=start:
                    segments[-1]["end"]=end
                else:
                    segments.append(dict(start=start,end=end))
        return dict(source="asr_aux",engine="silero_vad_6.2.0",segments=segments)

