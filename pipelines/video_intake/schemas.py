"""原料包契约。搜索时的临时拉流凭证不属于归档元数据。"""
from dataclasses import asdict, dataclass, field, fields
from datetime import datetime, timezone
from enum import StrEnum
import json
import math
import re
from types import UnionType
from typing import get_args, get_origin

from .config import PLATFORMS, TYPES


def now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def require(condition, message):
    if not condition:
        raise ValueError(message)


def _is_type(value, kind):
    if get_origin(kind) is UnionType:
        return any(_is_type(value, k) for k in get_args(kind))
    if get_origin(kind) is list:
        return isinstance(value, list) and all(_is_type(x, get_args(kind)[0]) for x in value)
    if kind is float:
        return type(value) in (int, float) and math.isfinite(value)
    return type(value) is kind


class Record:
    def __post_init__(self):
        for f in fields(self):
            require(_is_type(getattr(self, f.name), f.type), f"{type(self).__name__}.{f.name}")

    def to_dict(self):
        return asdict(self)

    def to_json(self):
        return json.dumps(self.to_dict(), ensure_ascii=False, allow_nan=False)

    @classmethod
    def from_dict(cls, data):
        return cls(**data)

    @classmethod
    def from_json(cls, text):
        return cls.from_dict(json.loads(text))


def aliases(value):
    return tuple(dict.fromkeys(s.strip() for s in re.split(r"[()（）/／]", value) if s.strip()))


def _product_id(value):
    require(re.fullmatch(r"KM[0-9]{4}", value) and value != "KM0000", "商品编号非法")


@dataclass(frozen=True)
class Product(Record):
    product_id: str
    category: str
    brand: str
    model: str

    def __post_init__(self):
        super().__post_init__()
        _product_id(self.product_id)
        require(self.category in ("键盘", "轴体", "键帽") and self.brand_aliases and self.model_aliases,
                "缺少品类、品牌或型号")

    @property
    def brand_aliases(self):
        return aliases(self.brand)

    @property
    def model_aliases(self):
        return aliases(self.model)


def _validate_source(item):
    require(item.platform in PLATFORMS and item.video_type in TYPES, "来源或分类非法")
    require(re.fullmatch(r"[a-zA-Z0-9_-]{1,128}", item.source_id)
            and not re.fullmatch(r"(?i)con|prn|aux|nul|com\d|lpt\d", item.source_id), "来源编号非法")
    require(item.title.strip() and item.url.strip() and item.duration_sec >= 0, "来源信息非法")
    for chapter in item.chapters:
        start, end = chapter["start_sec"], chapter["end_sec"]
        require(isinstance(chapter["title"], str) and _is_type(start, float) and _is_type(end, float)
                and 0 <= start < end, "章节区间非法")


@dataclass
class Candidate(Record):
    platform: str
    source_id: str
    url: str
    title: str
    author: str = ""
    duration_sec: float = 0
    description: str = ""
    tags: list[str] = field(default_factory=list)
    chapters: list[dict] = field(default_factory=list)
    pinned_comment: str = ""
    is_video: bool = True
    stream_url: str = ""
    xsec_token: str = ""
    video_type: str = "review"
    is_compilation: bool = False
    matched_query: str = ""
    switch_hints: list[str] = field(default_factory=list)
    color_hints: list[str] = field(default_factory=list)

    def __post_init__(self):
        super().__post_init__()
        _validate_source(self)

    @property
    def key(self):
        return self.platform, self.source_id


def _digest(value):
    require(re.fullmatch("[a-f0-9]{64}", value), "SHA-256 非法")


@dataclass
class AudioMeta(Record):
    file: str
    codec: str
    sample_rate: int
    channels: int
    size_bytes: int
    sha256: str
    verified_decodable: bool
    duration_sec: float

    def __post_init__(self):
        super().__post_init__()
        require(re.fullmatch(r"audio\.[a-zA-Z0-9]+", self.file) and self.codec.strip()
                and min(self.sample_rate, self.channels, self.size_bytes, self.duration_sec) > 0
                and self.verified_decodable, "音轨未通过解码验证")
        _digest(self.sha256)


@dataclass
class SubtitleMeta(Record):
    source: str
    file: str | None = None
    line_count: int = 0
    sha256: str = ""

    def __post_init__(self):
        super().__post_init__()
        if self.source in ("pending", "none"):
            require(self.file is None and not self.line_count and not self.sha256, "字幕状态冲突")
        else:
            require(self.source in ("native_cc", "asr_funasr", "asr_sensevoice")
                    and self.file == "timeline.srt" and self.line_count > 0, "字幕元数据非法")
            _digest(self.sha256)


@dataclass
class RawMeta(Record):
    platform: str
    source_id: str
    url: str
    title: str
    product_ids: list[str]
    video_type: str
    is_compilation: bool
    duration_sec: float
    audio: AudioMeta
    collected_pass: int
    subtitle: SubtitleMeta = field(default_factory=lambda: SubtitleMeta("pending"))
    schema_version: str = "v3.2"
    author: str = ""
    matched_query: str = ""
    description: str = ""
    tags: list[str] = field(default_factory=list)
    chapters: list[dict] = field(default_factory=list)
    pinned_comment: str = ""
    collected_at: str = field(default_factory=now)
    voice_file: str = "voice.json"
    ocr_file: str | None = None
    switch_hints: list[str] = field(default_factory=list)
    color_hints: list[str] = field(default_factory=list)

    def __post_init__(self):
        super().__post_init__()
        _validate_source(self)
        require(self.schema_version in ("v3.1", "v3.2") and self.collected_pass in (1, 2)
                and self.duration_sec == self.audio.duration_sec and self.voice_file == "voice.json"
                and self.ocr_file in (None, "ocr_cards.json"), "原料包版本或引用非法")
        require(self.product_ids and len(set(self.product_ids)) == len(self.product_ids), "商品关联非法")
        for pid in self.product_ids:
            _product_id(pid)
        require(self.video_type == "typing" or self.subtitle.source != "none", "评测必须具备字幕")

    @property
    def key(self):
        return self.platform, self.source_id

    @classmethod
    def from_dict(cls, data):
        return cls(**{**data, "audio": AudioMeta.from_dict(data["audio"]),
                      "subtitle": SubtitleMeta.from_dict(data["subtitle"])})

    @classmethod
    def collected(cls, candidate, product_id, audio, pass_no):
        data = archive_fields(candidate.to_dict())
        for key in ("is_video", "stream_url", "xsec_token"):
            data.pop(key)
        data["duration_sec"] = audio.duration_sec
        return cls(**data, product_ids=[product_id], audio=audio, collected_pass=pass_no)


@dataclass
class VoiceInfo(Record):
    engine: str
    duration_sec: float
    speech_ratio: float
    bgm_ratio: float
    voice_spans: list[list[float]]
    bgm_spans: list[list[float]]

    def __post_init__(self):
        super().__post_init__()
        require(self.engine.strip() and self.duration_sec > 0, "检测引擎或音轨时长非法")
        for spans, ratio in ((self.voice_spans, self.speech_ratio), (self.bgm_spans, self.bgm_ratio)):
            require(0 <= ratio <= 1, "占比非法")
            last = 0
            for start, end in spans:
                require(last <= start < end <= self.duration_sec, "区间重叠或越界")
                last = end
            require(abs(sum(b-a for a, b in spans) / self.duration_sec - ratio) <= 0.001,
                    "区间与占比不一致")


@dataclass
class OcrCard(Record):
    time_sec: float
    text: str
    confidence: float
    active_panel: bool | None = None  # 仅能确定唯一活动分屏时标记，兼容历史画面卡。

    def __post_init__(self):
        super().__post_init__()
        require(self.time_sec >= 0 and self.text.strip() and 0 <= self.confidence <= 1, "画面卡非法")


class ErrorCode(StrEnum):
    CIRCUIT = "platform_circuit_open"
    RISK = "captcha_or_risk_control"
    COOKIE = "cookie_expired"
    ZERO = "search_zero_hit"
    PARSE = "search_parse_error"
    DOWNLOAD = "download_failed"
    TIMEOUT = "network_timeout"
    AUDIO = "audio_corrupt"
    ASR = "asr_failed"
    OCR = "ocr_failed"


RETRYABLE = frozenset({ErrorCode.CIRCUIT, ErrorCode.RISK, ErrorCode.ZERO, ErrorCode.DOWNLOAD,
                       ErrorCode.TIMEOUT, ErrorCode.ASR})


def public_url(url):
    return re.split(r"[?#]", url, 1)[0]


# 请求头可能含多项凭据。保守丢弃整行余部，URL 不保留查询串。
_SECRET = re.compile(
    r"""(?ix)(?:[\w-]*(?:cookie|token|authorization|signature|credential|password|secret|api[_-]?key)
        [\w-]*|sessdata|bili_jct|sid|session(?:id)?|web_session|auth|sign|key|w_rid)
        ["']?\s*[:=]\s*.*|\b(?:basic|bearer)\s+\S+|--cookies(?:-from-browser)?\s+.*"""
)


_LINK = re.compile(r"(?i)(?:https?:)?//[^\s]+")
_CONTACT = re.compile(r"[\w.+-]*@[\w.-]+|(?<!\d)\d{10,}|(?:微信|QQ|VX|联系)\s*[:：]\s*[\w.-]+", re.I)


def _clean_text(value):
    return _CONTACT.sub("[已脱敏]", _SECRET.sub("[已脱敏]", _LINK.sub("[链接]", value)))


# 公开标题可能含“【@801】”或“Key: 打字音”。只拦截明确的凭据和联系方式，
# 不使用日志中的宽泛 key/sign 规则，也不把标题中的署名当作邮箱。
_TITLE_PRIVATE = re.compile(
    r"(?i)(?:[\w.+-]+@[\w.-]+\.[a-z]+|(?<!\d)\d{10,}|(?:微信|QQ|VX|联系)\s*[:：]\s*[\w.-]+|"
    r"(?:cookies?|[\w-]*token|authorization|signature|credential|password|secret|api[_-]?key|"
    r"sessdata|bili_jct|sid|session(?:id)?|web_session|w_rid)\b[\"']?\s*[:=]\s*.*|"
    r"\bbearer\s+\S+)"
)


def public_title(value):
    return _TITLE_PRIVATE.sub("[已脱敏]", _LINK.sub("[链接]", value))


def archive_fields(data):
    """公开来源页独立保存。搜索缓存与归档正文不需要用户昵称、联系方式或跳转链接。"""
    data = dict(data, author="", url=public_url(data["url"]))
    data["title"] = public_title(data["title"])
    for name in ("description", "pinned_comment"):
        data[name] = _clean_text(data[name])
    data["tags"] = [_clean_text(t) for t in data["tags"]]
    data["chapters"] = [dict(c, title=_clean_text(c["title"])) for c in data["chapters"]]
    return data


def sanitize_detail(detail):
    clean = _clean_text(str(detail))
    clean = re.sub(r"\?[^\s]+", "", clean)
    return re.sub(r"(?i)[a-z]:[\\/]users[\\/][^\\/\s]+", "[HOME]", clean)[:1200]


@dataclass
class IssueRecord(Record):
    product_id: str
    platform: str
    stage: str
    code: ErrorCode
    pass_no: int
    detail: str = ""
    query: str = ""
    url: str = ""
    source_id: str = ""
    ts: str = field(default_factory=now)

    def __post_init__(self):
        self.code = ErrorCode(self.code)
        super().__post_init__()
        _product_id(self.product_id)
        require(self.platform in PLATFORMS and self.pass_no in (1, 2)
                and self.stage in ("search", "enrich", "download", "asr", "ocr"), "故障位置非法")
        require(re.fullmatch(r"[\w-]{0,128}", self.source_id), "故障来源编号非法")
        self.detail = sanitize_detail(self.detail)
        self.query = sanitize_detail(self.query)
        url = public_url(self.url)
        self.url = url if re.fullmatch(
            rf"https://(?:www\.)?{self.platform}\.com/(?:video/|explore/)?[\w-]+/?", url) else ""

    def to_dict(self):
        data = super().to_dict()
        data["pass"] = data.pop("pass_no")
        return data

    @classmethod
    def from_dict(cls, data):
        data = dict(data)
        if "pass" in data:
            data["pass_no"] = data.pop("pass")
        return cls(**data)
