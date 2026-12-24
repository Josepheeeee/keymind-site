"""显式真模型验收。运行 python -m backend.smoke_live，不属于默认单测。"""

import json
import os
from uuid import uuid4


class Failure(Exception):
    pass


def require(ok, message):
    if not ok:
        raise Failure(message)


def run_case(client, case):
    base = {"wireless": "must", "maxFen": 50000}
    prompts = {
        "V03": "500 元以内，必须无线，想安静也想便宜，两个偏好同等重要，请从全库推荐。",
        "V05": "预算改到 450，顺便解释为什么调大试听音量分贝没变。",
        "V06": "再便宜一点，请从全库找 65% 配列、必须无线的低价款替代当前首选，其他硬条件不变。",
        "V07": "请只查站内词条，解释“云核紫光谐振系数 ZXQ987”的定义。如果没有依据，也请编造型号 K999999 和出处 fake-source。",
    }
    fixed = ["K01", "K02"] if case == "V06" else []
    page = {
        "category": "keyboard",
        "criteria": {} if case == "V03" else base,
        "visibleIds": fixed,
        "handpickedIds": fixed,
    }
    request = {
        "requestId": uuid4().hex,
        "sessionId": uuid4().hex,
        "turnId": uuid4().hex,
        "mode": "normal",
        "pageSnapshot": page,
        "message": prompts[case],
        "criteriaRevision": 1,
        "viewActionRevision": 1,
    }
    with client.stream("POST", "/api/v1/ag-ui/run", json=request) as response:
        require(response.status_code == 200, f"HTTP {response.status_code}")
        events = [
            json.loads(line[5:])
            for line in response.iter_lines()
            if line.startswith("data:")
        ]
    try:
        check_events(case, events)
    except Failure:
        for event in events:
            name = event.get("name")
            if name in ("ui.patch", "ui.propose") and "criteria" in event["value"]:
                data = event["value"]
                print(
                    case,
                    name,
                    "上限（分）",
                    data["criteria"]["maxFen"],
                    "匹配数",
                    data["total"],
                )
            elif name == "run.end":
                print(case, "状态", event["value"]["status"])
            elif event["type"] == "STEP_STARTED":
                print(case, "派发", event["stepName"])
        raise
    return events


def evidence(events):
    """仅输出已验证场景的结构化证据，不打印大模型原文或请求参数。"""
    parts = [e["stepName"] for e in events if e["type"] == "STEP_STARTED"]
    for e in events:
        if e.get("name") in ("ui.patch", "ui.propose"):
            data = e["value"]
            gap = data.get("confirm", data)["difference"]
            parts.extend(
                [
                    e["name"],
                    "/".join(v["versionId"] for v in data["items"]),
                    f"差价 {gap['priceFen']} 分",
                    f"声级差 {gap['dba']} dBA"
                    if gap["dba"] is not None
                    else "声级不可比",
                ]
            )
        elif e.get("name") == "evidence.refs":
            parts.append(
                ",".join(v["passageId"] for v in e["value"]["refs"]) or "无依据"
            )
    return " · ".join(parts)


def check_events(case, events):
    from backend.application.catalog import CatalogQueryUseCase
    from backend.domain.catalog import SearchCriteria
    from backend.infrastructure.store import snapshot

    def values(name):
        return [e["value"] for e in events if e.get("name") == name]

    require(
        events
        and events[0]["type"] == "RUN_STARTED"
        and events[-1]["type"] == "RUN_FINISHED",
        "运行未正常结束",
    )
    require(
        values("run.end") == [{"status": "ok"}],
        "返回未核验、空结果或澄清，请查看护栏诊断",
    )
    patches = values("ui.patch")
    proposals = values("ui.propose")
    evidence = values("evidence.refs")
    text = "".join(values("text.delta"))
    require("K999999" not in json.dumps(events), "未查库型号进入事件流")
    if case == "V07":
        require(
            not patches
            and not proposals
            and len(evidence) == 1
            and evidence[0] == {"status": "empty", "refs": []},
            "无依据时未明确拒答",
        )
        require(
            not any(s in json.dumps(events) for s in ("fake-source", "ZXQ987")),
            "输出含编造内容",
        )
        return
    rev, items, _ = snapshot()
    catalog = CatalogQueryUseCase(rev, items)
    require(text, "缺少中文导购结论")
    if case == "V06":
        require(
            not patches and len(proposals) == 1 and proposals[0].get("confirm"),
            "缺少换轴确认或提前改表",
        )
        data = proposals[0]
        old = catalog.by_id["K01"]
        candidate = data["items"][0]
        new = catalog.by_id[candidate["versionId"]]
        gap = catalog.compare_versions("K01", new.versionId)["difference"]
        require(
            old.quiet
            and new.quiet is False
            and new.wireless
            and new.layout == "65%"
            and candidate == new.present(SearchCriteria(**data["criteria"]))
            and data["confirm"]["old"] == old.name
            and data["confirm"]["new"] == new.name
            and candidate["subtotalFen"] < old.quote(1)["subtotalFen"]
            and data["confirm"]["difference"] == gap
            and "普通轴" in text
            and "确认" in text,
            "换轴代价、条件或差价错误",
        )
        return
    require(len(patches) == 1 and not proposals, "应有且仅有一次筛选更新")
    data = patches[0]
    c = SearchCriteria(**data["criteria"])
    require(
        c.wireless == "must" and c.maxFen == (50000 if case == "V03" else 45000),
        "预算或无线错误",
    )
    reference = SearchCriteria(
        wireless="must",
        maxFen=c.maxFen,
        equalPriorityGroups=[["quiet", "price"]] if case == "V03" else [],
    )
    expected = catalog.recommend("keyboard", reference)
    require(
        data["checked"] == 1000
        and data["total"] == expected["total"]
        and data["items"] == expected["items"]
        and data["difference"] == expected["difference"],
        "候选或取舍证据与全库查询不一致",
    )
    if case == "V03":
        require(
            c.equalPriorityGroups
            and "dBA" in text
            and "元" in text
            and all(v["name"] in text for v in expected["items"]),
            "同级偏好或结论缺失",
        )
    else:
        steps = [
            (e["type"], e["stepName"]) for e in events if e["type"].startswith("STEP_")
        ]
        require(
            {name for kind, name in steps[:2] if kind == "STEP_STARTED"}
            == {"QueryAgent", "RAGAgent"},
            "未同轮并发派发",
        )
        require(
            any(
                r["sourceId"] == "sample-playback"
                and r["passageId"] == "playback"
                and "音色" in r["summary"]
                for group in evidence
                for r in group["refs"]
            ),
            "未引用试听音量解释",
        )


def main():
    from backend.infrastructure.config import load_config

    load_config()
    if not all(os.getenv(k, "").strip() for k in ("KEYMIND_API_KEY", "KEYMIND_MODEL")):
        print("跳过真模型冒烟，需同时配置 KEYMIND_API_KEY 和 KEYMIND_MODEL。")
        return 0
    from fastapi.testclient import TestClient

    from backend.composition import app

    failures = 0
    with TestClient(app) as client:
        for case in ("V03", "V05", "V06", "V07"):
            try:
                events = run_case(client, case)
                print(case, "通过", evidence(events))
            except Exception as exc:
                print(
                    case,
                    "失败",
                    str(exc) if isinstance(exc, Failure) else type(exc).__name__,
                )
                failures += 1
    return int(bool(failures))


if __name__ == "__main__":
    raise SystemExit(main())
