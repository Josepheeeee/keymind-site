"""KeyMind 视频原料采集命令行。"""
import argparse
import math
from pathlib import Path
import sys

from .catalog import PILOT_IDS, load_catalog, video_products
from .config import ALL_PLATFORMS, DEFAULT_PLATFORMS, IntakeConfig, intake_root
from .preview_server import VIDEO_QUALITIES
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
    cli.add_argument("--stage", choices=("all", "fetch", "gpu", "derive"), default="all",
                     help="联合采集、只抓取、只转写或从已转写原料生成派生文件")
    cli.add_argument("--resume", action="store_true",
                     help="断点续跑，采集时跳过已有原料或全部所选平台均已完成的商品")
    cli.add_argument("--with-derived", action="store_true", help="在 all 或 gpu 阶段并发切片、提取")
    cli.add_argument("--with-hd-video-clips", action="store_true",
                     help="在 all、gpu 或 derive 每批结束后串行预切 B 站打字音与评测视频片段")
    cli.add_argument("--video-quality", choices=VIDEO_QUALITIES, default="1080p",
                     help="批末视频片段的画质，默认 %(default)s")
    cli.add_argument("--upgrade-video-quality", action="store_true",
                     help="批末预切时重切低于目标画质的缓存片段")
    cli.add_argument("--multi-switch-ocr-only", action="store_true",
                     help="仅为已转写的多轴素材补低清画面（fetch）或识别本地画面（gpu），不搜源")
    cli.add_argument("--derive-only", choices=("all", "clips", "specs"), default="all",
                     help="仅切音频、仅提取规格或两者都做（默认）。仅 clips 不访问模型")
    cli.add_argument("--force-derived", action="store_true", help="重做所选派生任务，可能再次计费")
    cli.add_argument("--llm-max-calls", type=int, help="本次运行的模型请求上限，0 禁用调用")
    cli.add_argument("--llm-budget-cny", type=float, help="本次运行的模型估算费用上限（元）")
    cli.add_argument("--platforms", nargs="+", choices=ALL_PLATFORMS, default=list(DEFAULT_PLATFORMS),
                     help="按顺序登录或采集，默认仅 bilibili，可选 douyin 和 xiaohongshu 补漏")
    cli.add_argument("--download-workers", type=int, choices=range(1, 5), default=IntakeConfig.download_workers,
                     help="CDN 音频下载与 FFmpeg 校验并发数（默认 %(default)s，建议 2–3），"
                          "搜索与详情仍按单线程限速（B 站间隔 3–6 秒）")
    cli.add_argument("--batch-size", type=int, default=0, metavar="N",
                     help="每批商品数，每批结束更新快照，默认 0 不分批")
    cli.add_argument("--max-passes", type=int, choices=(1, 2), default=IntakeConfig.max_passes,
                     help="最多采集遍数，1 仅搜标准词，默认 2 允许扩词补采")
    cli.add_argument("--cooldown", type=float, default=600, metavar="SECONDS",
                     help="两遍间隔及末遍熔断后的批间冷却，默认 600 秒")
    cli.add_argument("--delay-scale", type=float, default=IntakeConfig.delay_scale,
                     help="搜索和详情请求的间隔倍率，默认 %(default)s")
    cli.add_argument("--search-min-interval", type=float, default=IntakeConfig.search_min_interval,
                     metavar="SECONDS", help="同平台两次搜索的最短间隔秒数，默认 0，不限制详情请求")
    cli.add_argument("--max-circuit-recoveries", type=int, default=IntakeConfig.max_circuit_recoveries,
                     metavar="N", help="熔断后连续原地冷却并重试的次数上限，默认 0 关闭")
    cli.add_argument("--risk-backoff", action="store_true",
                     help="遇到风控时延长请求间隔，连续成功后逐步恢复")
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
    elif not (args.all or args.retry_issues or args.stage in ("gpu", "derive")):
        cli.error("请指定采集范围，或单独使用 --stage gpu / derive 处理本地积压")
    if not targets:
        cli.error("当前范围没有键盘或轴体")
    return targets


def main(argv=None):
    cli = parser()
    args = cli.parse_args(argv)
    if args.resume and (args.retry_issues or args.multi_switch_ocr_only or args.stage == "derive"):
        cli.error("--resume 不可与 --retry-issues、--multi-switch-ocr-only 或 --stage derive 同用")
    if args.batch_size < 0:
        cli.error("--batch-size 必须是非负整数")
    if args.batch_size and (args.multi_switch_ocr_only or args.stage == "derive"):
        cli.error("--batch-size 大于 0 时不可与 --multi-switch-ocr-only 或 --stage derive 同用")
    if args.upgrade_video_quality and not args.with_hd_video_clips:
        cli.error("--upgrade-video-quality 需要 --with-hd-video-clips")
    if args.with_hd_video_clips and (args.stage not in ("all", "gpu", "derive") or args.multi_switch_ocr_only):
        cli.error("--with-hd-video-clips 仅用于 all、gpu 或 derive，不可与 --multi-switch-ocr-only 同用")
    if args.multi_switch_ocr_only and (args.stage not in ("fetch", "gpu") or args.with_derived
                                       or not (args.pilot or args.ids or args.range)):
        cli.error("--multi-switch-ocr-only 需要明确试点、编号或区间及 fetch / gpu，不可并发派生")
    if args.with_derived and args.stage not in ("all", "gpu"):
        cli.error("--with-derived 仅用于 --stage all 或 gpu")
    if args.stage == "derive" and args.retry_issues:
        cli.error("派生失败项会在下次 --stage derive 自动重试，无需 --retry-issues")
    if args.llm_max_calls is not None and args.llm_max_calls < 0:
        cli.error("--llm-max-calls 必须是非负整数")
    if args.llm_budget_cny is not None and (
            not math.isfinite(args.llm_budget_cny) or args.llm_budget_cny < 0):
        cli.error("--llm-budget-cny 必须是有限非负数")
    if (args.derive_only != "all" or args.force_derived or args.llm_max_calls is not None
            or args.llm_budget_cny is not None) and not (args.with_derived or args.stage == "derive"):
        cli.error("派生选项需要 --stage derive 或 --with-derived")
    try:
        config = IntakeConfig(root=args.root, cooldown=args.cooldown, platforms=tuple(args.platforms),
                              download_workers=args.download_workers, delay_scale=args.delay_scale,
                              max_passes=args.max_passes, search_min_interval=args.search_min_interval,
                              max_circuit_recoveries=args.max_circuit_recoveries,
                              risk_backoff=args.risk_backoff)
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
    if (args.report or args.verify or args.retry_issues or args.multi_switch_ocr_only
            or args.stage in ("gpu", "derive")) and not (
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
            if args.stage == "derive" and not (args.all or args.pilot or args.ids or args.range):
                ids = {pid for row in state.derived_rows() for pid in row["product_ids"]}
                products = [p for p in products if p.product_id in ids]
            coverage = Runner(state, catalog).run(
                products, args.stage, args.retry_issues, resume=args.resume, with_derived=args.with_derived,
                with_hd_video_clips=args.with_hd_video_clips, video_quality=args.video_quality,
                upgrade_video_quality=args.upgrade_video_quality,
                multi_switch_ocr_only=args.multi_switch_ocr_only, batch_size=args.batch_size,
                derive_only=args.derive_only, force_derived=args.force_derived,
                llm_max_calls=args.llm_max_calls, llm_budget_cny=args.llm_budget_cny)
            if "derived" in coverage:
                run = coverage["derived"]
                print(f"本次新切片 {run['clips_cut']} 段，DeepSeek API 调用 {run['llm_calls']} 次，"
                      f"失败 {run['failures']} 项，限额暂缓 {run['deferred']} 项")
                summary = run["summary"]
                if summary:
                    print(f"所选范围累计 {summary['total_assets']} 条原料，{summary['total_clips']} 段切片，"
                          f"提取 {summary['specs_extracted']} 条，跳过 {summary['specs_skipped']} 条，"
                          f"输入 {summary['prompt_tokens']} / 输出 {summary['completion_tokens']} tokens，"
                          f"估算费用 {summary['cost_cny']:.8f} 元")
                    print(config.derived_dir / "index" / "pilot_inspection.md")
                if args.stage == "derive":
                    return int(bool(run["failures"]))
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
