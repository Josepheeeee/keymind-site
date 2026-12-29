"""运维、可观测与开放协议只读路由（/healthz、/metrics、/.well-known/agent.json）。"""

from fastapi import Request
from fastapi.responses import Response

from backend.infrastructure.telemetry import default_telemetry
from backend.mcp_bridge.agent_card import build_agent_card


def install_ops_routes(
    app,
    *,
    catalog,
    catalog_mode: str,
    telemetry=None,
):
    sink = telemetry if telemetry is not None else default_telemetry()
    v3 = catalog_mode == "v3"

    @app.get("/healthz")
    def healthz():
        return {
            "status": "ok",
            "catalogMode": catalog_mode,
            "catalogRevision": catalog.revision,
        }

    @app.get("/metrics")
    def metrics():
        payload, media_type = sink.render_prometheus_metrics()
        return Response(
            content=payload,
            media_type=media_type,
            headers={"Cache-Control": "no-store"},
        )

    @app.get("/.well-known/agent.json")
    def agent_card(request: Request):
        base = str(request.base_url).rstrip("/")
        return build_agent_card(base, catalog.revision, v3=v3)
