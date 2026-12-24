"""只发送一个词组和 400 ms 静音，不启动麦克风或保存录音。"""

import asyncio
import getpass
import logging
import os
import sys
import time

from backend.infrastructure.config import load_config
from backend.infrastructure.dashscope_asr import QWEN_STREAMING, DashScope
from backend.infrastructure.knowledge import Embeddings


def main():
    logging.disable(logging.CRITICAL)
    load_config()
    key = os.getenv("DASHSCOPE_API_KEY")
    if not key and "--prompt" in sys.argv and sys.stdin.isatty():
        key = getpass.getpass("DashScope (hidden): ")
    if not key:
        print("SKIP missing credential")
        return 0
    failed = False
    try:
        vectors = asyncio.run(
            Embeddings(
                "https://dashscope.aliyuncs.com/compatible-mode/v1",
                "text-embedding-v4",
                key,
            ).encode(["机械键盘"])
        )
        print("Embedding OK", len(vectors[0]))
    except Exception as exc:
        print(
            "Embedding FAIL",
            type(exc).__name__,
            getattr(getattr(exc, "response", None), "status_code", None),
        )
        failed = True
    asr_model = os.getenv("KEYMIND_ASR_MODEL") or QWEN_STREAMING
    try:
        stream = DashScope(
            asr_model, key, os.getenv("KEYMIND_ASR_VOCABULARY_ID")
        ).open()
        try:
            stream.start()
            for _ in range(4):
                stream.send(bytes(3200))
                time.sleep(0.1)
            stream.finish()
            list(stream.events())
            print("ASR OK", asr_model)
        finally:
            stream.close()
    except Exception as exc:
        print("ASR FAIL", type(exc).__name__)
        failed = True
    return int(failed)


if __name__ == "__main__":
    raise SystemExit(main())
