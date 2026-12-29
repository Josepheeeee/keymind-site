"""用 python -m backend.harness_replay <path> 离线核对单轮录制文件。"""

import argparse
import json
from pathlib import Path

from backend.infrastructure.replay import ReplayEngine, TurnCassette


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("path", type=Path)
    args = parser.parse_args(argv)
    try:
        cassette = TurnCassette.load(args.path)
    except (OSError, ValueError):
        # 校验错误可能包含路径和原始模型输入。
        print(json.dumps({"passed": False, "error": "invalid_cassette"}))
        return 2
    result = ReplayEngine().replay(cassette)
    print(json.dumps({
        "cassetteId": cassette.cassetteId, "passed": result.passed, "diff": result.diff,
    }))
    return 0 if result.passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
