"""套路召回工具：按客户当前问句取回相关示范问答与套路。
正常咨询先检索已确认答案，再按问题查询商品、评价或转人工，使补充的知识有机会参与下一次回答。
若直接查商品并收尾，已录入的政策答案可能被绕过，自进化闭环就无法展示。
top-k 限制返回样本数量，避免把整库塞进上下文；是否相关先由服务层的相似度阈值判断。
该优先级由 mock 的分支顺序落实；客户明确要求人工时会直接转接，不先召回。
"""
from __future__ import annotations
from typing import Any

from .base import Tool
from ...services import playbook_service
from ... import config


class RecallPlaybookTool(Tool):
    name = "recall_playbook"
    description = ("检索资深客服示范过的、与客户当前问句最相关的示范问答与套路(客户问题+标准答案+"
                   "这么答的原因)。回答任何客户咨询前必须先调用它,然后用语义理解判断客户这句话"
                   "命中哪条示范的套路,严格模仿该套路的策略与话术风格来回答。")

    def run(self, query: str = "", **kwargs: Any) -> dict[str, Any]:
        samples = playbook_service.recall_topk(query, config.PLAYBOOK_TOP_K)
        return {"count": len(samples), "samples": samples}
