"""工具统一接口。
类把 name、description、parameters 与执行入口放在一起，注册时无需另维护一份元数据映射。
函数也能挂接元数据；这里选择类是为了让每个工具的协议与执行实现能一起检查。
parameters 使用 JSON Schema 表达字段与必填项，便于适配工具调用协议，不依赖 Python 类型反射。
"""
from __future__ import annotations
from abc import ABC, abstractmethod
from typing import Any


class Tool(ABC):
    name: str = ""
    description: str = ""
    # 入参 JSON Schema,供真实 LLM 做 function calling;默认单一 query 参数
    parameters: dict[str, Any] = {
        "type": "object",
        "properties": {
            "query": {"type": "string", "description": "用户问题原文"},
        },
        "required": ["query"],
    }

    @abstractmethod
    def run(self, **kwargs: Any) -> dict[str, Any]:
        """执行工具,返回结构化结果(dict)。"""
        raise NotImplementedError

    def schema(self) -> dict[str, Any]:
        """返回 name、description、parameters 三个字段，供提供方组装调用协议。
        序列化知识由工具自己维护，registry 与 Loop 无需了解具体工具的参数结构。
        JSON Schema 只描述入参；当前 Loop 不会据此自动执行参数校验。
        """
        return {"name": self.name, "description": self.description,
                "parameters": self.parameters}
