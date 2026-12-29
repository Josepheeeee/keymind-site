"""从工作树根目录执行 python -m backend.mcp_bridge，标准输出仅用于 MCP。"""

import asyncio
import os
from pathlib import Path

from backend.application.catalog import CatalogQueryUseCase
from backend.infrastructure.knowledge import Knowledge
from backend.infrastructure.store import snapshot

from .server import create_mcp_server, run_stdio


async def main():
    if path := os.getenv("KEYMIND_CATALOG_V3", "").strip():
        from backend.experimental_v3.media_manifest import media_dir
        from backend.infrastructure.catalog_v3_adapter import CatalogV3UseCase
        from backend.knowledge_build import build

        catalog = CatalogV3UseCase(Path(path), media_dir=media_dir())
        cards = build()
    else:
        revision, versions, cards = snapshot()
        catalog = CatalogQueryUseCase(revision, versions)

    knowledge = Knowledge(cards)
    try:
        await run_stdio(create_mcp_server(catalog, knowledge))
    finally:
        await knowledge.aclose()


if __name__ == "__main__":
    asyncio.run(main())
