"""LLM 提供方抽象。如需接入真实模型，实现该接口即可。
本演示只有 mock；接口保留对话、工具描述与调用标识，使 Loop 不依赖某个模型客户端。
真实提供方可在 chat() 内转换请求和响应，返回相同决策结构时无需改动 Agent Loop。
这里只定义内部契约，并不是某个远程服务的完整请求格式。
"""
from __future__ import annotations
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any, Optional


@dataclass
class ToolCall:
    """单次工具请求：id 为调用标识，name 为工具名，input 为入参字典。
    真实协议用 id 将 tool 结果配回具体调用，尤其要区分同名工具的不同请求。
    mock 当前按 name 跟踪结果，仍保留 id，以便提供方替换时沿用配对结构。
    """
    id: str
    name: str
    input: dict[str, Any] = field(default_factory=dict)


@dataclass
class LLMDecision:
    """一次决策：type 为 tool_call 或 final；thought 供轨迹展示。
    字符串标签比 is_final 布尔值更便于扩展消息类型，但流式输出仍需额外实现引擎处理。
    tool_calls 可携带多个请求，供后续并行调度扩展；当前 Loop 逐个执行。
    final 使用 content 返回完整文本，当前没有流式消息类型。
    """
    type: str
    thought: str = ""
    tool_calls: list[ToolCall] = field(default_factory=list)
    content: Optional[str] = None


class LLMProvider(ABC):
    @abstractmethod
    def chat(self, messages: list[dict[str, Any]], tools: list[dict[str, Any]]) -> LLMDecision:
        """根据对话历史(含已执行的工具结果)与可用工具,决定下一步。"""
        raise NotImplementedError
