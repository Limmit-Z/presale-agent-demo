"""转人工工具：生成工单，作为自纠错闭环的起点。
工单只接收 question 与 context，客服据此理解问题和转接原因，无需阅读整轮工具轨迹。
trace 留在对话返回结果中供调试；当前演示没有单独持久化轨迹，复现时需保留该结果。
返回 ticket_id 与 open 状态表示本地待办已建立，不代表已接入外部人工接待系统。
"""
from __future__ import annotations
from typing import Any

from .base import Tool
from ...db import cursor


class HandoffTool(Tool):
    name = "handoff"
    description = "当无法可靠回答用户问题时,转接人工客服并生成工单。"
    parameters = {
        "type": "object",
        "properties": {
            "question": {"type": "string", "description": "需要转人工的用户问题原文"},
            "context": {"type": "string", "description": "转人工的原因/上下文说明"},
        },
        "required": ["question"],
    }

    def run(self, question: str = "", context: str = "", **kwargs: Any) -> dict[str, Any]:
        with cursor() as cur:
            cur.execute(
                "INSERT INTO tickets (question, context, status) VALUES (?, ?, 'open')",
                (question, context),
            )
            ticket_id = cur.lastrowid
        return {"ticket_id": ticket_id, "status": "open"}
