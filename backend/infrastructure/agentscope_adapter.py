import re

from agentscope.agent import Agent, ReActConfig
from agentscope.message import UserMsg
from agentscope.tool import FunctionTool, Toolkit
from pydantic import BaseModel, ConfigDict, Field, TypeAdapter, ValidationError

from backend.application.guard import VerificationError
from backend.domain.catalog import SearchCriteria
from backend.infrastructure.harness import (
    HarnessToolMiddleware,
    ToolResilienceMiddleware,
    chunk,
)


def search_schema():
    """只暴露可修改字段，不能用默认值覆盖当前页已有条件。"""
    changes = TypeAdapter(SearchCriteria).json_schema()
    changes["additionalProperties"] = False
    changes["description"] = (
        "增量条件对象。仅填写明确改动的字段，未提及的字段必须省略。"
    )
    for name, field in changes["properties"].items():
        field.pop("default", None)
        field.pop("title", None)
        if name in ("minFen", "maxFen"):
            field["description"] = "人民币整数分（1 元 = 100 分），清除此限制传 null"
        if name == "equalPriorityGroups":
            field["description"] = '安静和价格并列时传 [["quiet","price"]]'
    return {
        "type": "object",
        "properties": {"changes": changes},
        "required": ["changes"],
        "additionalProperties": False,
    }


class Selection(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    versionIds: list[str] = Field(max_length=3)
    refs: list[tuple[str, str]] = Field(max_length=3)

    @classmethod
    def parse_reply(cls, text):
        # 只允许一份完整 JSON。不能从多份候选、解释文字或工具指令中猜选。
        raw = (text or "").strip().removeprefix("\ufeff").strip()
        block = re.fullmatch(r"```(?:json)?\s*(.*?)\s*```", raw, re.I | re.S)
        try:
            result = cls.model_validate_json(block[1] if block else raw)
        except ValidationError as exc:
            code = exc.errors(include_input=False)[0]["type"]
            raise VerificationError("专家返回结构无效/" + code) from None
        if len(set(result.versionIds)) != len(result.versionIds) or len(
            set(result.refs)
        ) != len(result.refs):
            raise VerificationError("专家返回重复编号")
        return result


class DispatchContext:
    def __init__(self, model, guard, page, catalog, knowledge, emit):
        self.model, self.guard, self.page = model, guard, page
        self.catalog, self.knowledge, self.emit = catalog, knowledge, emit

    def agent(self, role, prompt, functions, iters, state=None):
        tools = [
            FunctionTool(
                f,
                input_schema=search_schema()
                if f.__name__ == "catalog_search"
                else None,
                is_concurrency_safe=True,
                is_read_only=True,
                middlewares=[
                    HarnessToolMiddleware(self.guard, role, self.emit),
                    ToolResilienceMiddleware(self.guard),
                ],
            )
            for f in functions
        ]
        return Agent(
            name=role,
            system_prompt=prompt,
            model=self.model,
            toolkit=Toolkit(tools=tools),
            react_config=ReActConfig(max_iters=iters),
            state=state,
        )

    chunk = staticmethod(chunk)

    async def reply(self, worker, name, text):
        msg = await worker.reply([UserMsg(name, text)])
        self.guard.current()
        return msg.get_text_content() or ""

    async def result(self, worker, demands):
        msg = await worker.reply([UserMsg("main", demands)])
        self.guard.current()
        selection = Selection.parse_reply(msg.get_text_content())
        self.guard.verify(selection.versionIds, selection.refs)
        return selection
