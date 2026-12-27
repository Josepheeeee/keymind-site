import os
from pathlib import Path
from urllib.parse import urlsplit

from backend.application.catalog import CatalogQueryUseCase
from backend.infrastructure.config import load_config
from backend.infrastructure.knowledge import Knowledge
from backend.infrastructure.retrieval import Embeddings, Reranker
from backend.infrastructure.semantic_preview import SemanticPreviewer
from backend.infrastructure.speech_preview import preview_transcript
from backend.infrastructure.store import (
    ROOT,
    directory,
    feedback,
    release_root,
    snapshot,
)
from backend.presentation.api import create


def build():
    load_config()
    rev, items, cards = snapshot()
    catalog = CatalogQueryUseCase(rev, items)
    knowledge = Knowledge(
        cards,
        Embeddings.configured(),
        Reranker.configured(),
        cache_dir=os.getenv("KEYMIND_VECTOR_CACHE", str(ROOT / ".local/vectors")),
    )
    orch = speech = None
    if os.getenv("KEYMIND_MODEL") and os.getenv("KEYMIND_API_KEY"):
        from agentscope.credential import OpenAICredential
        from agentscope.model import OpenAIChatModel

        from backend.application.orchestrator import Orchestrator
        from backend.infrastructure.agentscope_adapter import DispatchContext

        base_url = os.getenv("KEYMIND_MODEL_URL")
        options = {}
        if (
            urlsplit(base_url or "").hostname == "api.deepseek.com"
            and os.environ["KEYMIND_MODEL"] == "deepseek-flash"
        ):
            options["extra_body"] = {"thinking": {"type": "disabled"}}
            options["parameters"] = OpenAIChatModel.Parameters(temperature=0)
        model = OpenAIChatModel(
            credential=OpenAICredential(
                api_key=os.environ["KEYMIND_API_KEY"],
                base_url=base_url,
            ),
            model=os.environ["KEYMIND_MODEL"],
            stream=False,
            max_retries=0,
            **options,
        )
        orch = Orchestrator(catalog, knowledge, model, DispatchContext)
    path = Path(
        os.getenv(
            "KEYMIND_ASR",
            str(
                Path.home()
                / "AppData/Local/KeyMind/models/sherpa-onnx-streaming-zipformer-zh-14M-2023-02-23"
            ),
        )
    )
    from backend.infrastructure.speech import Local, SpeechGateway
    from backend.infrastructure.voice_trace import TraceStore

    traces = TraceStore() if os.getenv("KEYMIND_VOICE_LOG", "1") != "0" else None
    provider = os.getenv("KEYMIND_ASR_PROVIDER", "local")
    if os.getenv("KEYMIND_VOICE", "1") != "0":
        try:
            if provider == "dashscope":
                from backend.infrastructure.dashscope_asr import QWEN_STREAMING, DashScope

                speech = SpeechGateway(
                    DashScope(
                        os.getenv("KEYMIND_ASR_MODEL") or QWEN_STREAMING,
                        os.getenv("DASHSCOPE_API_KEY"),
                        os.getenv("KEYMIND_ASR_VOCABULARY_ID"),
                    ),
                    traces,
                )
            elif provider == "local" and path.is_dir():
                speech = SpeechGateway(Local(path), traces)
        except Exception:
            print("所选语音服务未能加载，已停用语音。")
    review = {}
    if os.getenv("KEYMIND_MEDIA_REVIEW") == "1":
        review["media_review_dir"] = Path(
            os.getenv("KEYMIND_MEDIA_V3_DIR", str(ROOT / ".local/experimental_v3/media"))
        )
    return create(
        catalog,
        orch,
        speech,
        preview_transcript,
        feedback,
        ROOT / "frontend/dist",
        traces,
        media_folder=directory(root, rev) if (root := release_root()) else None,
        semantic_preview=SemanticPreviewer(),
        knowledge=knowledge,
        **review,
    )


app = build()
