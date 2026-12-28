"""按资源地址和响应状态选择 Cache-Control，不依赖 HTTP 框架。"""

_IMMUTABLE = "public, max-age=31536000, immutable"
_DAY = "public, max-age=86400"
_MEDIA = "/api/v1/media/"


def cache_control_for(path: str, status_code: int, query: str = "") -> str:
    """path 和 query 分开传入。仅显式列出的静态路径允许存储。"""
    if status_code >= 400 or path.endswith(("/", "/index.html")) or "/../" in path:
        return "no-store"
    if path.startswith("/assets/"):
        return _IMMUTABLE
    if path.startswith("/models/keyboard3d/"):
        # 兼容 ?v=2 和 ?20261228，空版本 ?v= 不锁定一年。
        versioned = any(part.rpartition("=")[2].strip() for part in query.split("&"))
        return _IMMUTABLE if versioned else _DAY
    if path.startswith(_MEDIA):
        revision, _, name = path.removeprefix(_MEDIA).partition("/")
        if revision == "v3":
            if name.startswith(("photos/", "studio/", "audio/")):
                return _IMMUTABLE
            return _DAY if name.startswith("clips/") else "no-store"
        if revision and name:
            return _DAY
    return "no-store"
