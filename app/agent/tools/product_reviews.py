"""按城市、用户画像或商品检索用户使用评价（演示样本）。
固定返回 source=演示评价样本，防止将本地虚构数据误认作真实购买者反馈。
真实系统里的评价来源通常是订单或评价服务，并保留来源标识供核实。
明确提到城市时先过滤城市，再按画像排序，避免相似描述覆盖客户的地域条件。
"""
from __future__ import annotations
from typing import Any
from .base import Tool
from ...data.reviews import all_reviews
from ...knowledge import embedding


class ProductReviewsTool(Tool):
    name = "product_reviews"
    description = ("按城市或用户画像检索用户使用评价，返回具体案例"
                   "（昵称、城市、背景、效果）。当需要用真实反馈给用户信心时调用")

    def run(self, query: str = "", **kwargs: Any) -> dict[str, Any]:
        reviews = all_reviews()
        cities = [r["city"] for r in reviews if r["city"] in query]
        if cities:
            reviews = [r for r in reviews if r["city"] in cities]
        qvec = embedding.embed(query)
        scored = [(embedding.cosine(qvec, embedding.embed(r["city"] + r["background"])), r)
                  for r in reviews]
        scored.sort(key=lambda item: item[0], reverse=True)
        hits = [r for score, r in scored if score >= 0.10][:4]
        return {"count": len(hits), "reviews": hits, "source": "演示评价样本"}
