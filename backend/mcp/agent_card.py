"""A2A 0.2.5 的 /.well-known/agent.json，挂载和访问控制由宿主负责。"""

from urllib.parse import urlsplit


SEARCH = "keymind_catalog_search"
COMPARE = "keymind_compare_versions"
LOOKUP = "keymind_knowledge_lookup"
VERSION = "1.0.0"


def build_agent_card(base_url: str, catalog_revision: str, v3: bool = False) -> dict:
    """base_url 是宿主配置的公开根地址，可含部署前缀，不能包含凭据。"""
    base = base_url.rstrip("/")
    url = urlsplit(base)
    if (url.scheme not in ("https", "http") or not url.hostname or url.username is not None
            or url.query or url.fragment or "\\" in base or any(c.isspace() for c in base)):
        raise ValueError("需要不含凭据、查询参数和片段的公开 HTTP(S) 地址")

    transitions = {
        "submitted": ["working", "failed"],
        "working": ["input-required", "completed", "failed"],
        "input-required": ["working", "failed"],
        "completed": [],
        "failed": [],
    }
    return {
        "protocolVersion": "0.2.5",
        "name": "KeyMind",
        "description": "只读查询键盘、键帽和轴体，按版本对比并提供可核验的知识出处。",
        "url": base + "/a2a",
        "version": VERSION,
        "defaultInputModes": ["text/plain", "application/json"],
        "defaultOutputModes": ["application/json"],
        "capabilities": {
            "streaming": False,
            "pushNotifications": False,
            "extensions": [{
                "uri": "urn:keymind:capabilities:1",
                "description": "宿主负责鉴权和同源检查。只读工具不能修改筛选、手选或确认状态。",
                "required": False,
                "params": {
                    "catalogRevision": catalog_revision,
                    "v3": v3,
                    "readOnly": True,
                    "auth": "host-managed",
                    "origin": "same-origin",
                    "mcpTools": [SEARCH, COMPARE, LOOKUP],
                    "states": list(transitions),
                    "stateTransitions": transitions,
                },
            }],
        },
        "skills": [
            {
                "id": "QueryAgent",
                "name": "商品查询与对比",
                "description": "按目录条件查找商品，核对同品类两个版本的整数分差价和可比声级差。",
                "tags": ["catalog", SEARCH, COMPARE],
            },
            {
                "id": "RAGAgent",
                "name": "知识检索",
                "description": "返回有效知识卡和出处，无证据时返回空引用。",
                "tags": ["knowledge", LOOKUP],
            },
        ],
    }
