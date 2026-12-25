"""按录音原文提名型号。VAD 只标注疑似语音，不作字幕或事实来源。"""
import hashlib
import re
from functools import lru_cache
from . import core, media
from .planning import KEY, read
from .core import save, digest, inspect_wav, asr_intervals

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



def migrate_aux(base):
    """VAD 掩码与识别稿同目录但不同文件名，不覆盖冲突原件。"""
    old = base/"采音/asr_aux"
    dest = base/"asr_aux"
    if old.is_symlink() or dest.is_symlink():
        raise ValueError("辅助目录不能为链接")
    dest.mkdir(exist_ok=True)
    if not old.exists():
        return
    moves = []
    for f in old.iterdir():
        if f.is_symlink() or not f.is_file() or not re.fullmatch(KEY+r"(?:\.json|\.asr_aux\.srt)", f.name):
            raise ValueError("辅助目录存在待核原件")
        target = dest/(f.stem+".notes.json" if f.suffix==".json" else f.name)
        if target.exists() or target.is_symlink():
            raise ValueError("辅助稿重名，保留原件")
        moves.append((f,target))
    for f,target in moves:
        f.rename(target)
    old.rmdir()


@lru_cache(maxsize=1)
def detector(base):
    return Vad(base/"采音/vad/silero_vad/data/silero_vad.onnx")


def voice(base,key,wav,sha,duration):
    mask = base/"asr_aux"/(key+".json")
    data = read(mask,{})
    if data.get("wavHash")!=sha:
        if data and not data.get("wavHash"):
            raise ValueError("外部避让区间缺少音轨指纹，保留原件待核")
        data = detector(base).detect(wav,duration)
        data["wavHash"] = sha
        save(mask,data)
    return asr_intervals(mask,duration)


def original(base,key):
    path = base/"视频补采/字幕"/(key+".srt")
    if not path.exists() and key.endswith("_p1"):
        path = path.with_name(key[:-3]+".srt")
    return path


def timeline(base,key,duration):
    path = original(base,key)
    if not path.exists():
        return []
    cues = core.parse(path.read_text("utf-8-sig"),duration)
    if not cues:
        raise ValueError("原字幕为空")
    return cues


def native(raw,converted,duration):
    text,cues = precise_srt(raw["body"],converted)
    if cues[-1]["end"]>duration:
        raise ValueError("字幕越界")
    if not re.search("键盘|键帽|键位|轴体|上机|试轴|打字音|机械轴|静音轴|定位板|keyboard|keycaps?|switches",
                     " ".join(c["text"] for c in cues),re.I):
        raise ValueError("缺少主题证据，隔离待核")
    return text,cues


def precise_srt(lines,converted):
    """从原始秒数生成毫秒时间码，交叉检查转换器的截断误差与句子边界。"""
    from decimal import Decimal, ROUND_HALF_UP
    def stamp(seconds):
        value=int((Decimal(str(seconds))*1000).to_integral_value(rounding=ROUND_HALF_UP))
        h,rem=divmod(value,3600000)
        m,rem=divmod(rem,60000)
        s,ms=divmod(rem,1000)
        return f"{h:02}:{m:02}:{s:02},{ms:03}"
    text="".join(f"{i}\n{stamp(line['from'])} --> {stamp(line['to'])}\n{line['content']}\n\n"
                 for i,line in enumerate(lines,1))
    cues=core.parse(text)
    original=core.parse(converted) if converted is not None else cues
    if not cues or len(cues)!=len(lines) or len(original)!=len(lines) or any(
            c["text"]!=other["text"] or c["text"]!=line["content"].strip()
            or any(abs(c[t]-other[t])>1 for t in ("start","end"))
            for c,other,line in zip(cues,original,lines)):
        raise ValueError("逐句回读不一致")
    return text,cues


@lru_cache(maxsize=1)
def recognizer(model):
    import sherpa_onnx
    if (digest(model/"model.int8.onnx")!="c71f0ce00bec95b07744e116345e33d8cbbe08cef896382cf907bf4b51a2cd51"
        or hashlib.sha1(b"blob 315894\0"+(model/"tokens.txt").read_bytes()).hexdigest()
        !="2cfc92fc2ff26aaa690b7c01fd96b41109413881"):
        raise ValueError("模型或词表不符")
    return sherpa_onnx.OfflineRecognizer.from_sense_voice(
        model=str(model/"model.int8.onnx"),tokens=str(model/"tokens.txt"),
        num_threads=2,language="zh",use_itn=True)


def transcribe(engine,wav,intervals):
    import numpy as np
    samples=np.frombuffer(media.run("-i",wav,"-ac","1","-ar","16000","-f","s16le","pipe:1"),
                          dtype="<i2").astype("float32")/32768
    for start,end in intervals:
        if end-start<480:
            continue
        stream=engine.create_stream()
        stream.accept_waveform(16000,samples[start*16:end*16])
        engine.decode_stream(stream)
        text=stream.result.text.strip()
        if text:
            yield dict(start=start,end=end,text=text)


def speech_notes(base,key,wav,intervals,enabled):
    root=base/"asr_aux"
    dest=root/(key+".notes.json")
    srt=root/(key+".asr_aux.srt")
    sig=digest(root/(key+".json"))
    notes=read(dest,{})
    if notes.get("mask")==sig and notes.get("source")=="asr_aux":
        records=notes["待核语段"]
    elif not enabled or not any(z-a>=480 for a,z in intervals):
        return []
    else:
        engine=recognizer(base/"采音/sensevoice")
        records=list(transcribe(engine,wav,intervals))
        matched=sum(bool(re.search("键盘|键帽|轴体|轴心|轴座|打字音|上机|定位板|空格键|键位|手感|按键",c["text"]))
                    for c in records)
        notes=dict(source="asr_aux",engine="SenseVoice-2024-07-17",mask=sig,
                   语段数=len(records),主题命中数=matched,待核语段=records if matched>=2 else [])
        if dest.exists() or srt.exists():
            raise ValueError("已有辅助稿与音轨不匹配，请先核验")
        save(dest,notes)
        records=notes["待核语段"]
    if records:
        def stamp(ms):
            return f"{ms//3600000:02}:{ms//60000%60:02}:{ms//1000%60:02},{ms%1000:03}"
        text="".join(f"{i}\n{stamp(c['start'])} --> {stamp(c['end'])}\n{c['text']}\n\n"
                     for i,c in enumerate(records,1))
        if core.parse(text,inspect_wav(wav))!=records:
            raise ValueError("转写时间轴无效")
        if not srt.exists():
            srt.write_text(text,"utf8")
        elif core.parse(srt.read_text("utf-8-sig"))!=records:
            raise ValueError("辅助稿内容冲突")
    return records


def card_index(base,key,begin,duration):
    """针对 852×480 左侧参数卡模板。只保存辅助识别，不自动写型号。"""
    import cv2
    import numpy as np
    from rapidocr_onnxruntime import RapidOCR
    if not re.fullmatch(KEY,key) or begin<0:
        raise ValueError("无效分 P 或起点")
    src=base/"cache"/key/"source.mp4"
    root=base/"采音/ocr_aux"
    root.mkdir(parents=True,exist_ok=True)
    if not begin<duration<=1800000:
        raise ValueError("模板仅适用于半小时以内的缓存")
    def crop(box):
        return media.run("-i",src,"-an","-vf",f"fps=4,crop={box},format=gray",
                         "-pix_fmt","gray","-f","rawvideo","pipe:1")
    frames=np.frombuffer(crop("156:110:36:130"),np.uint8).reshape(-1,110,156)
    diff=np.abs(np.diff(frames[:,5:90,10:134].astype("int16"),axis=0)).mean((1,2))
    changes=np.where(diff>10)[0]+1
    spans=[(int(a)*250,int(b)*250) for a,b in zip(changes,changes[1:]) if a*250>=begin and b-a>=12]
    del frames
    if not spans:
        raise ValueError("未找到稳定卡片")
    bands=np.frombuffer(crop("156:24:34:216"),np.uint8).reshape(-1,24,156)
    detector=RapidOCR(intra_op_num_threads=2,inter_op_num_threads=1)
    images=[]
    for a,b in spans:
        band=bands[(a+b)//500,6:18]
        images.append(cv2.cvtColor(cv2.resize(band,None,fx=4,fy=4,interpolation=cv2.INTER_CUBIC),
                                   cv2.COLOR_GRAY2BGR))
    results,_=detector.text_rec(images,False)
    records=[dict(start=a,end=z,text=t,confidence=float(c),取样毫秒=((a+z)//500)*250,
                  取样区域=[34,222,156,12]) for (a,z),(t,c) in zip(spans,results,strict=True)]
    save(root/(key+".cards.json"),dict(source="ocr_aux",视频摘要=core.digest(src),
        stepMs=250,说明="画面卡片边界估计，需核对实际换轴和指位",segments=records))
    print(key,len(records),"个卡片窗口")
