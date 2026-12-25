"""KeyMind 离线四步入口。只有 acquire 允许联网。"""
import argparse
import os
from pathlib import Path
import sys

from .planning import BASE


def main(argv=None):
    parser=argparse.ArgumentParser(description=__doc__)
    steps=parser.add_subparsers(dest="step",required=True)
    steps.add_parser("plan",help="按目录分讲解和试音排队")
    acquire=steps.add_parser("acquire",help="预查字幕后下载，或导入手动导出、官网音频")
    channels=acquire.add_mutually_exclusive_group(required=True)
    channels.add_argument("--urls",type=Path)
    channels.add_argument("--from-dir",type=Path)
    channels.add_argument("--direct",action="store_true")
    acquire.add_argument("--limit",type=int,choices=range(1,51),default=10)
    slicing=steps.add_parser("slice",help="离线对齐、避让口播、按型号精选")
    slicing.add_argument("--asr",action="store_true",help="为无原字幕的人声段生成辅助稿")
    review=steps.add_parser("review",help="更新验听工作台与覆盖率")
    review.add_argument("--decisions",type=Path,help="导入工作台保存的核验决定")
    args=parser.parse_args(argv)
    temp=BASE/"tmp"
    temp.mkdir(parents=True,exist_ok=True)
    os.environ["TMP"]=os.environ["TEMP"]=str(temp)
    sys.path.insert(0,str(BASE/"deps"))
    if args.step=="plan":
        from .planning import plan
        return plan(BASE)
    if args.step=="acquire":
        from . import sources, browser_import
        if args.urls:
            return sources.acquire(BASE,args.urls,args.limit)
        if args.from_dir:
            return browser_import.import_dir(BASE,args.from_dir)
        return sources.direct(BASE,args.limit)
    if args.step=="slice":
        from .collect import run
        return run(BASE,args.asr)
    from .workbench import dashboard
    return dashboard(BASE,args.decisions)


if __name__=="__main__":
    main()
