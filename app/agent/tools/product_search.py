"""根据商品名称、品类或关键词检索商品客观信息。
先命中商品身份再比较相似度，避免把“多久发货”这类通用问句牵强匹配到某款商品。
目录未提供发货政策，不能由某个商品被命中推导出订单承诺。
found=False 时返回商品列表供目录展示，列表存在不表示已找到能回答本题的商品。
"""
from __future__ import annotations
from typing import Any
from .base import Tool
from ...data.products import all_products
from ...knowledge import embedding


class ProductSearchTool(Tool):
    name = "product_search"
    description = "检索商品目录，返回商品客观信息（名称、品牌、价格、规格、材质、适用场景、保修、亮点）"

    def run(self, query: str = "", **kwargs: Any) -> dict[str, Any]:
        q = query.lower().strip()
        qvec = embedding.embed(q)
        candidates = []
        for product in all_products():
            # 必须先命中商品身份，避免仅因“支持”“多久”等通用词误选商品。
            aliases = [product["name"], product["id"], product["brand"],
                       product["category"], *product["keywords"]]
            if not q or not any(alias.lower() in q for alias in aliases):
                continue
            text = " ".join(aliases + list(product["specs"]) + list(product["specs"].values()))
            score = embedding.cosine(qvec, embedding.embed(text))
            candidates.append((score, product))
        candidates.sort(key=lambda item: item[0], reverse=True)
        if candidates:
            score, product = candidates[0]
            return {"found": True, "score": round(score, 3),
                    "product": {k: v for k, v in product.items() if k != "keywords"}}
        return {"found": False, "score": 0.0, "products": [
            {"name": p["name"], "price": p["price"], "category": p["category"]}
            for p in all_products()]}
