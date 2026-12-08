"""电商咨询规则桩：本地检索商品、评价及已确认话术，无依据时转人工。
正则仍基于关键词与短语，只用于粗分意图；工具结果和分支优先级再决定调用顺序及收尾条件。
单个词出现并不等于问题已有答案，因此还需检查相关样本或商品字段是否存在。
本 mock 不具备自由语言理解，只演示工具编排与自进化闭环；接入真实模型时替换此提供方。
正常咨询无可靠依据时转人工，避免用无关结果拼答案；本地召回已在服务层设置相似度阈值。
"""
from __future__ import annotations
import re
from typing import Any

from .base import LLMProvider, LLMDecision, ToolCall

# 人工请求、评价、政策、目录四类意图分别维护，避免一个词表混入不同的工具选择策略。
# 分支顺序决定重叠意图的优先级，拆分规则便于对单类错误问句调整，而不改变其他分类。
_HANDOFF_RE = re.compile(r"转人工|人工客服|真人客服")
_REVIEW_RE = re.compile(r"评价|反馈|谁用过|使用体验|买家秀")
_POLICY_RE = re.compile(r"货到付款|支付|付款|发货|订单|物流|配送|退货|换货|优惠|折扣|分期|包邮|库存|现货")
_CATALOG_RE = re.compile(r"有哪些商品|商品目录|卖什么|有什么商品")


def _call(name: str, tool_input: dict[str, Any], thought: str) -> LLMDecision:
    return LLMDecision(type="tool_call", thought=thought,
                       tool_calls=[ToolCall(id=f"call_{name}", name=name, input=tool_input)])


def _last_user_message(messages: list[dict[str, Any]]) -> str:
    for message in reversed(messages):
        if message.get("role") == "user":
            return message.get("content", "") or ""
    return ""


def _tool_results_since_last_user(messages: list[dict[str, Any]]) -> dict[str, Any]:
    """只汇总本轮工具结果，避免把上轮已查过误认成当前问题已有依据。
    键为工具 name，同名多次调用只保留最后一次结果；这里没有参数级去重。
    """
    results = {}
    for message in messages:
        if message.get("role") == "user":
            results = {}
        elif message.get("role") == "tool":
            results[message.get("name")] = message.get("result")
    return results


def _handoff(question: str, reason: str) -> LLMDecision:
    return _call("handoff", {"question": question, "context": reason}, reason)


def _final(content: str) -> LLMDecision:
    return LLMDecision(type="final", thought="根据已核实的信息回复。", content=content)


class MockLLMProvider(LLMProvider):
    def chat(self, messages: list[dict[str, Any]], tools: list[dict[str, Any]]) -> LLMDecision:
        question = _last_user_message(messages)
        done = _tool_results_since_last_user(messages)
        # 无工具的编辑场景保留已有回复；规则桩不模拟自由文本改写。
        if not tools:
            previous = next((m.get("content", "") for m in reversed(messages)
                             if m.get("role") == "assistant"), "")
            return _final(previous or "请提供商品问题及已确认的标准答案。")
        if "handoff" in done:
            return _final("这个问题需要人工核实，已为您转接人工客服，请稍候。")
        if _HANDOFF_RE.search(question):
            return _handoff(question, "客户明确要求人工客服。")
        if "recall_playbook" not in done:
            return _call("recall_playbook", {"query": question}, "先检索相关客服示范和已确认答案。")
        samples = (done.get("recall_playbook") or {}).get("samples") or []
        # 同题人工确认的修订优先；相似但不同的商品问题仍核对目录。
        if samples and samples[0].get("source") == "refine" and samples[0].get("exact_match"):
            return _final(samples[0]["answer"])
        # 支付、订单等政策不由商品属性推导；仅使用过阈值的示范答案，否则转人工核实。
        if _POLICY_RE.search(question):
            if samples:
                return _final(samples[0]["answer"])
            return _handoff(question, "缺少可核实的支付、订单或售后政策依据。")
        if _REVIEW_RE.search(question):
            if "product_reviews" not in done:
                return _call("product_reviews", {"query": question}, "按商品、城市或用户画像查找使用评价。")
            reviews = (done.get("product_reviews") or {}).get("reviews") or []
            if reviews:
                review = reviews[0]
                return _final(f"演示评价中，{review['city']}的{review['name']}（{review['background']}）"
                              f"反馈：{review['outcome']}。个人体验仅供参考。")
            return _handoff(question, "没有符合该城市或用户画像的使用评价。")
        if "product_search" not in done:
            return _call("product_search", {"query": question}, "查询商品目录，核对参数与适用条件。")
        result = done.get("product_search") or {}
        if _CATALOG_RE.search(question):
            products = result.get("products") or []
            if products:
                return _final("商品目录包括：" + "、".join(p["name"] for p in products) + "。您想了解哪一款？")
        if result.get("found"):
            answer = _product_answer(question, result["product"])
            if answer:
                return _final(answer)
        if samples:
            return _final(samples[0]["answer"])
        # 工具执行过不代表拿到了本题所需字段；缺少可回答结果时收敛到人工待办。
        # 阈值只能过滤低相关样本，不能保证事实正确；更换向量方法时还需重新校准阈值。
        return _handoff(question, "商品目录与相关话术中均缺少足够依据。")


def _product_answer(question: str, product: dict[str, Any]) -> str:
    """仅返回问题涉及的已知字段；未收录的能力不作肯定回答。"""
    specs = product["specs"]
    fields = []
    aliases = {
        "越障高度": r"门槛|越障|翻越|翻多高",
        "吸力": r"吸力|多少帕",
        "噪音": r"噪音|分贝|吵不吵|声音",
        "续航": r"续航|电池|用多久",
        "集尘容量": r"集尘|尘盒|尘袋",
        "适用肤质": r"油皮|肤质|敏感肌|混合皮|干皮|能用吗",
        "成分": r"成分|烟酰胺|配方",
        "规格": r"规格|多少毫升",
        "容量": r"容量|多少毫升",
        "使用方法": r"怎么用|如何使用|使用方法",
        "洗护": r"怎么洗|洗护|清洗",
        "保质期": r"保质期|开封|多久过期",
        "净含量": r"净含量|多重|多少克|几公斤",
        "尺码": r"尺码|什么码|多大码",
        "连接": r"蓝牙|连接",
        "防护等级": r"防水|防护",
        "防晒指标": r"防晒|UPF",
        "食用方法": r"怎么吃|冲泡|食用",
        "适用月龄": r"几个月|月龄",
        "适用阶段": r"多大猫|成猫|幼猫",
        "换粮建议": r"换粮|过渡",
    }
    for key, value in specs.items():
        if key in question or (key in aliases and re.search(aliases[key], question, re.I)):
            fields.append(f"{key}：{value}")
    if re.search(r"价格|多少钱|售价|贵|便宜", question):
        fields.append("目录价格：" + product["price"])
    if re.search(r"材质|材料|面料", question):
        fields.append("材质：" + product["material"])
    if re.search(r"保修|质保", question):
        fields.append("保修说明：" + product["warranty"])
    if re.search(r"什么牌子|品牌", question):
        fields.append("品牌：" + product["brand"])
    if re.search(r"适合|适用|场景", question):
        fields.append("适用场景：" + product["use_case"])
    if not fields and re.search(r"介绍|参数|信息|亮点|怎么样", question):
        fields = [f"{key}：{value}" for key, value in specs.items()]
    if not fields:
        return ""
    return product["name"] + "，" + "；".join(fields) + "。"
