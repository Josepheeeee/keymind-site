"""采集策略。路径构造不产生 I/O，只有显式运行才建立目录。"""
from dataclasses import dataclass, field
import math
import os
from pathlib import Path

PLATFORMS = ("bilibili", "douyin", "xiaohongshu")
TYPES = ("review", "typing")
TITLE_NOISE = r"直播回放|鼠标垫|笔记本维修|钢琴(?!轴)|游戏实况|壁纸|电竞比赛|抽奖结果|键帽展示"


def intake_root() -> Path:
    return Path(os.environ.get("KEYMIND_INTAKE_ROOT") or r"E:\keymind_intake_v3")


@dataclass(frozen=True)
class IntakeConfig:
    root: Path = field(default_factory=intake_root)
    platforms: tuple[str, ...] = field(default=PLATFORMS, init=False)
    review_target: int = 4
    typing_target: int = 2
    max_per_product: int = 8
    risk_threshold: int = 3
    cooldown: float = 600
    delays: dict[str, tuple[float, float]] = field(default_factory=lambda: {
        "bilibili": (3, 6), "douyin": (6, 12), "xiaohongshu": (6, 12)})
    durations: dict[str, tuple[int, int]] = field(default_factory=lambda: {
        "review": (30, 2700), "typing": (10, 1200)})
    title_noise: str = TITLE_NOISE
    cleanup_video: bool = True

    def __post_init__(self):
        object.__setattr__(self, "root", Path(self.root))
        if not (3 <= self.review_target <= 5 and 2 <= self.typing_target <= 3
                and self.review_target + self.typing_target <= self.max_per_product <= 8):
            raise ValueError("评测目标 3–5，打字音目标 2–3，合计不得超过单款上限 8")
        if self.risk_threshold < 1 or not math.isfinite(self.cooldown) or self.cooldown < 0:
            raise ValueError("熔断阈值或冷却时间非法")
        for keys, bounds in ((PLATFORMS, self.delays), (TYPES, self.durations)):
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
    def runtime_dir(self):
        return self.root / "runtime"

    @property
    def profile_dir(self):
        return self.root / "profile"

    def cookie_file(self, platform):
        if platform not in PLATFORMS:
            raise ValueError(platform)
        return self.runtime_dir / f"cookies_{platform}.txt"

    def asset_dir(self, platform, source_id):
        return self.root / "raw" / platform / source_id
