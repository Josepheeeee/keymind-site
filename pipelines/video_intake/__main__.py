"""KeyMind 视频原料采集命令行。"""
import argparse
from pathlib import Path
import sys

from .catalog import PILOT_IDS, load_catalog, video_products
from .config import ALL_PLATFORMS, DEFAULT_PLATFORMS, IntakeConfig, intake_root
from .report import check_env, export_snapshots, verify
from .runner import Runner
from .schemas import sanitize_detail
from .state import IntakeState


def parser():
    cli = argparse.ArgumentParser(prog="python -m pipelines.video_intake",
                                  description="KeyMind V3.2 视频原料采集（默认仅 B 站）")
    action = cli.add_mutually_exclusive_group()
    action.add_argument("--check-env", action="store_true", help="离线检查 CUDA、依赖、模型及登录文件")
    action.add_argument("--login", action="store_true", help="在专用 Chromium 配置中扫码登录")
    action.add_argument("--pilot", action="store_true", help="固定 14 款试点")
    action.add_argument("--all", action="store_true", help="采集全部 976 款（先通过试点验收）")
    action.add_argument("--range", nargs=2, metavar=("START", "END"), help="闭区间，支持 KM 编号或行号")
    action.add_argument("--ids", nargs="+", metavar="KMID", help="指定一个或多个商品编号")
    action.add_argument("--retry-issues", action="store_true", help="按可重试故障补跑")
    action.add_argument("--verify", action="store_true", help="离线检查原料和故障快照")
    action.add_argument("--report", action="store_true", help="从 SQLite 重建索引和报告")
    cli.add_argument("--stage", choices=("all", "fetch", "gpu"), default="all",
                     help="联合处理、只联网采集或只处理本地原料")
    cli.add_argument("--platforms", nargs="+", choices=ALL_PLATFORMS, default=list(DEFAULT_PLATFORMS),
                     help="按顺序登录或采集，默认仅 bilibili，可选 douyin 和 xiaohongshu 补漏")
    cli.add_argument("--cooldown", type=float, default=600, metavar="SECONDS", help="两遍间隔，默认 600 秒")
    cli.add_argument("--root", type=Path, default=intake_root(), metavar="PATH", help="覆盖原料根目录")
    return cli


def _select(cli, args, catalog):
    targets = video_products(catalog)
    if args.range:
        try:
            start, end = [int(x.upper().removeprefix("KM")) for x in args.range]
        except ValueError:
            cli.error("区间端点必须是 KM 编号或行号")
        if not 1 <= start <= end <= len(catalog):
            cli.error("区间超出目录或顺序错误")
        targets = video_products(catalog[start-1:end])
    elif args.ids or args.pilot:
        ids = set(args.ids or PILOT_IDS)
        targets = [p for p in targets if p.product_id in ids]
        if len(targets) != len(ids):
            cli.error("指定的编号不存在或属于键帽")
    elif not (args.all or args.retry_issues or args.stage == "gpu"):
        cli.error("请指定采集范围，或单独使用 --stage gpu 处理本地积压")
    if not targets:
        cli.error("当前范围没有键盘或轴体")
    return targets


def main(argv=None):
    cli = parser()
    args = cli.parse_args(argv)
    try:
        config = IntakeConfig(root=args.root, cooldown=args.cooldown, platforms=tuple(args.platforms))
    except ValueError as exc:
        cli.error(str(exc))
    if args.check_env:
        ready, lines = check_env(config)
        print(*lines, sep="\n")
        return int(not ready)
    if args.login:
        from .browser import BrowserSession
        with BrowserSession(config) as browser:
            browser.login()
        return 0
    catalog = load_catalog()
    if not args.report and not args.verify:
        products = _select(cli, args, catalog)
    if (args.report or args.verify or args.retry_issues or args.stage == "gpu") and not (
            config.index_dir / "intake.db").is_file():
        print("原料索引不存在，请检查 --root", file=sys.stderr)
        return 1
    with IntakeState(config) as state:
        if args.verify:
            errors = verify(state)
            for message in errors:
                print(message, file=sys.stderr)
            print(f"校验 {len(state.assets())} 条原料，发现 {len(errors)} 个问题")
            return int(bool(errors))
        if args.report:
            coverage = export_snapshots(state, catalog)
        else:
            before = state.rows("SELECT COUNT(*) FROM raw_assets")[0][0]
            coverage = Runner(state, catalog).run(products, args.stage, args.retry_issues)
            print(f"本次新增下载 {coverage['fetched_assets'] - before} 条")
        print(f"累计下载 {coverage['fetched_assets']} 条，完成转写或无声判定 {coverage['completed_assets']} 条，"
              f"试点覆盖 {coverage['pilot']['covered_products']}/14，全库覆盖 "
              f"{coverage['full']['covered_products']}/976")
        print(config.index_dir)
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as error:
        print(sanitize_detail(error), file=sys.stderr)
        sys.exit(1)
