"""仅用于自动化联调，在本机模拟模型服务。"""

import os
import secrets
import sys
import threading
from http.server import ThreadingHTTPServer

import uvicorn

from backend.test_agents import ModelStub

if __name__ == "__main__":
    with ThreadingHTTPServer(("127.0.0.1", 0), ModelStub) as server:
        server.fake = False
        threading.Thread(target=server.serve_forever, daemon=True).start()
        os.environ.update(
            KEYMIND_STARTUP_WARMUP="0",
            KEYMIND_EMBEDDING_MODEL="",
            KEYMIND_ASR_PROVIDER="local",
            KEYMIND_VOICE_LOG="0",
            KEYMIND_MODEL="mock",
            KEYMIND_API_KEY=secrets.token_urlsafe(),
            KEYMIND_MODEL_URL=f"http://127.0.0.1:{server.server_port}/v1",
            NO_PROXY="127.0.0.1,localhost",
        )
        uvicorn.run("backend.composition:app", port=int(sys.argv[1]), access_log=False)
