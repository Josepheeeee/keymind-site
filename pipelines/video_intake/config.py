"""采集策略。路径构造不产生 I/O，只有显式运行才建立目录。"""
from dataclasses import dataclass, field
import math
import os
from pathlib import Path

ALL_PLATFORMS = ("bilibili", "douyin", "xiaohongshu")
DEFAULT_PLATFORMS = ("bilibili",)
PLATFORMS = ALL_PLATFORMS  # 兼容旧调用方及三平台历史原料。
TYPES = ("review", "typing")
TITLE_NOISE = r"直播回放|鼠标垫|笔记本维修|钢琴(?!轴)|游戏实况|壁纸|电竞比赛|抽奖结果|键帽展示"


def intake_root() -> Path:
    return Path(os.environ.get("KEYMIND_INTAKE_ROOT") or r"E:\keymind_intake_v3")


def validate_max_passes(max_passes: int):
    if type(max_passes) is not int or max_passes not in (1, 2):
        raise ValueError("--max-passes 仅支持 1 或 2")


@dataclass(frozen=True)
class IntakeConfig:
    root: Path = field(default_factory=intake_root)
    platforms: tuple[str, ...] = field(default=DEFAULT_PLATFORMS, kw_only=True)
    review_target: int = 4
    typing_target: int = 5
    max_per_product: int = 10
    risk_threshold: int = 3
    cooldown: float = 600
    delays: dict[str, tuple[float, float]] = field(default_factory=lambda: {
        "bilibili": (3, 6), "douyin": (6, 12), "xiaohongshu": (6, 12)})
    durations: dict[str, tuple[int, int]] = field(default_factory=lambda: {
        "review": (30, 2700), "typing": (10, 1200)})
    title_noise: str = TITLE_NOISE
    cleanup_video: bool = True
    download_workers: int = 3
    delay_scale: float = field(default=1.0, kw_only=True)
    max_circuit_recoveries: int = field(default=0, kw_only=True)
    max_cooldown: float = field(default=1800.0, kw_only=True)
    risk_backoff: bool = field(default=False, kw_only=True)
    max_passes: int = field(default=2, kw_only=True)
    search_min_interval: float = field(default=0.0, kw_only=True)

    def __post_init__(self):
        object.__setattr__(self, "root", Path(self.root))
        if (not isinstance(self.platforms, (list, tuple)) or not self.platforms
                or any(p not in ALL_PLATFORMS for p in self.platforms)):
            raise ValueError("须至少选择一个支持的平台")
        object.__setattr__(self, "platforms", tuple(dict.fromkeys(self.platforms)))
        if not (3 <= self.review_target <= 5 and 2 <= self.typing_target <= 6
                and self.review_target + self.typing_target <= self.max_per_product <= 12):
            raise ValueError("评测目标 3–5，打字音目标 2–6，单款上限须覆盖两桶合计且最多 12")
        if self.risk_threshold < 1 or not math.isfinite(self.cooldown) or self.cooldown < 0:
            raise ValueError("熔断阈值或冷却时间非法")
        validate_max_passes(self.max_passes)
        for label, value in (("--delay-scale", self.delay_scale), ("最大冷却时间", self.max_cooldown),
                             ("--search-min-interval", self.search_min_interval)):
            if (isinstance(value, bool) or not isinstance(value, (int, float))
                    or not math.isfinite(value) or value < 0):
                raise ValueError(f"{label} 必须是有限非负数")
        if type(self.max_circuit_recoveries) is not int or self.max_circuit_recoveries < 0:
            raise ValueError("--max-circuit-recoveries 必须是非负整数")
        if not isinstance(self.risk_backoff, bool):
            raise ValueError("风控退避开关必须是布尔值")
        if type(self.download_workers) is not int or not 1 <= self.download_workers <= 4:
            raise ValueError("下载线程数必须是 1–4 的整数")
        for keys, bounds in ((self.platforms, self.delays), (TYPES, self.durations)):
            for key in keys:
                lo, hi = bounds[key]
                if not 0 <= lo <= hi < math.inf:
                    raise ValueError(key)

    def target(self, kind):
        return {"review": self.review_target, "typing": self.typing_target}[kind]

    @property
    def index_dir(self):
        return self.root / "index"

    @property
    def derived_dir(self):
        return self.root / "derived"

    def clips_dir(self, platform, source_id):
        return self.derived_dir / "clips" / platform / source_id

    def specs_dir(self, platform, source_id):
        return self.derived_dir / "specs" / platform / source_id

    @property
    def runtime_dir(self):
        return self.root / "runtime"

    @property
    def profile_dir(self):
        return self.root / "profile"

    def cookie_file(self, platform):
        if platform not in ALL_PLATFORMS:
            raise ValueError(platform)
        return self.runtime_dir / f"cookies_{platform}.txt"

    def asset_dir(self, platform, source_id):
        return self.root / "raw" / platform / source_id
